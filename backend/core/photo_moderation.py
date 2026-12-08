"""
Нові фото від людей стають публічними лише після перевірки (NAV-218).

Андрій 16.11.2026: «додай також перегляд ai-кою фотографій, щоб там точно не
було чогось що не борщ, саме на нові фотографії що юзери додаватимуть».

Шлях фото:
1. upload_photo від звичайного акаунта (і коли settings.PHOTO_MODERATION
   увімкнено): файл лягає в PENDING_PHOTOS_ROOT/<borsch_id>/<uuid>.<ext>, поза
   MEDIA_ROOT, тож nginx його не віддає; запис BorschPhoto(status=pending);
   photo_urls не змінюється.
2. Сторож (AI) чи staff вирішує через /api/photo-moderation/ або адмінку:
   - approve: файл переїжджає в MEDIA_ROOT/borsches/<id>/photos/<uuid>.<ext>
     (той самий формат URL, що й раніше) і URL дописується в photo_urls;
   - reject: файл лишається закритим у PENDING_PHOTOS_ROOT для перегляду staff.
3. Від staff (або з вимкненим перемикачем) фото одразу публічне, як раніше.

Права на диску. gunicorn працює від admin, nginx читає MEDIA_ROOT. Каталоги
й файли на перевірці закриті від інших (0750 / 0640). Під час схвалення файл
отримує ті самі права, які отримав би новий файл у MEDIA_ROOT за поточної
umask процесу (як і раніше записані фото), тож nginx його читає.
"""

import os
import shutil
import uuid
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Borsch, BorschPhoto
from .photo_upload import EXTENSIONS

CONTENT_TYPES = {
    'jpeg': 'image/jpeg',
    'png': 'image/png',
    'heic': 'image/heic',
    'heif': 'image/heif',
}
PENDING_DIR_MODE = 0o750
PENDING_FILE_MODE = 0o640
PENDING_MESSAGE = 'Фото на перевірці: зʼявиться, щойно переконаємось, що на ньому Борщ.'


class PhotoNotPending(Exception):
    """Рішення вже ухвалено (або файл зник): 409."""


def moderation_enabled():
    return bool(getattr(settings, 'PHOTO_MODERATION', True))


def needs_review(user):
    """Чи йде фото від цього користувача на перевірку."""
    return moderation_enabled() and not (user and user.is_staff)


def _process_umask():
    """umask процесу без зміни (os.umask міняє її для всіх потоків)."""
    try:
        with open('/proc/self/status', encoding='ascii') as status:
            for line in status:
                if line.startswith('Umask:'):
                    return int(line.split()[1], 8)
    except (OSError, ValueError):
        pass
    return 0o022


def public_file_mode():
    """Права, які отримав би новий файл у MEDIA_ROOT, як і раніше записані фото."""
    return 0o666 & ~_process_umask()


def _media_dir(borsch_id):
    return Path(settings.MEDIA_ROOT, 'borsches', str(borsch_id), 'photos')


def _pending_dir(borsch_id):
    return Path(settings.PENDING_PHOTOS_ROOT, str(borsch_id))


def public_url(borsch_id, file_name):
    return f"{settings.MEDIA_URL}borsches/{borsch_id}/photos/{file_name}"


def file_path(photo):
    """Де файл лежить зараз: схвалений у MEDIA_ROOT, решта в PENDING_PHOTOS_ROOT."""
    if photo.status == BorschPhoto.STATUS_APPROVED:
        return _media_dir(photo.borsch_id) / photo.file_name
    return _pending_dir(photo.borsch_id) / photo.file_name


def _write(uploaded, path, mode=None):
    with open(path, 'wb') as destination:
        for chunk in uploaded.chunks():
            destination.write(chunk)
    if mode is not None:
        os.chmod(path, mode)


def save_public(borsch, uploaded, kind):
    """
    Одразу публічно (staff або перемикач вимкнено): той самий шлях і URL, що й
    до перевірки фото. Повертає (URL, ім'я файла).
    """
    file_name = f'{uuid.uuid4().hex}{EXTENSIONS[kind]}'
    folder = _media_dir(borsch.id)
    os.makedirs(folder, exist_ok=True)
    _write(uploaded, folder / file_name)
    url = public_url(borsch.id, file_name)
    with transaction.atomic():
        locked = Borsch.objects.select_for_update().get(pk=borsch.pk)
        locked.photo_urls = list(locked.photo_urls or []) + [url]
        locked.save(update_fields=['photo_urls', 'updated_at'])
    borsch.photo_urls = locked.photo_urls
    return url, file_name


def save_pending(borsch, uploaded, kind, user):
    """Фото на перевірку: файл поза MEDIA_ROOT, запис BorschPhoto(pending)."""
    photo_id = uuid.uuid4()
    file_name = f'{photo_id.hex}{EXTENSIONS[kind]}'
    root = Path(settings.PENDING_PHOTOS_ROOT)
    folder = _pending_dir(borsch.id)
    for directory in (root, folder):
        if not directory.exists():
            os.makedirs(directory, mode=PENDING_DIR_MODE, exist_ok=True)
            os.chmod(directory, PENDING_DIR_MODE)
    path = folder / file_name
    _write(uploaded, path, PENDING_FILE_MODE)
    try:
        return BorschPhoto.objects.create(
            id=photo_id, borsch=borsch, file_name=file_name, kind=kind,
            uploaded_by=user if user and user.is_authenticated else None,
        )
    except Exception:
        path.unlink(missing_ok=True)
        raise


def record_public(borsch, file_name, kind, user, decided_by):
    """Запис про фото, яке одразу стало публічним (від staff): для журналу."""
    return BorschPhoto.objects.create(
        borsch=borsch, file_name=file_name, kind=kind, status=BorschPhoto.STATUS_APPROVED,
        uploaded_by=user if user and user.is_authenticated else None,
        decided_at=timezone.now(), decided_by=decided_by,
        photo_url=public_url(borsch.id, file_name),
    )


def decide(photo_id, decision, decided_by, reason='', verdict=None):
    """
    Застосувати рішення до фото на перевірці. decision: 'approve' | 'reject'.
    PhotoNotPending, якщо рішення вже є або файл зник.
    """
    with transaction.atomic():
        photo = BorschPhoto.objects.select_for_update().get(pk=photo_id)
        if photo.status != BorschPhoto.STATUS_PENDING:
            raise PhotoNotPending('Рішення щодо цього фото вже ухвалено.')
        source = file_path(photo)
        if not source.exists():
            raise PhotoNotPending('Файл фото не знайдено.')

        photo.decided_at = timezone.now()
        photo.decided_by = decided_by
        photo.reason = reason or ''
        photo.verdict = verdict

        if decision == 'reject':
            photo.status = BorschPhoto.STATUS_REJECTED
            photo.save(update_fields=['status', 'decided_at', 'decided_by', 'reason', 'verdict'])
            return photo

        target_dir = _media_dir(photo.borsch_id)
        os.makedirs(target_dir, exist_ok=True)
        target = target_dir / photo.file_name
        _move(source, target)
        try:
            os.chmod(target, public_file_mode())
            url = public_url(photo.borsch_id, photo.file_name)
            borsch = Borsch.objects.select_for_update().get(pk=photo.borsch_id)
            borsch.photo_urls = list(borsch.photo_urls or []) + [url]
            borsch.save(update_fields=['photo_urls', 'updated_at'])
            photo.status = BorschPhoto.STATUS_APPROVED
            photo.photo_url = url
            photo.save(update_fields=[
                'status', 'decided_at', 'decided_by', 'reason', 'verdict', 'photo_url',
            ])
        except Exception:
            # База не змінилась: повертаємо файл назад, закритим.
            _move(target, source)
            os.chmod(source, PENDING_FILE_MODE)
            raise
        return photo


def _move(source, target):
    try:
        os.replace(source, target)
    except OSError:
        # інший розділ диска: копія й видалення
        shutil.move(str(source), str(target))
