"""
Серіалізатори Django REST Framework для моделей додатку Core.

Цей файл містить серіалізатори для перетворення моделей даних
у JSON формат та валідації вхідних даних.

Використовується:
- ModelSerializer для автоматичної генерації полів
- Custom валідація для required полів
- Nested серіалізатори для зв'язаних моделей
"""

from decimal import Decimal

from rest_framework import serializers
from django.contrib.auth.models import User
from django.utils import timezone
from .facts import FACT_NAMES, is_missing, needs_confirmation
from .geo import normalize_country, normalize_place_location
from .names import public_name
from .ratings import counted_reviews
from .scheme3 import (
    CRITERIA as SCHEME_CRITERIA,
    FIELDS as SCHEME3_FIELDS,
    SCHEME_LEGACY,
    SCHEME_V3,
    SIDES,
    V3_FIELDS,
    empty_profile,
    normalize_sides,
    to_legacy_ratings,
)
from .models import PlaceType, Place, Borsch, UserProfile, Review, FavoriteBorsch


# =============================================================================
# PlaceType серіалізатори
# =============================================================================

class PlaceTypeSerializer(serializers.ModelSerializer):
    """
    Серіалізатор для типів закладів.
    
    Використовується для довідника типів (Ресторан, Кафе тощо).
    """
    class Meta:
        model = PlaceType
        fields = ['code', 'label']
        read_only_fields = ['code']


# =============================================================================
# Place серіалізатори
# =============================================================================

class PlaceSerializer(serializers.ModelSerializer):
    """
    Серіалізатор для закладів.
    
    Містить усі поля моделі Place з валідацією.
    Для створення/оновлення всі поля крім id є обов'язковими.

    Сумісність із фронтендом: додані alias-поля latitude/longitude
    (фронт чекає їх замість location_lat/location_lng).
    """
    # Додаткове поле для відображення типу закладу (назва, а не код)
    type_label = serializers.CharField(source='type.label', read_only=True)

    # Alias-поля для фронтенду
    latitude = serializers.FloatField(source='location_lat', read_only=True)
    longitude = serializers.FloatField(source='location_lng', read_only=True)
    
    class Meta:
        model = Place
        fields = [
            'id', 'name', 'address', 'location_lat', 'location_lng',
            'latitude', 'longitude',
            'country', 'city', 'type', 'type_label', 'google_place_id',
            'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'created_at', 'updated_at', 'latitude', 'longitude', 'google_place_id',
        ]
    
    def validate_location_lat(self, value):
        """Перевірка широти на допустиме значення (-90 до 90)."""
        if value < -90 or value > 90:
            raise serializers.ValidationError(
                'Широта повинна бути в діапазоні від -90 до 90'
            )
        return value
    
    def validate_location_lng(self, value):
        """Перевірка довготи на допустиме значення (-180 до 180)."""
        if value < -180 or value > 180:
            raise serializers.ValidationError(
                'Довгота повинна бути в діапазоні від -180 до 180'
            )
        return value


def _validate_google_place_id(value):
    value = (value or '').strip()
    if not value:
        return None
    from .places import GOOGLE_PLACE_ID_RE
    if not GOOGLE_PLACE_ID_RE.match(value):
        raise serializers.ValidationError('Це не схоже на Google Place ID.')
    return value


class PlaceCreateSerializer(serializers.ModelSerializer):
    """
    Серіалізатор для створення нового закладу.
    
    Всі поля обов'язкові для заповнення, крім type і google_place_id.

    google_place_id оголошено явно, без UniqueValidator моделі: повторний id
    не помилка, а сигнал узяти наявний заклад (core/places.py,
    PlaceViewSet.create).
    """
    google_place_id = serializers.CharField(
        required=False, allow_null=True, allow_blank=True, max_length=255,
    )

    class Meta:
        model = Place
        fields = [
            'id', 'name', 'address', 'location_lat', 'location_lng',
            'country', 'city', 'type', 'google_place_id'
        ]
        read_only_fields = ['id']

    def validate_google_place_id(self, value):
        return _validate_google_place_id(value)

    def validate(self, attrs):
        """
        Одна назва міста й країни (core/geo.py): «Berlin» з країною «Україна»
        стає «Берлін», «Німеччина»; невідоме лише чиститься (пробіли, апостроф).
        """
        attrs = super().validate(attrs)
        if 'city' in attrs or 'country' in attrs:
            attrs['city'], attrs['country'] = normalize_place_location(
                attrs.get('city', ''), attrs.get('country', ''),
            )
        return attrs
    
    def validate_location_lat(self, value):
        """Перевірка широти."""
        if value < -90 or value > 90:
            raise serializers.ValidationError(
                'Широта повинна бути в діапазоні від -90 до 90'
            )
        return value
    
    def validate_location_lng(self, value):
        """Перевірка довготи."""
        if value < -180 or value > 180:
            raise serializers.ValidationError(
                'Довгота повинна бути в діапазоні від -180 до 180'
            )
        return value


class PlaceUpdateSerializer(serializers.ModelSerializer):
    """
    Серіалізатор для оновлення закладу.
    
    Всі поля необов'язкові (часткове оновлення).
    """
    class Meta:
        model = Place
        fields = [
            'name', 'address', 'location_lat', 'location_lng',
            'country', 'city', 'type', 'google_place_id'
        ]
        extra_kwargs = {
            'name': {'required': False},
            'address': {'required': False},
            'location_lat': {'required': False},
            'location_lng': {'required': False},
            'country': {'required': False},
            'city': {'required': False},
            'type': {'required': False},
            'google_place_id': {'required': False},
        }

    def validate_google_place_id(self, value):
        return _validate_google_place_id(value)

    def validate(self, attrs):
        """
        Та сама нормалізація міста й країни (core/geo.py), що й при створенні.
        Відоме місто визначає й країну, навіть якщо країну не надіслали.
        """
        attrs = super().validate(attrs)
        if 'city' in attrs:
            current_country = getattr(self.instance, 'country', '') if self.instance else ''
            city, country = normalize_place_location(
                attrs['city'], attrs.get('country', current_country),
            )
            attrs['city'] = city
            if 'country' in attrs or country != normalize_country(current_country):
                attrs['country'] = country
        elif 'country' in attrs:
            attrs['country'] = normalize_country(attrs['country'])
        return attrs


# =============================================================================
# Borsch серіалізатори
# =============================================================================

class BorschSerializer(serializers.ModelSerializer):
    """
    Серіалізатор для борщів.
    
    Містить усі поля моделі Borsch з агрегованими оцінками.
    Для створення обов'язкові: place_id, name, type_meat, price_uah, weight_grams.

    Сумісність із фронтендом: додані alias-поля (price, grams, place_city,
    rating_count, rating_sum, ratings, extras, dish_features, date), які
    фронтовий mapBorsch() очікує як ключі об'єкта.
    """
    # Додаткові поля для фронтенду
    place_name = serializers.CharField(source='place.name', read_only=True)
    place_city = serializers.CharField(source='place.city', read_only=True)

    # Alias-поля: фронт чекає price/grams замість price_uah/weight_grams
    price = serializers.DecimalField(
        source='price_uah', max_digits=10, decimal_places=2,
        read_only=True, rounding=None
    )
    grams = serializers.IntegerField(source='weight_grams', read_only=True)

    # Підтримка ratings[] масивом (фронт рахує середнє сам, якщо масив непорожній)
    ratings = serializers.SerializerMethodField()

    # Поля, яких немає в моделі — повертаємо завжди порожні (контракт із фроном)
    extras = serializers.CharField(read_only=True, default='')
    date = serializers.CharField(read_only=True, default='')
    # dish_features тепер у моделі (з 14.11.2026, міграція 0009 переклала
    # туди описи з type_meat); у відповіді, як і раніше, рядок, порожній, якщо нема.
    dish_features = serializers.SerializerMethodField()

    # Хто додав борщ, лише для того, хто дивиться: автор може один раз обрати
    # тип м'яса, поки він «інше» (core/permissions.py). Сам id автора не віддаємо.
    created_by_me = serializers.SerializerMethodField()
    meat_editable = serializers.SerializerMethodField()

    # «Який він» (Оцінювання 3.0): денормалізовано на Борщі, рахується разом
    # із середніми (core/ratings.py), форма в core/scheme3.py.
    profile = serializers.SerializerMethodField()

    # agregates для rating_count / rating_sum
    rating_count = serializers.SerializerMethodField()
    rating_sum = serializers.SerializerMethodField()

    # Ціна й грамовка як факт (core/facts.py): застосунок питає «Ціна досі
    # 185 грн?» лише коли *_needs_confirmation = true, тобто значення нема,
    # дата невідома або старша за пів року.
    price_needs_confirmation = serializers.SerializerMethodField()
    weight_needs_confirmation = serializers.SerializerMethodField()

    class Meta:
        model = Borsch
        fields = [
            'id', 'place', 'place_name', 'place_city', 'name', 'type_meat',
            'price_uah', 'weight_grams', 'price', 'grams',
            'price_confirmed_at', 'weight_confirmed_at',
            'price_needs_confirmation', 'weight_needs_confirmation',
            'photo_urls',
            'rating_salt', 'rating_meat', 'rating_beet',
            'rating_density', 'rating_aftertaste', 'rating_serving',
            'overall_rating',
            'rating_count', 'rating_sum', 'ratings',
            'extras', 'dish_features', 'date',
            'created_by_me', 'meat_editable', 'profile',
            'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'created_at', 'updated_at',
            'rating_salt', 'rating_meat', 'rating_beet',
            'rating_density', 'rating_aftertaste', 'rating_serving',
            'overall_rating',
            'price', 'grams', 'place_city',
            'rating_count', 'rating_sum', 'ratings',
            'extras', 'dish_features', 'date',
            'price_confirmed_at', 'weight_confirmed_at',
            'price_needs_confirmation', 'weight_needs_confirmation',
            'created_by_me', 'meat_editable', 'profile',
        ]

    def get_profile(self, obj):
        return obj.profile if obj.profile is not None else empty_profile()

    def _viewer(self):
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        return user if user is not None and user.is_authenticated else None

    def get_dish_features(self, obj):
        return obj.dish_features or ''

    def get_created_by_me(self, obj):
        user = self._viewer()
        return bool(user and obj.created_by_id and obj.created_by_id == user.pk)

    def get_meat_editable(self, obj):
        """Чи може той, хто дивиться, зараз змінити type_meat через PATCH."""
        user = self._viewer()
        if user is None:
            return False
        if user.is_staff:
            return True
        return self.get_created_by_me(obj) and obj.type_meat == 'other'

    def get_price_needs_confirmation(self, obj):
        return needs_confirmation(obj.price_uah, obj.price_confirmed_at)

    def get_weight_needs_confirmation(self, obj):
        return needs_confirmation(obj.weight_grams, obj.weight_confirmed_at)

    def _counted_reviews(self, obj):
        """
        Оцінки, що входять у публічний рейтинг (core.ratings.public_reviews_q):
        без гостей незакритого столу і без столу наосліп, поки він відкритий.
        Один запит на борщ замість трьох (ratings, count, sum).
        """
        cached = getattr(obj, '_counted_reviews_cache', None)
        if cached is None:
            cached = list(counted_reviews(obj))
            obj._counted_reviews_cache = cached
        return cached

    def get_ratings(self, obj):
        """Віддаємо масив відгуків, щоб фронт міг рахувати середнє."""
        reviews = self._counted_reviews(obj)
        return [
            {
                'rating_salt': r.rating_salt,
                'rating_meat': r.rating_meat,
                'rating_beet': r.rating_beet,
                'rating_density': r.rating_density,
                'rating_aftertaste': r.rating_aftertaste,
                'rating_serving': r.rating_serving,
                'overall_rating': r.overall_rating,
            }
            for r in reviews
        ]

    def get_rating_count(self, obj):
        return len(self._counted_reviews(obj))

    def get_rating_sum(self, obj):
        """Сума overall_rating по відгуках (для сумісності з фронтовим fallback)."""
        reviews = self._counted_reviews(obj)
        if not reviews:
            return 0
        return sum((r.overall_rating for r in reviews), Decimal('0'))
    
    def validate_price_uah(self, value):
        """Перевірка ціни (має бути додатною)."""
        if value <= 0:
            raise serializers.ValidationError('Ціна повинна бути більше 0')
        return value
    
    def validate_weight_grams(self, value):
        """Перевірка ваги (має бути додатною)."""
        if value <= 0:
            raise serializers.ValidationError('Вага повинна бути більше 0')
        return value


class BorschCreateSerializer(serializers.ModelSerializer):
    """
    Серіалізатор для створення нового борщу.
    
    Обов'язкові поля: place, name (type_meat за замовчуванням 'other').
    Рейтинги ініціалізуються нулями.

    Ціна й грамовка необов'язкові (з 14.11.2026): відсутнє поле або 0 означає
    «невідомо», зберігається 0, як у решті каталогу, а дата підтвердження
    лишається null (core/facts.py). Так застосунок створює борщ лише з назвою
    («Мені принесли Борщ») і питає ціну й грамовку після того, як людина
    поїла. Від'ємне значення, як і раніше, 400.
    """
    price_uah = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False, default=Decimal('0'),
    )
    weight_grams = serializers.IntegerField(required=False, default=0)

    class Meta:
        model = Borsch
        fields = [
            'id', 'place', 'name', 'type_meat', 'price_uah',
            'weight_grams', 'photo_urls'
        ]
        read_only_fields = ['id']

    def validate_price_uah(self, value):
        """Перевірка ціни: 0 означає «невідомо», від'ємна не буває."""
        if value < 0:
            raise serializers.ValidationError("Ціна не може бути від'ємною")
        return value
    
    def validate_weight_grams(self, value):
        """Перевірка ваги: 0 означає «невідомо», від'ємна не буває."""
        if value < 0:
            raise serializers.ValidationError("Вага не може бути від'ємною")
        return value


class BorschUpdateSerializer(serializers.ModelSerializer):
    """
    Серіалізатор для оновлення борщу.
    
    Дозволяє оновлювати основні атрибути (не рейтинги).

    Ціна й грамовка тут факт (core/facts.py): будь-яке надіслане значення
    ставить дату «бачили зараз», навіть якщо воно не змінилось (людина щойно
    його підтвердила). Стерти значення (0, від'ємне) не можна: 400.
    """
    class Meta:
        model = Borsch
        fields = [
            'name', 'type_meat', 'price_uah',
            'weight_grams', 'photo_urls'
        ]
        extra_kwargs = {
            'name': {'required': False},
            'type_meat': {'required': False},
            'price_uah': {'required': False},
            'weight_grams': {'required': False},
            'photo_urls': {'required': False},
        }

    def validate_price_uah(self, value):
        if value <= 0:
            raise serializers.ValidationError('Ціна повинна бути більше 0')
        return value

    def validate_weight_grams(self, value):
        if value <= 0:
            raise serializers.ValidationError('Вага повинна бути більше 0')
        return value

    def update(self, instance, validated_data):
        now = timezone.now()
        if 'price_uah' in validated_data:
            instance.price_confirmed_at = now
        if 'weight_grams' in validated_data:
            instance.weight_confirmed_at = now
        return super().update(instance, validated_data)

    def to_representation(self, instance):
        """
        Відповідь на PATCH: борщ цілком, як у GET.

        Раніше тут були лише п'ять полів, які можна змінити, без id, дат і
        оцінок, а застосунок пропускає відповідь через mapBorsch(), що чекає
        повний борщ. Усі старі ключі лишаються, нові лише додались.
        """
        return BorschSerializer(instance, context=self.context).data


class _ConfirmField(serializers.Field):
    """`confirm`: true (усе, що вже вписано) або список ["price", "weight"]."""

    default_error_messages = {
        'invalid': 'confirm: true або список із "price" і "weight".',
    }

    def to_internal_value(self, data):
        if data is True:
            return 'all'
        if data is False or data is None:
            return []
        if isinstance(data, str):
            data = [data]
        if not isinstance(data, list) or not data:
            self.fail('invalid')
        names = []
        for item in data:
            if item not in FACT_NAMES:
                self.fail('invalid')
            if item not in names:
                names.append(item)
        return names

    def to_representation(self, value):
        return value


class BorschConfirmFactsSerializer(serializers.Serializer):
    """
    POST /api/borsches/{id}/confirm_facts/: одна відповідь на «Ціна досі 185 грн?».

    - price_uah / weight_grams: нове значення. Заповнює відсутнє (0) або
      замінює старе. Має бути більше 0: стерти значення не можна.
    - confirm: значення лишається, людина підтвердила, що воно досі таке.
      true означає всі факти, які вже вписані (і не надіслані тут же новим
      значенням); список обирає, які саме. Підтвердити відсутнє не можна.
    """

    # Межі зверху ловлять описки («1850» замість «185» ще пройде, «18500000» ні).
    price_uah = serializers.DecimalField(
        max_digits=10, decimal_places=2, required=False,
        min_value=Decimal('0.01'), max_value=Decimal('100000'),
    )
    weight_grams = serializers.IntegerField(required=False, min_value=1, max_value=10000)
    confirm = _ConfirmField(required=False)

    default_error_messages = {
        'nothing': 'Немає що записати: надішліть price_uah, weight_grams або confirm.',
    }

    def validate(self, attrs):
        borsch = self.context['borsch']
        given = {
            'price': attrs.get('price_uah'),
            'weight': attrs.get('weight_grams'),
        }
        confirm = attrs.get('confirm', [])
        current = {'price': borsch.price_uah, 'weight': borsch.weight_grams}

        if confirm == 'all':
            confirm = [
                name for name in FACT_NAMES
                if given[name] is None and not is_missing(current[name])
            ]
        else:
            missing = [
                name for name in confirm
                if given[name] is None and is_missing(current[name])
            ]
            if missing:
                labels = {'price': 'ціни', 'weight': 'грамовки'}
                raise serializers.ValidationError({
                    'confirm': [
                        f'Немає {labels[name]}, щоб її підтвердити: надішліть значення.'
                        for name in missing
                    ]
                })
            confirm = [name for name in confirm if given[name] is None]

        if given['price'] is None and given['weight'] is None and not confirm:
            raise serializers.ValidationError(self.error_messages['nothing'])

        attrs['confirm'] = confirm
        return attrs


# =============================================================================
# UserProfile серіалізатори
# =============================================================================

class UserProfileSerializer(serializers.ModelSerializer):
    """
    Серіалізатор для профілів користувачів.
    
    Містить інформацію з Google OAuth та редаговані поля.
    """
    # Додаткові поля з пов'язаної моделі User
    email = serializers.EmailField(source='user.email', read_only=True)
    username = serializers.CharField(source='user.username', read_only=True)
    
    class Meta:
        model = UserProfile
        fields = [
            'user', 'username', 'email', 'google_id',
            'given_name', 'surname', 'country', 'locale',
            'avatar_url', 'created_at', 'updated_at'
        ]
        read_only_fields = [
            'user', 'google_id', 'created_at', 'updated_at'
        ]


class UserProfileUpdateSerializer(serializers.ModelSerializer):
    """
    Серіалізатор для оновлення профілю користувача.
    
    Дозволяє редагувати: given_name, country.

    Пошта лише для читання: вхід через Google шукає обліковий запис за нею
    (oauth_google.sync_user_from_google), тож вписана вручну чужа адреса
    дозволяла б зайняти обліковий запис до першого входу власника (NAV-168).
    Пошту оновлює тільки вхід через Google.
    """
    email = serializers.EmailField(source='user.email', read_only=True)
    
    class Meta:
        model = UserProfile
        fields = ['given_name', 'email', 'country']


# =============================================================================
# «Оцінювання 3.0»: поля схеми 3 (спільні для POST/PATCH оцінки і для Столу)
# =============================================================================

class Scheme3FieldsMixin(serializers.Serializer):
    """
    Поля схеми 3 (core/scheme3.py, SPEC «Контракт API»). Усі необов'язкові:
    пропуск складника = поле відсутнє або null. Логіку схеми робить
    apply_scheme(), її кличе validate() кожного серіалізатора.
    """

    scheme = serializers.IntegerField(min_value=2, max_value=3, required=False, allow_null=True)
    meat_amount = serializers.IntegerField(min_value=0, max_value=3, required=False, allow_null=True)
    meat_taste = serializers.IntegerField(min_value=1, max_value=5, required=False, allow_null=True)
    beet_amount = serializers.IntegerField(min_value=1, max_value=3, required=False, allow_null=True)
    beet_flavor = serializers.IntegerField(min_value=1, max_value=5, required=False, allow_null=True)
    density = serializers.IntegerField(min_value=1, max_value=10, required=False, allow_null=True)
    salt = serializers.IntegerField(min_value=1, max_value=9, required=False, allow_null=True)
    serving_taste = serializers.IntegerField(min_value=1, max_value=5, required=False, allow_null=True)
    aftertaste = serializers.IntegerField(min_value=1, max_value=5, required=False, allow_null=True)
    sides = serializers.ListField(
        child=serializers.ChoiceField(choices=SIDES),
        required=False, allow_null=True, allow_empty=True, max_length=len(SIDES) * 2,
    )

    def apply_scheme(self, attrs, instance=None, require_legacy=True):
        """
        Схема 3: сирі відповіді перевіряються, клієнтські rating_* ігноруються,
        сервер рахує їх сам (core/scheme3.to_legacy_ratings); не відповіли = null.
        Схема 2 (або без scheme): стара поведінка, сім rating_* від клієнта;
        поля схеми 3 тоді не приймаються, щоб відповіді не загубились мовчки.
        """
        if 'scheme' in attrs and attrs['scheme'] is None:
            attrs.pop('scheme')
        current = (getattr(instance, 'scheme', None) or SCHEME_LEGACY) if instance is not None else SCHEME_LEGACY
        scheme = attrs.get('scheme', current)

        if scheme == SCHEME_V3:
            merged = {field: getattr(instance, field, None) for field in V3_FIELDS} if instance is not None else {}
            for field in V3_FIELDS:
                if field in attrs:
                    merged[field] = attrs[field]
            merged['sides'] = normalize_sides(merged.get('sides'))
            if merged.get('meat_amount') == 0 and merged.get('meat_taste') is not None:
                raise serializers.ValidationError({
                    'meat_taste': ["Коли м'яса нема (meat_amount 0), смак м'яса має бути null."],
                })
            overall = attrs.get('overall_rating')
            if overall is not None and overall < 1:
                raise serializers.ValidationError({
                    'overall_rating': ['У схемі 3 загальна оцінка від 1 до 10.'],
                })
            for field in SCHEME_CRITERIA:
                attrs.pop(field, None)
            attrs.update({field: merged.get(field) for field in V3_FIELDS})
            attrs.update(to_legacy_ratings(merged))
            attrs['scheme'] = SCHEME_V3
            return attrs

        sent_v3 = sorted(field for field in V3_FIELDS if attrs.get(field) is not None)
        if sent_v3:
            raise serializers.ValidationError({
                'scheme': ['Поля нової схеми (' + ', '.join(sent_v3) + ') надсилайте з scheme: 3.'],
            })
        for field in V3_FIELDS:
            attrs.pop(field, None)
        if instance is not None and getattr(instance, 'scheme', None) == SCHEME_V3:
            # Оцінку схеми 3 явно переводять у схему 2: сирі відповіді прибираємо.
            attrs.update({field: None for field in V3_FIELDS})
        missing = [
            field for field in SCHEME_CRITERIA
            if (field in attrs and attrs[field] is None)
            or (field not in attrs and (instance is None and require_legacy))
            or (field not in attrs and instance is not None and getattr(instance, field) is None)
        ]
        if missing:
            message = self.fields['rating_salt'].error_messages.get('required', "Це поле обов'язкове.")
            raise serializers.ValidationError({field: [message] for field in missing})
        attrs['scheme'] = SCHEME_LEGACY
        return attrs


# =============================================================================
# Review серіалізатори
# =============================================================================

class ReviewSerializer(serializers.ModelSerializer):
    """
    Серіалізатор для відгуків.
    
    Містить текстовий коментар та оцінки по критеріях.
    Всі rating_* поля обов'язкові (діапазон 0-10).
    """
    # Додаткові поля для відображення автора
    author_username = serializers.SerializerMethodField(read_only=True)
    borsch_name = serializers.CharField(source='borsch.name', read_only=True)

    def get_author_username(self, obj):
        """
        Публічне ім'я автора: «Ім'я П.» з профілю, ніколи нік і ніколи пошта (core.names.public_name).

        Поле лишилось author_username, бо його читає фронтенд. 12.09.2026 тут стояла пошта цілком
        (адреса Gmail), потім частина до «@». Але username з Google і є початком пошти, тож
        16.11.2026 під відгуками на проді все одно стояв початок пошти (NAV-217). Нема імені, то порожньо,
        і сторінка Борщу пише своє «Користувач N».
        """
        return public_name(getattr(obj, 'user', None))

    class Meta:
        model = Review
        fields = [
            'id', 'borsch', 'borsch_name', 'user', 'author_username',
            'temp_user_id', 'guest_name', 'message',
            'rating_salt', 'rating_meat', 'rating_beet',
            'rating_density', 'rating_aftertaste', 'rating_serving',
            'overall_rating',
            'scheme', *SCHEME3_FIELDS, 'sides',
            'created_at', 'updated_at'
        ]
        # guest_name: ім'я гостя без акаунта за «Столом» (null для решти).
        # Видно лише в оцінках, що вже публічні (core.ratings.public_reviews_q).
        # Поля схеми 3 тут лише для читання: пишуть Create / Update серіалізатори.
        read_only_fields = [
            'id', 'created_at', 'updated_at', 'guest_name',
            'scheme', *SCHEME3_FIELDS, 'sides',
        ]
    
    def validate_rating(self, value, field_name):
        """Перевірка оцінки на діапазон 0-10."""
        if value is None:
            return value
        if value < 0 or value > 10:
            raise serializers.ValidationError(
                f'Оцінка "{field_name}" повинна бути в діапазоні від 0 до 10'
            )
        return value
    
    def validate_rating_salt(self, value):
        return self.validate_rating(value, 'солоність')
    
    def validate_rating_meat(self, value):
        return self.validate_rating(value, 'м\'ясо')
    
    def validate_rating_beet(self, value):
        return self.validate_rating(value, 'буряк')
    
    def validate_rating_density(self, value):
        return self.validate_rating(value, 'густота')
    
    def validate_rating_aftertaste(self, value):
        return self.validate_rating(value, 'післясмак')
    
    def validate_rating_serving(self, value):
        return self.validate_rating(value, 'подача')
    
    def validate_overall_rating(self, value):
        return self.validate_rating(value, 'загальна')


class ReviewCreateSerializer(Scheme3FieldsMixin, serializers.ModelSerializer):
    """
    Серіалізатор для створення нового відгуку.
    
    Схема 2 (без scheme): усі сім оцінок обов'язкові, як і раніше.
    Схема 3: сирі відповіді (усі необов'язкові) і overall_rating 1–10;
    rating_* сервер рахує сам (Scheme3FieldsMixin.apply_scheme).
    """
    class Meta:
        model = Review
        fields = [
            'id', 'borsch', 'message',
            'rating_salt', 'rating_meat', 'rating_beet',
            'rating_density', 'rating_aftertaste', 'rating_serving',
            'overall_rating',
            'scheme', *SCHEME3_FIELDS, 'sides',
            'created_at', 'updated_at', 'is_flagged'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at', 'is_flagged']
        extra_kwargs = {
            'message': {'required': False, 'allow_blank': True},
        }

    def validate(self, attrs):
        return self.apply_scheme(super().validate(attrs))
    
    def validate_rating(self, value, field_name):
        """Перевірка оцінки на діапазон 0-10."""
        if value is None:
            return value
        if value < 0 or value > 10:
            raise serializers.ValidationError(
                f'Оцінка "{field_name}" повинна бути в діапазоні від 0 до 10'
            )
        return value
    
    def validate_rating_salt(self, value):
        return self.validate_rating(value, 'солоність')
    
    def validate_rating_meat(self, value):
        return self.validate_rating(value, 'м\'ясо')
    
    def validate_rating_beet(self, value):
        return self.validate_rating(value, 'буряк')
    
    def validate_rating_density(self, value):
        return self.validate_rating(value, 'густота')
    
    def validate_rating_aftertaste(self, value):
        return self.validate_rating(value, 'післясмак')
    
    def validate_rating_serving(self, value):
        return self.validate_rating(value, 'подача')
    
    def validate_overall_rating(self, value):
        return self.validate_rating(value, 'загальна')


class ReviewUpdateSerializer(Scheme3FieldsMixin, serializers.ModelSerializer):
    """
    Серіалізатор для оновлення відгуку.
    
    Дозволяє оновлювати повідомлення та оцінки. Для оцінки схеми 3 (або з
    scheme: 3 у тілі) сирі відповіді зливаються з наявними, і rating_*
    перераховуються сервером (Scheme3FieldsMixin.apply_scheme).
    """
    class Meta:
        model = Review
        fields = [
            'message',
            'rating_salt', 'rating_meat', 'rating_beet',
            'rating_density', 'rating_aftertaste', 'rating_serving',
            'overall_rating',
            'scheme', *SCHEME3_FIELDS, 'sides',
        ]
        extra_kwargs = {
            'message': {'required': False},
            'rating_salt': {'required': False},
            'rating_meat': {'required': False},
            'rating_beet': {'required': False},
            'rating_density': {'required': False},
            'rating_aftertaste': {'required': False},
            'rating_serving': {'required': False},
            'overall_rating': {'required': False},
        }

    def validate(self, attrs):
        return self.apply_scheme(super().validate(attrs), instance=self.instance, require_legacy=False)

    def validate_overall_rating(self, value):
        if value is not None and (value < 0 or value > 10):
            raise serializers.ValidationError('Оцінка "загальна" повинна бути в діапазоні від 0 до 10')
        return value


# =============================================================================
# FavoriteBorsch серіалізатори
# =============================================================================

class FavoriteBorschSerializer(serializers.ModelSerializer):
    """
    Серіалізатор для обраних борщів.

    Містить інформацію про користувача та борщ.

    `user` — HiddenField із CurrentUserDefault, а не звичайне поле. До цього
    воно було записуваним і обов'язковим, тож клієнт, який слав лише
    {"borsch": "<uuid>"} (як і має бути), отримував
    400 {"user": ["Це поле обов'язкове."]} — і додати борщ в обране з застосунку
    було неможливо взагалі. Просто зробити його read_only не досить: у моделі є
    unique_together ('user', 'borsch'), і DRF додає UniqueTogetherValidator лише
    коли всі поля обмеження присутні у валідованих даних. read_only + default дає і те,
    і те: клієнт нічого не вирішує, поле лишається у відповіді, а повторний лайк
    отримує зрозумілий 400 замість IntegrityError і 500.
    """
    borsch_detail = BorschSerializer(source='borsch', read_only=True)
    # read_only so a client cannot claim someone else's favourite, but WITH a
    # default so it still participates in the unique_together validation —
    # DRF only attaches UniqueTogetherValidator when every field of the
    # constraint resolves, and requires a default for the read-only ones.
    # HiddenField would also work but drops `user` from the response, which
    # breaks the favourites contract test in NAV-118.
    user = serializers.PrimaryKeyRelatedField(
        read_only=True,
        default=serializers.CurrentUserDefault(),
    )

    class Meta:
        model = FavoriteBorsch
        fields = ['id', 'user', 'borsch', 'borsch_detail', 'added_at']
        read_only_fields = ['id', 'user', 'added_at']


# =============================================================================
# Серіалізатор для користувача (User)
# =============================================================================

class UserSerializer(serializers.ModelSerializer):
    """
    Серіалізатор для моделі користувача Django.
    
    Використовується для відображення авторів відгуків.
    """
    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'first_name', 'last_name']
        read_only_fields = ['id', 'username', 'email']
