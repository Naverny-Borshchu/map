"""
Одна оцінка на людину на Борщ і не більше двох нових оцінок на день.

Андрій 16.11.2026:
- «одна оцінка на людину на Борщ, повторна оновлює попередню» (приводом стали
  дві оцінки того самого Борщу від однієї людини з різницею в 2 хвилини);
- «І можливо не давати дегустувати більш ніж 2 борщі за день з профілю? Типу
  це мало ймовірно».

Правила для оцінок поза Столом (table_id = null):
- людина = акаунт; для гостя (без акаунта) temp_user_id;
- повторна оцінка того самого Борщу оновлює наявну на місці (найновішу з тих,
  що рахуються; якщо всі позначені, найновішу позначену):
  created_at і позначка модерації (is_flagged, moderation_reason) лишаються;
- нових оцінок не більше settings.DAILY_REVIEW_LIMIT (2) за календарний день
  за київським часом; 0 вимикає ліміт. Оновлення, оцінки за Столом і staff не
  рахуються й не обмежуються.
Оцінки за Столом мають свої правила (core/views_tables.py) і тут не чіпаються.
"""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from .models import Review
from .scheme3 import CRITERIA, V3_FIELDS

KYIV = ZoneInfo('Europe/Kyiv')

# Поля, які нова оцінка повністю замінює в наявній (решта, зокрема created_at,
# is_flagged, moderation_reason, user, temp_user_id, лишається як була).
REPLACED_FIELDS = ('message', *CRITERIA, 'overall_rating', 'scheme', *V3_FIELDS)

_COUNT_WORDS = {2: 'дві', 3: 'три', 4: 'чотири'}


def daily_limit():
    """Скільки нових оцінок на день; 0 або менше = без ліміту."""
    return max(int(getattr(settings, 'DAILY_REVIEW_LIMIT', 2) or 0), 0)


def kyiv_day(now=None):
    """(початок сьогоднішнього дня, початок завтрашнього) за київським часом."""
    local = timezone.localtime(now or timezone.now(), KYIV)
    start = datetime.combine(local.date(), time.min, tzinfo=KYIV)
    end = datetime.combine(local.date() + timedelta(days=1), time.min, tzinfo=KYIV)
    return start, end


def identity(user=None, temp_user_id=''):
    """Фільтр «ця людина»: акаунт, а без нього temp_user_id гостя (або None)."""
    if user is not None and user.is_authenticated:
        return {'user': user}
    temp_user_id = (temp_user_id or '').strip()
    if temp_user_id:
        return {'user__isnull': True, 'temp_user_id': temp_user_id}
    return None


def existing_review(borsch_id, who):
    """
    Оцінка цього Борщу від цієї людини поза Столом, яку оновлює повторна, або None:
    найновіша з тих, що рахуються (не позначені); якщо всі позначені, найновіша
    з позначених (вона й лишиться позначеною). Так повтор оновлює оцінку, що
    стоїть у рейтингу, а не сховану модерацією копію поруч з нею.
    """
    return (
        Review.objects.filter(borsch_id=borsch_id, table__isnull=True, **who)
        .order_by('is_flagged', '-created_at', '-id')
        .first()
    )


def today_count(who, now=None):
    """Скільки нових оцінок поза Столом людина створила сьогодні (Київ)."""
    start, end = kyiv_day(now)
    return Review.objects.filter(
        table__isnull=True, created_at__gte=start, created_at__lt=end, **who
    ).count()


def limit_message(limit):
    if limit == 1:
        head = 'Сьогодні вже є твоя оцінка.'
    else:
        word = _COUNT_WORDS.get(limit)
        head = f'Сьогодні вже є {word} твої оцінки.' if word else f'Сьогодні вже є {limit} твоїх оцінок.'
    return f'{head} Наступний Борщ оціниш завтра.'


def limit_reached(who, is_staff=False, now=None):
    """Повертає тіло відповіді 429, якщо нова оцінка вже понад ліміт, інакше None."""
    limit = daily_limit()
    if not limit or is_staff:
        return None
    if today_count(who, now) < limit:
        return None
    return {
        'code': 'daily_limit',
        'detail': limit_message(limit),
        'limit': limit,
        'resets_at': kyiv_day(now)[1].isoformat(),
    }


def today_state(who, borsch_id=None, is_staff=False, now=None):
    """Тіло GET /api/reviews/today/."""
    limit = None if is_staff else (daily_limit() or None)
    count = today_count(who, now)
    return {
        'count': count,
        'limit': limit,
        'remaining': None if limit is None else max(limit - count, 0),
        'resets_at': kyiv_day(now)[1].isoformat(),
        'already_rated': bool(borsch_id) and existing_review(borsch_id, who) is not None,
    }


def replace_payload(review, validated):
    """Оновлення на місці: нова оцінка повністю замінює попередню."""
    for field in REPLACED_FIELDS:
        if field == 'message':
            value = validated.get('message', '')
        else:
            value = validated.get(field)
        setattr(review, field, value)
    return review
