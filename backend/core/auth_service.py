"""
Сервісні ключі: `Authorization: Service <ключ>` (модель ServiceToken).

Для служб без людини, яким потрібен акаунт, а входу за паролем в API нема
(лише Google). Перша така служба: сторож фото (NAV-218).

Ключ дає рівно права свого користувача (звичайного, не staff) і лише на
тих в'юсетах, які явно додали цю автентифікацію (core/views_photos.py). У базі
лише sha256: ключ випадковий (256 біт), тож солі й повільного хешу не треба.
"""

import hashlib
import secrets

from django.utils import timezone
from rest_framework import authentication, exceptions

KEYWORD = 'Service'
KEY_PREFIX = 'nbsvc_'


def hash_key(key):
    return hashlib.sha256(key.encode('utf-8')).hexdigest()


def issue_token(user, name):
    """Новий ключ: повертає (ServiceToken, сирий ключ). Сирий ключ ніде не зберігається."""
    from .models import ServiceToken

    key = KEY_PREFIX + secrets.token_urlsafe(32)
    token = ServiceToken.objects.create(user=user, name=name, key_hash=hash_key(key))
    return token, key


class ServiceTokenAuthentication(authentication.BaseAuthentication):
    """`Authorization: Service <ключ>` → користувач ключа. Чужі заголовки пропускає."""

    def authenticate(self, request):
        header = authentication.get_authorization_header(request).split()
        if not header or header[0].decode('latin-1').lower() != KEYWORD.lower():
            return None
        if len(header) != 2:
            raise exceptions.AuthenticationFailed('Неправильний заголовок Service.')
        try:
            key = header[1].decode('ascii')
        except UnicodeDecodeError:
            raise exceptions.AuthenticationFailed('Неправильний сервісний ключ.')

        from .models import ServiceToken

        token = (
            ServiceToken.objects.select_related('user')
            .filter(key_hash=hash_key(key), revoked=False)
            .first()
        )
        if token is None or not token.user.is_active:
            raise exceptions.AuthenticationFailed('Сервісний ключ недійсний або відкликаний.')
        ServiceToken.objects.filter(pk=token.pk).update(last_used_at=timezone.now())
        return token.user, token

    def authenticate_header(self, request):
        return KEYWORD
