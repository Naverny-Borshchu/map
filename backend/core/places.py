"""
Заклад без дублів: той самий Google Place ID або та сама назва поруч.

Концепт «Оцінка Борщу 2.0», розділ «Вибір закладу»: нового закладу нема в
нашому пошуку, тоді його шукають у Google Places, і він створюється з Place
ID: правильна назва, адреса, координати, без дублів. Дубль розколює борщі
одного ресторану на дві мітки на мапі.

Правило для POST /api/places/ (і для нового закладу в «Тут є Борщ»):
1. Є google_place_id і заклад з ним уже є: беремо його.
2. Інакше заклад з тією самою назвою (після нормалізації) ближче ніж
   SAME_PLACE_RADIUS_M: беремо його. Якщо в нього ще нема google_place_id,
   а в запиті є, дописуємо (заповнюємо лише порожнє, чужий id не міняємо).
3. Інакше створюємо новий.
"""

import math
import re
import unicodedata
from decimal import Decimal

from django.db import IntegrityError, transaction

from .models import Place

# «Той самий заклад»: та сама назва в межах 50 метрів. Два входи одного
# ТРЦ чи сусідні будинки вже далі, а похибка GPS телефона в місті зазвичай
# менша.
SAME_PLACE_RADIUS_M = 50

_EARTH_RADIUS_M = 6_371_000
_METERS_PER_DEGREE_LAT = 111_320

GOOGLE_PLACE_ID_RE = re.compile(r'^[A-Za-z0-9_-]{10,255}$')
_APOSTROPHES = str.maketrans({'ʼ': "'", '’': "'", '‘': "'", '`': "'", 'ʹ': "'"})


def normalize_place_name(name):
    """
    «Ресторан «Ватра»», «ресторан Ватра» і «РЕСТОРАН  ВАТРА» однакові:
    без регістру, лапок, розділових знаків і зайвих пробілів.
    """
    text = unicodedata.normalize('NFC', str(name or '')).translate(_APOSTROPHES).casefold()
    text = ''.join(ch if (ch.isalnum() or ch.isspace()) else ' ' for ch in text if ch != "'")
    return ' '.join(text.split())


def distance_m(lat1, lng1, lat2, lng2):
    """Відстань по поверхні Землі (гаверсинус), метри."""
    lat1, lng1, lat2, lng2 = (math.radians(float(v)) for v in (lat1, lng1, lat2, lng2))
    a = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(a))


def find_same_place_nearby(name, lat, lng, radius_m=SAME_PLACE_RADIUS_M):
    """Найближчий заклад з тією самою назвою в радіусі, або None."""
    wanted = normalize_place_name(name)
    if not wanted or lat is None or lng is None:
        return None
    dlat = radius_m / _METERS_PER_DEGREE_LAT
    cos_lat = max(math.cos(math.radians(float(lat))), 0.01)
    dlng = dlat / cos_lat
    lat, lng = Decimal(str(lat)), Decimal(str(lng))
    candidates = Place.objects.filter(
        location_lat__range=(lat - Decimal(str(dlat)), lat + Decimal(str(dlat))),
        location_lng__range=(lng - Decimal(str(dlng)), lng + Decimal(str(dlng))),
    )
    best = None
    for place in candidates:
        if normalize_place_name(place.name) != wanted:
            continue
        meters = distance_m(lat, lng, place.location_lat, place.location_lng)
        if meters <= radius_m and (best is None or meters < best[0]):
            best = (meters, place)
    return best[1] if best else None


def get_or_create_place(data):
    """
    Заклад за правилом з шапки модуля. data: перевірені поля PlaceCreateSerializer.
    Повертає (place, reused).
    """
    google_place_id = data.get('google_place_id') or None
    fields = {key: value for key, value in data.items() if key != 'google_place_id'}

    if google_place_id:
        existing = Place.objects.filter(google_place_id=google_place_id).first()
        if existing is not None:
            return existing, True

    nearby = find_same_place_nearby(
        fields.get('name'), fields.get('location_lat'), fields.get('location_lng')
    )
    if nearby is not None:
        if google_place_id and not nearby.google_place_id:
            try:
                with transaction.atomic():
                    nearby.google_place_id = google_place_id
                    nearby.save(update_fields=['google_place_id', 'updated_at'])
            except IntegrityError:
                # той самий id щойно дописали до іншого закладу паралельним запитом
                nearby.refresh_from_db()
        return nearby, True

    try:
        with transaction.atomic():
            return Place.objects.create(google_place_id=google_place_id, **fields), False
    except IntegrityError:
        # Два одночасні запити з тим самим google_place_id: другий бере перший.
        if google_place_id:
            existing = Place.objects.filter(google_place_id=google_place_id).first()
            if existing is not None:
                return existing, True
        raise
