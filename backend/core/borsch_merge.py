"""
Злиття двійника в наявний Борщ і скасування злиття (NAV-228).

24.11.2026 у «Глеку» Андрій із друзями створив «Стіл» і вписав назву з меню:
«Справжній київський борщ з грибами та мʼясною пампушкою». На мапі цей Борщ
уже був як «Справжній київський борщ з м‘ясною пампушкою» (2023, три фото),
тож на мапі стало два Борщі там, де в меню один. Тепер новий Борщ у закладі з
іншими Борщами перевіряє AI (сторож двійників, core/views_borsch_checks.py), і
якщо це той самий Борщ, новий (source) зливається в старий (target):

- усі оцінки, рядки Столів, обране й фото переходять у target;
- та сама людина з оцінкою обох (поза Столом): рахується новіша, старіша
  позначається (правило «одна оцінка на людину на Борщ», core/review_rules.py);
- ціна й грамовка: свіжіші (за датою підтвердження) перемагають; тип мʼяса
  з source, якщо в target «інше»; особливості страви з source, якщо в target
  порожньо; назва з source, якщо так вирішили (keep_name='new': у меню вже
  нова назва);
- source видаляється, а BorschCheck(status=merged) тримає його знімок і все,
  що переїхало: unmerge() повертає як було. За subject_id старі посилання
  /api/borsches/<source>/ ведуть на target (301).

Не зливаємо (MergeRefused, сторож спробує пізніше або лишить людині):
- source ще на відкритому Столі: гості шлють оцінки на його id;
- у source є фото на перевірці: сторож фото вирішує їх за хвилину;
- обидва Борщі на одному Столі (за Столом унікальна пара людина-Борщ);
- різні заклади, той самий Борщ.
"""

import datetime
import os
import shutil
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from .facts import FACTS, is_missing
from .models import Borsch, BorschCheck, BorschPhoto, FavoriteBorsch, Review, Table, TableBorsch
from .photo_moderation import (
    PENDING_DIR_MODE, PENDING_FILE_MODE, file_path, public_file_mode, public_url,
)
from .ratings import recalculate_borsch_ratings

MERGE_FLAG_REASON = 'Злиття двійників: та сама людина оцінила обидва, рахується новіша'

# Поля target, які злиття може змінити (і unmerge повертає).
TARGET_FIELDS = (
    'name', 'type_meat', 'price_uah', 'weight_grams',
    'price_confirmed_at', 'weight_confirmed_at', 'dish_features', 'photo_urls',
)


class MergeRefused(Exception):
    """Злиття зараз неможливе. code: same, other_place, table_open, photos_pending, same_table, gone, not_merged."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


# --- JSON-знімок полів ----------------------------------------------------------

def _to_json(value):
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    return value


def snapshot(borsch, fields=None):
    """Значення полів Борщу, придатні для JSON (attname: place_id, created_by_id)."""
    if fields is None:
        fields = [f.attname for f in Borsch._meta.concrete_fields]
    return {name: _to_json(getattr(borsch, name)) for name in fields}


def _from_json(attname, value):
    field = next(f for f in Borsch._meta.concrete_fields if f.attname == attname)
    if value is None:
        return None
    return field.to_python(value)


# --- коли зливати можна -----------------------------------------------------------

def not_ready(borsch):
    """(code, message), якщо зараз зливати цей Борщ не можна, інакше None."""
    if BorschPhoto.objects.filter(borsch=borsch, status=BorschPhoto.STATUS_PENDING).exists():
        return 'photos_pending', 'У Борщу є фото на перевірці: зачекаємо рішення сторожа фото.'
    if TableBorsch.objects.filter(borsch=borsch, table__status=Table.STATUS_OPEN).exists():
        return 'table_open', 'Борщ на відкритому Столі: зачекаємо, поки Стіл закриють.'
    return None


# --- одна оцінка на людину ----------------------------------------------------------

def _flag_repeats(target, moved_ids):
    """
    Та сама людина оцінила обидва Борщі поза Столом: після злиття рахується
    найновіша з її непозначених оцінок, решта позначається. Повертає id позначених.
    """
    moved = Review.objects.filter(id__in=moved_ids, table__isnull=True, is_flagged=False)
    people = set()
    for user_id, temp_id in moved.values_list('user_id', 'temp_user_id'):
        if user_id:
            people.add(('user', user_id))
        elif (temp_id or '').strip():
            people.add(('temp', temp_id.strip()))
    flagged = []
    for kind, who in people:
        same = Review.objects.filter(borsch=target, table__isnull=True, is_flagged=False)
        same = same.filter(user_id=who) if kind == 'user' else same.filter(user__isnull=True, temp_user_id=who)
        rows = list(same.order_by('-created_at', '-id').values_list('id', flat=True))
        older = rows[1:]
        if older:
            Review.objects.filter(id__in=older).update(is_flagged=True, moderation_reason=MERGE_FLAG_REASON)
            flagged += older
    return [str(i) for i in flagged]


# --- файли фото -----------------------------------------------------------------

def _move_file(src, dst, pending):
    os.makedirs(dst.parent, exist_ok=True)
    if pending:
        os.chmod(dst.parent, PENDING_DIR_MODE)
    try:
        os.replace(src, dst)
    except OSError:
        shutil.move(str(src), str(dst))
    os.chmod(dst, PENDING_FILE_MODE if pending else public_file_mode())


def _repoint_photos(photos, new_borsch_id, moved_files):
    """
    Перенести записи BorschPhoto (і їхні файли) до іншого Борщу. Повертає
    {старий URL: новий URL} для схвалених. moved_files збирає (звідки, куди),
    щоб у разі помилки повернути файли назад.
    """
    url_map = {}
    for photo in photos:
        old_path = file_path(photo)
        old_url = photo.photo_url
        photo.borsch_id = new_borsch_id
        new_path = file_path(photo)
        if old_path.exists():
            _move_file(old_path, new_path, photo.status != BorschPhoto.STATUS_APPROVED)
            moved_files.append((old_path, new_path, photo.status != BorschPhoto.STATUS_APPROVED))
        if photo.status == BorschPhoto.STATUS_APPROVED and old_url:
            photo.photo_url = public_url(new_borsch_id, photo.file_name)
            url_map[old_url] = photo.photo_url
        photo.save(update_fields=['borsch', 'photo_url'])
    return url_map


def _undo_files(moved_files):
    for src, dst, pending in reversed(moved_files):
        try:
            if dst.exists():
                _move_file(dst, src, pending)
        except OSError:
            pass


# --- злиття ---------------------------------------------------------------------

def merge_borsch(source_id, target_id, *, keep_name='existing', decided_by, reason='', verdict=None, check=None):
    """
    Злити Борщ source у target (див. docstring модуля). keep_name: 'existing'
    (назва target) або 'new' (назва source). check: BorschCheck, який це
    вирішує (інакше створюється новий запис). Повертає BorschCheck(merged).
    """
    moved_files = []
    try:
        with transaction.atomic():
            locked = {
                b.pk: b for b in Borsch.objects.select_for_update().filter(pk__in=[source_id, target_id])
            }
            source = locked.get(UUID(str(source_id)))
            target = locked.get(UUID(str(target_id)))
            if source is None or target is None:
                raise MergeRefused('gone', 'Одного з Борщів уже нема.')
            if source.pk == target.pk:
                raise MergeRefused('same', 'Це той самий запис.')
            if source.place_id != target.place_id:
                raise MergeRefused('other_place', 'Борщі в різних закладах не зливаємо.')
            problem = not_ready(source)
            if problem:
                raise MergeRefused(*problem)
            if TableBorsch.objects.filter(
                borsch=source, table__in=TableBorsch.objects.filter(borsch=target).values('table'),
            ).exists():
                raise MergeRefused('same_table', 'Обидва Борщі були на одному Столі: це вирішує людина.')

            undo = {
                'source': snapshot(source),
                'target_before': snapshot(target, TARGET_FIELDS),
            }

            review_ids = list(Review.objects.filter(borsch=source).values_list('id', flat=True))
            Review.objects.filter(id__in=review_ids).update(borsch=target)
            undo['reviews'] = [str(i) for i in review_ids]
            undo['flagged'] = _flag_repeats(target, review_ids)

            rows = list(TableBorsch.objects.filter(borsch=source).values_list('id', flat=True))
            TableBorsch.objects.filter(id__in=rows).update(borsch=target)
            undo['table_rows'] = [str(i) for i in rows]

            undo['favorites_moved'], undo['favorites_dropped'] = [], []
            for favorite in FavoriteBorsch.objects.filter(borsch=source):
                if FavoriteBorsch.objects.filter(borsch=target, user_id=favorite.user_id).exists():
                    undo['favorites_dropped'].append(
                        {'user_id': favorite.user_id, 'added_at': _to_json(favorite.added_at)}
                    )
                    favorite.delete()
                else:
                    FavoriteBorsch.objects.filter(pk=favorite.pk).update(borsch=target)
                    undo['favorites_moved'].append(str(favorite.pk))

            photos = list(BorschPhoto.objects.filter(borsch=source))
            undo['photos'] = [{'id': str(p.id), 'photo_url': p.photo_url} for p in photos]
            url_map = _repoint_photos(photos, target.pk, moved_files)

            # Картка target: назва, факти, тип мʼяса, особливості, фото.
            if keep_name == 'new':
                target.name = source.name
            if target.type_meat == 'other' and source.type_meat != 'other':
                target.type_meat = source.type_meat
            if not (target.dish_features or '').strip() and (source.dish_features or '').strip():
                target.dish_features = source.dish_features
            stamps = {}
            for value_field, stamp_field, _ in FACTS:
                source_value, source_stamp = getattr(source, value_field), getattr(source, stamp_field)
                if is_missing(source_value):
                    continue
                target_value, target_stamp = getattr(target, value_field), getattr(target, stamp_field)
                fresher = source_stamp is not None and (target_stamp is None or source_stamp > target_stamp)
                if is_missing(target_value) or fresher:
                    setattr(target, value_field, source_value)
                    stamps[stamp_field] = source_stamp
            urls = list(target.photo_urls or [])
            for url in source.photo_urls or []:
                url = url_map.get(url, url)
                if url not in urls:
                    urls.append(url)
            target.photo_urls = urls
            target.save()
            if stamps:
                # Borsch.save ставить «зараз» новому значенню; дата має лишитись
                # тією, коли значення бачила людина.
                Borsch.objects.filter(pk=target.pk).update(**stamps)
                for field, value in stamps.items():
                    setattr(target, field, value)
            undo['target_after'] = snapshot(target, TARGET_FIELDS)

            source_name, source_pk = source.name, source.pk
            source.delete()
            recalculate_borsch_ratings(target)

            if check is None:
                check = BorschCheck(
                    kind=BorschCheck.KIND_NEW, subject_id=source_pk, subject_name=source_name,
                    place_id=target.place_id,
                )
            check.status = BorschCheck.STATUS_MERGED
            check.decided_at = timezone.now()
            check.decided_by = decided_by
            check.reason = reason or ''
            check.verdict = verdict
            check.borsch = None
            check.merged_into_ref = target.pk
            check.undo = undo
            check.save()
            return check
    except Exception:
        _undo_files(moved_files)
        raise


def merged_target_id(borsch_id):
    """Куди злито Борщ з цим id (і ланцюжок злиттів), або None."""
    current = borsch_id
    for _ in range(20):
        check = (
            BorschCheck.objects.filter(status=BorschCheck.STATUS_MERGED, subject_id=current)
            .order_by('-decided_at')
            .first()
        )
        if check is None or check.merged_into_ref is None:
            return None
        current = check.merged_into_ref
        if Borsch.objects.filter(pk=current).exists():
            return current
    return None


# --- скасування -----------------------------------------------------------------

def unmerge(check_id, *, decided_by):
    """
    Повернути Борщ, злитий цим BorschCheck: той самий id, ті самі поля, його
    оцінки, рядки Столів, обране й фото. Поля target повертаються лише там, де
    вони досі такі, якими їх зробило злиття (пізнішу правку не перетираємо).
    """
    moved_files = []
    try:
        with transaction.atomic():
            check = BorschCheck.objects.select_for_update().get(pk=check_id)
            if check.status != BorschCheck.STATUS_MERGED or not check.undo:
                raise MergeRefused('not_merged', 'Це не злиття, або його вже скасовано.')
            target = Borsch.objects.select_for_update().filter(pk=check.merged_into_ref).first()
            if target is None:
                raise MergeRefused('gone', 'Борщу, в який злили, вже нема.')
            undo = check.undo
            values = {name: _from_json(name, value) for name, value in undo['source'].items()}
            if Borsch.objects.filter(pk=values['id']).exists():
                raise MergeRefused('same', 'Борщ із цим id уже є.')
            source = Borsch(**values)
            Borsch.objects.bulk_create([source])
            # auto_now_add/auto_now на вставці ставлять «зараз»: повертаємо справжні дати.
            Borsch.objects.filter(pk=source.pk).update(
                created_at=values['created_at'], updated_at=values['updated_at'],
            )

            Review.objects.filter(id__in=undo.get('reviews', []), borsch=target).update(borsch=source)
            Review.objects.filter(
                id__in=undo.get('flagged', []), is_flagged=True, moderation_reason=MERGE_FLAG_REASON,
            ).update(is_flagged=False, moderation_reason='')
            TableBorsch.objects.filter(id__in=undo.get('table_rows', []), borsch=target).update(borsch=source)
            FavoriteBorsch.objects.filter(id__in=undo.get('favorites_moved', []), borsch=target).update(borsch=source)
            for dropped in undo.get('favorites_dropped', []):
                FavoriteBorsch.objects.get_or_create(user_id=dropped['user_id'], borsch=source)

            photo_ids = [p['id'] for p in undo.get('photos', [])]
            _repoint_photos(list(BorschPhoto.objects.filter(id__in=photo_ids, borsch=target)), source.pk, moved_files)

            after = undo.get('target_after', {})
            restore = {}
            for name, was in undo.get('target_before', {}).items():
                if name != 'photo_urls' and _to_json(getattr(target, name)) == after.get(name):
                    restore[name] = _from_json(name, was)
            # фото: прибрати з target лише ті, що додало злиття, решту лишити
            came = set(after.get('photo_urls') or []) - set(undo['target_before'].get('photo_urls') or [])
            restore['photo_urls'] = [u for u in (target.photo_urls or []) if u not in came]
            Borsch.objects.filter(pk=target.pk).update(**restore)
            target.refresh_from_db()
            recalculate_borsch_ratings(target)
            recalculate_borsch_ratings(Borsch.objects.get(pk=source.pk))

            check.status = BorschCheck.STATUS_UNDONE
            check.borsch_id = source.pk
            check.reason = (check.reason + f'\nСкасовано: {decided_by}, {timezone.now():%Y-%m-%d %H:%M}').strip()
            check.save(update_fields=['status', 'borsch', 'reason'])
            return check
    except Exception:
        _undo_files(moved_files)
        raise
