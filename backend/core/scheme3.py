"""
«Оцінювання 3.0» (NAV-216): схема оцінки 3, «скільки» і «смак» складників.

Специфікація: ~/work/nb-rating-v3/SPEC.md, розділи «Складники», «Як це стає
рейтингом», «Рішення (Андрій 16.11)», «Контракт API».

Тут три речі:
1. Поля схеми 3 і їхні межі (FIELDS, SIDES).
2. Перетворення сирих відповідей на старі сім полів 1–10 (to_legacy_ratings):
   сервер сам заповнює rating_* для схеми 3, тож середні Борщу, API і старі
   клієнти не ламаються.
3. Профіль Борщу (compute_profile): розподіл відповідей «скільки», середній
   смак, кількість. Денормалізується на Borsch.profile разом із середніми.
"""

from decimal import ROUND_HALF_UP, Decimal

SCHEME_LEGACY = 2
SCHEME_V3 = 3

SIDES = (
    'sour_cream', 'pampushky', 'garlic', 'salo', 'bread',
    'croutons', 'greens', 'onion', 'horseradish', 'chili',
)

# поле -> (мінімум, максимум)
FIELDS = {
    'meat_amount': (0, 3),    # 0 нема, 1 пару волокон, 2 кілька шматків, 3 у кожній ложці
    'meat_taste': (1, 5),     # не смакує … неймовірне
    'beet_amount': (1, 3),    # ледь є, помірно, багато
    'beet_flavor': (1, 5),    # не відчувається … насичено, аж на губах
    'density': (1, 10),       # рідка водичка … ложка стоїть
    'salt': (1, 9),           # 5 = саме те, рівно посередині
    'serving_taste': (1, 5),  # абияк … як у ресторані
    'aftertaste': (1, 5),     # хочеться чимось заїсти … хочу ще, зараз!
}
V3_FIELDS = tuple(FIELDS) + ('sides',)

# Старі шість критеріїв (overall_rating окремо: він від клієнта в обох схемах).
CRITERIA = (
    'rating_salt', 'rating_meat', 'rating_beet',
    'rating_density', 'rating_aftertaste', 'rating_serving',
)

# «Як це стає рейтингом»
MEAT_AMOUNT_SCORE = {1: 4, 2: 7, 3: 10}
BEET_AMOUNT_SCORE = {1: 3, 2: 6, 3: 10}

LEGACY_IMPORT_PREFIX = 'legacy-import'


def _five_to_ten(value):
    """1→2, 2→4, 3→6, 4→8, 5→10."""
    return None if value is None else value * 2


def _salt_to_ten(value):
    """Сіль 1–9 -> стара шкала 1–10 (5 = норм): 1–8 як є, 9 -> 10."""
    if value is None:
        return None
    return 10 if value >= 9 else value


def _avg(*scores):
    present = [Decimal(s) for s in scores if s is not None]
    if not present:
        return None
    return (sum(present) / len(present)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)


def to_legacy_ratings(values):
    """
    Сирі відповіді схеми 3 -> rating_* (Decimal 1–10 або None, якщо складник
    пропустили). values: словник з полями FIELDS (відсутнє = None).
    """
    get = values.get
    meat_amount = get('meat_amount')
    if meat_amount == 0:
        # «Нема»: поле порожнє, щоб не топити Борщ без м'яса.
        rating_meat = None
    else:
        rating_meat = _avg(MEAT_AMOUNT_SCORE.get(meat_amount), _five_to_ten(get('meat_taste')))
    return {
        'rating_meat': rating_meat,
        'rating_beet': _avg(BEET_AMOUNT_SCORE.get(get('beet_amount')), _five_to_ten(get('beet_flavor'))),
        'rating_density': _avg(get('density')),
        'rating_salt': _avg(_salt_to_ten(get('salt'))),
        'rating_serving': _avg(_five_to_ten(get('serving_taste'))),
        'rating_aftertaste': _avg(_five_to_ten(get('aftertaste'))),
    }


def normalize_sides(sides):
    """None лишається None (пропуск), список без повторів у сталому порядку."""
    if sides is None:
        return None
    chosen = set(sides)
    return [code for code in SIDES if code in chosen]


# =============================================================================
# Профіль Борщу
# =============================================================================

def _mean(values, digits=1):
    if not values:
        return None
    return round(sum(float(v) for v in values) / len(values), digits)


def _is_legacy_import(review):
    return (getattr(review, 'temp_user_id', '') or '').startswith(LEGACY_IMPORT_PREFIX)


def _legacy_value(review, field):
    """
    Солоність / густина з каталогу засновників (рішення 3, 16.11).
    Густина 1–10 як є. Солоність на шкалу профілю 1–9: 1–8 як є, 9 і 10 -> 9.
    0 у каталозі означає порожній рядок імпорту (усі сім полів 0), не «1».
    """
    value = getattr(review, field, None)
    if value is None or value < 1:
        return None
    if field == 'rating_salt' and value > 9:
        return 9
    return value


def compute_profile(reviews):
    """
    profile з контракту API для вже відфільтрованих (публічних) оцінок Борщу.
    Чиста функція: працює і з моделями, і з історичними моделями міграції.
    """
    reviews = list(reviews)
    v3 = [r for r in reviews if getattr(r, 'scheme', None) == SCHEME_V3]
    legacy = [r for r in reviews if getattr(r, 'scheme', None) != SCHEME_V3 and _is_legacy_import(r)]

    def counts(field, low, high):
        found = [getattr(r, field) for r in v3 if getattr(r, field) is not None]
        return {'counts': [found.count(v) for v in range(low, high + 1)], 'n': len(found)}

    def taste(field):
        found = [getattr(r, field) for r in v3 if getattr(r, field) is not None]
        return {'mean': _mean(found), 'n': len(found)}

    def scale(field, legacy_field, with_extremes=False):
        new = [getattr(r, field) for r in v3 if getattr(r, field) is not None]
        old = [v for v in (_legacy_value(r, legacy_field) for r in legacy) if v is not None]
        everything = [float(v) for v in new + old]
        result = {'mean': _mean(everything), 'n': len(new), 'legacy_n': len(old)}
        if with_extremes:
            result['low'] = sum(1 for v in everything if v <= 3)
            result['high'] = sum(1 for v in everything if v >= 7)
        return result

    answered_sides = [r.sides for r in v3 if r.sides is not None]
    sides = {
        'counts': {code: sum(1 for s in answered_sides if code in s) for code in SIDES},
        'n': len(answered_sides),
        'none': sum(1 for s in answered_sides if len(s) == 0),
    }

    return {
        'reviews': len(v3),
        'meat_amount': counts('meat_amount', 0, 3),
        'beet_amount': counts('beet_amount', 1, 3),
        'beet_flavor': counts('beet_flavor', 1, 5),
        'density': scale('density', 'rating_density'),
        'salt': scale('salt', 'rating_salt', with_extremes=True),
        'sides': sides,
        'meat_taste': taste('meat_taste'),
        'aftertaste': taste('aftertaste'),
        'serving_taste': taste('serving_taste'),
    }


def empty_profile():
    return compute_profile([])
