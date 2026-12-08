"""
Користувач і сервісний ключ для сторожа фото (NAV-218).

    python manage.py create_photo_guard_user --username photo-guard > key.txt

Створює (або бере наявного) звичайного, не staff, користувача з правами
core.moderate_photos і core.moderate_borsches (з NAV-228 той самий ключ має
сторож двійників Борщу), відкликає його попередні сервісні ключі, створює новий і
друкує в stdout ЛИШЕ сирий ключ одним рядком. Усі повідомлення йдуть у stderr,
тож перенаправлений у файл (chmod 600) ключ ніде не показується. Пароля в
користувача нема (вхід в API лише через Google): ключ і є його вхід.
"""

from django.contrib.auth.models import Permission, User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.auth_service import issue_token
from core.models import ServiceToken


class Command(BaseCommand):
    help = "Створити користувача сторожа фото й новий сервісний ключ (ключ лише в stdout)."

    def add_arguments(self, parser):
        parser.add_argument('--username', default='photo-guard')
        parser.add_argument('--token-name', default='photo-guard')

    def handle(self, *args, **options):
        username = options['username'].strip()
        if not username:
            raise CommandError('Порожній --username.')
        permissions = list(Permission.objects.filter(
            content_type__app_label='core', codename__in=['moderate_photos', 'moderate_borsches'],
        ))
        if len(permissions) != 2:
            raise CommandError('Нема прав moderate_photos / moderate_borsches: спершу migrate.')

        with transaction.atomic():
            user, created = User.objects.get_or_create(username=username)
            if user.is_staff or user.is_superuser:
                raise CommandError(
                    f'Користувач {username} має права staff: сервісний ключ для нього не створюю.'
                )
            if created:
                user.set_unusable_password()
                user.save(update_fields=['password'])
            if not user.is_active:
                user.is_active = True
                user.save(update_fields=['is_active'])
            user.user_permissions.add(*permissions)
            revoked = ServiceToken.objects.filter(user=user, revoked=False).update(revoked=True)
            token, key = issue_token(user, options['token_name'])

        self.stderr.write(
            f"{'Створено' if created else 'Взято наявного'} користувача {username} "
            f"(не staff, права core.moderate_photos і core.moderate_borsches). Відкликано старих ключів: {revoked}. "
            f"Новий ключ #{token.pk} надруковано в stdout."
        )
        self.stdout.write(key)
