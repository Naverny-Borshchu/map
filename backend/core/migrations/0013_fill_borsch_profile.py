"""
Заповнити Borsch.profile для кожного наявного Борщу.

Оцінок схеми 3 на момент міграції ще нема, тож профіль складається з
солоності й густини каталогу засновників (temp_user_id «legacy-import…»,
рішення 3 Андрія 16.11): густина 1–10 як є, солоність на шкалу профілю 1–9
(1–8 як є, 9 і 10 -> 9), 0 (порожній рядок імпорту) не береться.
Видимість та сама, що для overall_rating (public_reviews_q).

Функція профілю тут заморожена копія core.scheme3.compute_profile (тест
порівнює їхні результати): міграція має рахувати так само й через рік.

Зворотна: profile = null, а null у шести rating_* (з'являються лише в
оцінках схеми 3) заповнюються значенням overall_rating тієї ж оцінки, щоб
зворотна 0012 могла повернути NOT NULL.
"""

from django.db import migrations
from django.db.models import Q

SIDES = (
    'sour_cream', 'pampushky', 'garlic', 'salo', 'bread',
    'croutons', 'greens', 'onion', 'horseradish', 'chili',
)
CRITERIA = (
    'rating_salt', 'rating_meat', 'rating_beet',
    'rating_density', 'rating_aftertaste', 'rating_serving',
)


def _mean(values):
    if not values:
        return None
    return round(sum(float(v) for v in values) / len(values), 1)


def compute_profile(reviews):
    reviews = list(reviews)
    v3 = [r for r in reviews if r.scheme == 3]
    legacy = [r for r in reviews if r.scheme != 3 and (r.temp_user_id or '').startswith('legacy-import')]

    def counts(field, low, high):
        found = [getattr(r, field) for r in v3 if getattr(r, field) is not None]
        return {'counts': [found.count(v) for v in range(low, high + 1)], 'n': len(found)}

    def taste(field):
        found = [getattr(r, field) for r in v3 if getattr(r, field) is not None]
        return {'mean': _mean(found), 'n': len(found)}

    def scale(field, legacy_field, with_extremes=False):
        new = [getattr(r, field) for r in v3 if getattr(r, field) is not None]
        old = [getattr(r, legacy_field) for r in legacy
               if getattr(r, legacy_field) is not None and getattr(r, legacy_field) >= 1]
        if legacy_field == 'rating_salt':
            # шкала профілю 1–9: каталог 1–8 як є, 9 і 10 -> 9
            old = [min(v, 9) for v in old]
        everything = [float(v) for v in new + old]
        result = {'mean': _mean(everything), 'n': len(new), 'legacy_n': len(old)}
        if with_extremes:
            result['low'] = sum(1 for v in everything if v <= 3)
            result['high'] = sum(1 for v in everything if v >= 7)
        return result

    answered = [r.sides for r in v3 if r.sides is not None]
    return {
        'reviews': len(v3),
        'meat_amount': counts('meat_amount', 0, 3),
        'beet_amount': counts('beet_amount', 1, 3),
        'beet_flavor': counts('beet_flavor', 1, 5),
        'density': scale('density', 'rating_density'),
        'salt': scale('salt', 'rating_salt', with_extremes=True),
        'sides': {
            'counts': {code: sum(1 for s in answered if code in s) for code in SIDES},
            'n': len(answered),
            'none': sum(1 for s in answered if len(s) == 0),
        },
        'meat_taste': taste('meat_taste'),
        'aftertaste': taste('aftertaste'),
        'serving_taste': taste('serving_taste'),
    }


PUBLIC = (
    Q(table__isnull=True)
    | Q(table__status='closed')
    | Q(table__blind=False, user__isnull=False)
)


def forward(apps, schema_editor):
    Borsch = apps.get_model('core', 'Borsch')
    Review = apps.get_model('core', 'Review')
    by_borsch = {}
    for review in Review.objects.filter(PUBLIC):
        by_borsch.setdefault(review.borsch_id, []).append(review)
    for borsch in Borsch.objects.all().only('id'):
        Borsch.objects.filter(pk=borsch.pk).update(
            profile=compute_profile(by_borsch.get(borsch.pk, []))
        )


def backward(apps, schema_editor):
    Borsch = apps.get_model('core', 'Borsch')
    Review = apps.get_model('core', 'Review')
    Borsch.objects.update(profile=None)
    for field in CRITERIA:
        for review in Review.objects.filter(**{f'{field}__isnull': True}).only('id', 'overall_rating'):
            Review.objects.filter(pk=review.pk).update(**{field: review.overall_rating})


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0012_review_ratings_nullable'),
    ]

    operations = [
        migrations.RunPython(forward, backward),
    ]
