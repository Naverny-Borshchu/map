"""
Що після людини дивиться AI: новий Борщ у закладі з іншими Борщами і нова
назва наявного Борщу (NAV-228, модель BorschCheck).

Андрій 24.11.2026: «не було функціоналу зміни назви» і «треба якась
постмодерація, що аїшка може подивитися», коли в закладі додають новий Борщ:
можливо, це той самий, просто з іншою назвою в меню.

- Новий Борщ (будь-який шлях: Стіл, додавання, миска, адмінка) у закладі, де вже
  є інші Борщі: сигнал core.signals ставить BorschCheck(kind=new) у чергу.
- Нова назва (POST /api/borsches/{id}/rename/): від staff одразу, від решти
  BorschCheck(kind=rename) у чергу, назва зміниться, коли AI пропустить.
- Сторож (~/work/nb-borsch-guard, сервісний ключ) бере чергу через
  /api/borsch-checks/ і вирішує (core/views_borsch_checks.py).

Новий Борщ AI дивиться не одразу, а коли він «осів» (BORSCH_CHECK_SETTLE_MINUTES,
10 хв): людина за хвилину після створення ще оцінює його, додає фото, Стіл
триває. Злиття чекає ще й закриття Столу та рішення по фото (borsch_merge.not_ready).
"""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .borsch_merge import not_ready
from .models import Borsch, BorschCheck
from .tables import clean_text

NAME_MIN = 3
NAME_MAX = 120
# Скільки пропозицій назви одна людина може мати в черзі одночасно.
MAX_PENDING_RENAMES = 5
RENAME_PENDING_MESSAGE = 'Нову назву перевіряє AI: зʼявиться за хвилину-дві, якщо це назва цього ж Борщу.'


class RenameRejected(Exception):
    """Назву не прийнято ще до черги: 400 (або 429 для too_many)."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def settle_minutes():
    return max(int(getattr(settings, 'BORSCH_CHECK_SETTLE_MINUTES', 10) or 0), 0)


def clean_borsch_name(raw):
    """Назва від людини: один рядок, NFC, без невидимих символів; RenameRejected, якщо не годиться."""
    name = clean_text(raw)
    if len(name) < NAME_MIN:
        raise RenameRejected('too_short', f'Назва надто коротка: щонайменше {NAME_MIN} символи.')
    if len(name) > NAME_MAX:
        raise RenameRejected('too_long', f'Назва задовга: до {NAME_MAX} символів.')
    return name


# --- новий Борщ ---------------------------------------------------------------------

def enqueue_new_borsch(borsch):
    """
    Поставити новий Борщ на перевірку двійника, якщо в його закладі вже є інші.
    Викликає сигнал post_save (core.signals) на створенні. Повертає BorschCheck або None.
    """
    if not Borsch.objects.filter(place_id=borsch.place_id).exclude(pk=borsch.pk).exists():
        return None
    return BorschCheck.objects.create(
        kind=BorschCheck.KIND_NEW, borsch=borsch, subject_id=borsch.pk,
        subject_name=borsch.name, place_id=borsch.place_id,
    )


# --- нова назва ---------------------------------------------------------------------

def rename_now(borsch, name):
    """Записати нову назву (staff або рішення AI). Повертає змінені поля."""
    borsch.name = name
    borsch.save(update_fields=['name', 'updated_at'])
    return borsch


def request_rename(borsch, raw_name, user):
    """
    Запит на нову назву. Від staff: одразу (status renamed). Від решти: у
    чергу AI (status pending). Повертає BorschCheck. RenameRejected: назва
    порожня, задовга, така сама, або людина вже має забагато пропозицій у черзі.
    """
    name = clean_borsch_name(raw_name)
    if name.casefold() == (borsch.name or '').strip().casefold():
        raise RenameRejected('same', 'Це та сама назва.')

    with transaction.atomic():
        if user.is_staff:
            old = borsch.name
            rename_now(borsch, name)
            return BorschCheck.objects.create(
                kind=BorschCheck.KIND_RENAME, borsch=borsch, subject_id=borsch.pk, subject_name=old,
                place_id=borsch.place_id, proposed_name=name, proposed_by=user,
                status=BorschCheck.STATUS_RENAMED, decided_at=timezone.now(),
                decided_by=f'staff:{user.username}', reason='Змінив модератор.',
            )

        # Повтор від тієї самої людини для того самого Борщу оновлює її пропозицію.
        mine = (
            BorschCheck.objects.select_for_update()
            .filter(kind=BorschCheck.KIND_RENAME, status=BorschCheck.STATUS_PENDING,
                    borsch=borsch, proposed_by=user)
            .first()
        )
        if mine is not None:
            mine.proposed_name = name
            mine.subject_name = borsch.name
            mine.save(update_fields=['proposed_name', 'subject_name'])
            return mine
        waiting = BorschCheck.objects.filter(
            kind=BorschCheck.KIND_RENAME, status=BorschCheck.STATUS_PENDING, proposed_by=user,
        ).count()
        if waiting >= MAX_PENDING_RENAMES:
            raise RenameRejected('too_many', 'Забагато назв чекають на перевірку: спробуйте за кілька хвилин.')
        return BorschCheck.objects.create(
            kind=BorschCheck.KIND_RENAME, borsch=borsch, subject_id=borsch.pk, subject_name=borsch.name,
            place_id=borsch.place_id, proposed_name=name, proposed_by=user,
        )


# --- черга для сторожа ------------------------------------------------------------

def wait_reason(check, now=None):
    """Чому AI ще не варто дивитись на цю перевірку (код), або None."""
    if check.kind != BorschCheck.KIND_NEW or check.borsch is None:
        return None
    now = now or timezone.now()
    if now - check.borsch.created_at < timedelta(minutes=settle_minutes()):
        return 'settling'
    problem = not_ready(check.borsch)
    return problem[0] if problem else None
