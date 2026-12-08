"""
Наявні повторні оцінки того самого Борщу від тієї самої людини (поза Столом):
рахується новіша, старіші позначаються для модерації.

Правило з 16.11.2026 (Андрій: «одна оцінка на людину на Борщ, повторна
оновлює попередню») діє для нових оцінок у core/review_rules.py. Для вже
наявних пар (акаунт, Борщ) і (temp_user_id гостя, Борщ) з кількома оцінками,
що досі рахуються (не позначені), лишаємо найновішу з них як є, а старіші
позначаємо: is_flagged = True, moderation_reason «Повторна оцінка того самого
Борщу: рахується новіша». Позначені не рахуються в публічному рейтингу (#28).
Оцінки за Столом не чіпаємо; уже позначені модерацією теж (їхня причина
лишається своя) і вони не беруть участі у виборі: якщо модерація вже сховала
новішу, рахується та, що лишилась, і ми її не ховаємо (на копії проду 16.11
так було у двох гостей, чиї новіші повтори NAV-217 позначив ще раніше; без
цього їхні оцінки зникли б з рейтингу зовсім). Потім перераховуємо рейтинг і
профіль цих Борщів.

Кожна зміна пишеться в DataFixBackup, і зворотна міграція знімає позначку
рівно з цих оцінок (там, де вона досі наша) і знову перераховує Борщі.
Скільки позначено на конкретній базі:
    DataFixBackup.objects.filter(migration='0015_flag_duplicate_reviews', field='is_flagged').count()
"""

from django.db import migrations

NAME = '0015_flag_duplicate_reviews'
REASON = 'Повторна оцінка того самого Борщу: рахується новіша'


FIELDS = (
    'rating_salt', 'rating_meat', 'rating_beet', 'rating_density',
    'rating_aftertaste', 'rating_serving', 'overall_rating',
)


def _recalculate(apps, borsch_ids):
    """
    Рейтинг і профіль цих Борщів, як core.ratings на 16.11.2026, але на
    історичних моделях (міграція має працювати і через рік, коли модель
    зміниться). Публічні = не позначені й видимі за правилом Столу (#28);
    середнє кожного поля по не-null; профіль заморожений у 0013.
    """
    if not borsch_ids:
        return
    from decimal import Decimal
    from importlib import import_module
    from django.db.models import Q
    compute_profile = import_module('core.migrations.0013_fill_borsch_profile').compute_profile
    Borsch = apps.get_model('core', 'Borsch')
    Review = apps.get_model('core', 'Review')
    public = Q(is_flagged=False) & (
        Q(table__isnull=True) | Q(table__status='closed') | Q(table__blind=False, user__isnull=False)
    )
    for borsch in Borsch.objects.filter(pk__in=borsch_ids):
        reviews = list(Review.objects.filter(public, borsch_id=borsch.pk))
        updates = {}
        for field in FIELDS:
            values = [getattr(r, field) for r in reviews if getattr(r, field) is not None]
            mean = sum(values, Decimal('0')) / len(values) if values else Decimal('0')
            updates[field] = mean.quantize(Decimal('0.1'))
        updates['profile'] = compute_profile(reviews)
        Borsch.objects.filter(pk=borsch.pk).update(**updates)


def forward(apps, schema_editor):
    Review = apps.get_model('core', 'Review')
    Backup = apps.get_model('core', 'DataFixBackup')
    groups = {}
    for review in (
        # лише ті, що рахуються: позначені модерацією не чіпаємо і не вибираємо
        Review.objects.filter(table__isnull=True, is_flagged=False)
        .only('id', 'borsch_id', 'user_id', 'temp_user_id', 'created_at', 'is_flagged', 'moderation_reason')
        .order_by('-created_at', '-id')
    ):
        if review.user_id:
            who = ('user', review.user_id)
        elif review.temp_user_id:
            who = ('guest', review.temp_user_id)
        else:
            continue
        groups.setdefault((who, review.borsch_id), []).append(review)

    backups, flagged, borsch_ids = [], [], set()
    for (_who, borsch_id), reviews in groups.items():
        for older in reviews[1:]:  # перша = найновіша з тих, що рахуються, лишається
            backups += [
                Backup(migration=NAME, model='review', object_id=str(older.pk), field='is_flagged',
                       old_value='False', new_value='True'),
                Backup(migration=NAME, model='review', object_id=str(older.pk), field='moderation_reason',
                       old_value=older.moderation_reason, new_value=REASON),
            ]
            flagged.append(older.pk)
            borsch_ids.add(borsch_id)
    if flagged:
        Review.objects.filter(pk__in=flagged).update(is_flagged=True, moderation_reason=REASON)
        Backup.objects.bulk_create(backups)
        print(f'\n  {NAME}: позначено старіших оцінок: {len(flagged)}, Борщів: {len(borsch_ids)}')
    _recalculate(apps, borsch_ids)


def backward(apps, schema_editor):
    Review = apps.get_model('core', 'Review')
    Backup = apps.get_model('core', 'DataFixBackup')
    entries = Backup.objects.filter(migration=NAME, model='review')
    reasons = {e.object_id: e.old_value for e in entries if e.field == 'moderation_reason'}
    ids = [e.object_id for e in entries if e.field == 'is_flagged']
    borsch_ids = set()
    for review in Review.objects.filter(pk__in=ids, is_flagged=True, moderation_reason=REASON):
        Review.objects.filter(pk=review.pk).update(
            is_flagged=False, moderation_reason=reasons.get(str(review.pk)) or '',
        )
        borsch_ids.add(review.borsch_id)
    entries.delete()
    _recalculate(apps, borsch_ids)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0014_borsch_photo_service_token'),
    ]

    operations = [
        migrations.RunPython(forward, backward),
    ]
