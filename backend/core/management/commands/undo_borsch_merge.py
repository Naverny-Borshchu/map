"""
Скасувати злиття двійника (NAV-228): повернути Борщ із тим самим id, його
оцінки, рядки Столів, обране й фото.

    python manage.py undo_borsch_merge <id BorschCheck або id злитого Борщу>
"""

import uuid

from django.core.management.base import BaseCommand, CommandError

from core.borsch_merge import MergeRefused, unmerge
from core.models import BorschCheck


class Command(BaseCommand):
    help = 'Скасувати злиття двійника Борщу (за id перевірки або id злитого Борщу).'

    def add_arguments(self, parser):
        parser.add_argument('ident')

    def handle(self, *args, ident, **options):
        try:
            key = uuid.UUID(ident)
        except ValueError:
            raise CommandError('Потрібен UUID.')
        check = (
            BorschCheck.objects.filter(pk=key).first()
            or BorschCheck.objects.filter(subject_id=key, status=BorschCheck.STATUS_MERGED)
            .order_by('-decided_at').first()
        )
        if check is None:
            raise CommandError('Такого злиття не знайдено.')
        try:
            unmerge(check.pk, decided_by='command:undo_borsch_merge')
        except MergeRefused as refused:
            raise CommandError(str(refused))
        self.stdout.write(f'Повернуто Борщ {check.subject_id} ({check.subject_name}).')
