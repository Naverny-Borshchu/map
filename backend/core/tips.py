"""
Правила підказок «тут є Борщ» (модель Tip, API core/views_tips.py).

- Підтверджена: хоча б одна людина, крім автора, сказала «так, є».
- Вже нема: двоє сказали «вже нема» (автор теж рахується: він знає, що
  прибрали з меню), або один staff.
- Оцінено (converted): борщ у цьому закладі отримав першу публічну оцінку
  (core.ratings.public_reviews_q). Ставиться сама з сигналів Review і Table,
  тож працює для будь-якого шляху оцінки: звичайна, за столом, адмінка.
- Після «вже нема» чи «оцінено» за підказку не голосують; у закладі знову
  можна додати нову.
- Один голос на людину; повторний голос того самого виду нічого не міняє,
  протилежний замінює попередній (у меню справді щось змінилось).
"""

import re

from django.utils import timezone

from .models import Review, Tip, TipVote
from .ratings import public_reviews_q
from .tables import clean_text

NOTE_MAX = 140
GONE_VOTES_NEEDED = 2
_LINK_RE = re.compile(r'(https?://|www\.)', re.IGNORECASE)


def clean_note(raw):
    """Повертає (примітка, None) або (None, помилка)."""
    note = clean_text(raw)
    if len(note) > NOTE_MAX:
        return None, f'Примітка задовга: до {NOTE_MAX} символів.'
    if _LINK_RE.search(note):
        return None, 'Примітка не може містити посилання.'
    return note, None


def place_has_public_rating(place_id):
    return (
        Review.objects.filter(borsch__place_id=place_id)
        .filter(public_reviews_q())
        .exists()
    )


def active_tip_at(place_id):
    """Чинна (open чи confirmed) підказка в закладі, найстаріша, або None."""
    return (
        Tip.objects.filter(place_id=place_id, status__in=Tip.ACTIVE_STATUSES)
        .order_by('created_at', 'id')
        .first()
    )


def compute_status(tip):
    """Стан підказки з її голосів (без запису). converted не змінюється."""
    if tip.status == Tip.STATUS_CONVERTED:
        return tip.status
    votes = list(tip.votes.select_related('user'))
    gone = [v for v in votes if v.kind == TipVote.KIND_GONE]
    confirms = [
        v for v in votes
        if v.kind == TipVote.KIND_CONFIRM and v.user_id != tip.author_id
    ]
    if len(gone) >= GONE_VOTES_NEEDED or any(v.user.is_staff for v in gone):
        return Tip.STATUS_GONE
    if confirms:
        return Tip.STATUS_CONFIRMED
    return Tip.STATUS_OPEN


def set_status(tip, status):
    if tip.status == status:
        return False
    tip.status = status
    tip.status_changed_at = timezone.now()
    tip.save(update_fields=['status', 'status_changed_at', 'updated_at'])
    return True


def record_vote(tip, user, kind):
    """Записати голос і перерахувати стан. Викликати під блокуванням підказки."""
    TipVote.objects.update_or_create(tip=tip, user=user, defaults={'kind': kind})
    set_status(tip, compute_status(tip))


def convert_tips_if_rated(place_id):
    """
    Підказки закладу стають «оцінено», щойно в нього з'явилась перша
    публічна оцінка. Повертає, скільки підказок змінилось.
    """
    if not place_id:
        return 0
    if not Tip.objects.filter(place_id=place_id, status__in=Tip.ACTIVE_STATUSES).exists():
        return 0
    if not place_has_public_rating(place_id):
        return 0
    now = timezone.now()
    return Tip.objects.filter(place_id=place_id, status__in=Tip.ACTIVE_STATUSES).update(
        status=Tip.STATUS_CONVERTED, status_changed_at=now, updated_at=now,
    )
