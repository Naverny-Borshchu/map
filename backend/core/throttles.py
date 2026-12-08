"""Окремі rate limits для створення публічних оцінок."""

from rest_framework.throttling import AnonRateThrottle, SimpleRateThrottle


class ReviewCreateIPThrottle(SimpleRateThrottle):
    scope = 'review_create_ip'

    def get_cache_key(self, request, view):
        if request.method != 'POST':
            return None
        return self.cache_format % {
            'scope': self.scope,
            'ident': self.get_ident(request),
        }


class ReviewCreateDeviceThrottle(SimpleRateThrottle):
    scope = 'review_create_device'

    def get_cache_key(self, request, view):
        if request.method != 'POST':
            return None
        device_id = request.headers.get('X-Device-ID') or request.data.get('temp_user_id')
        if not device_id:
            return None
        return self.cache_format % {
            'scope': self.scope,
            'ident': str(device_id)[:100],
        }


# =============================================================================
# «Стіл» (core/views_tables.py)
# =============================================================================
#
# Звичайні ліміти оцінок (10 на годину з IP) тут не годяться: на застіллі
# 14 людей сидять в одному Wi-Fi і кожен оцінює по три борщі, тобто з
# однієї адреси за пів години приходить 40+ оцінок. Тому в столу свої
# ліміти, а від накрутки його бережуть ліміт гостей на стіл (40), ліміт
# нових гостей з однієї адреси і те, що гостьові оцінки входять у
# публічний рейтинг лише після закриття столу.


class TableAnonRateThrottle(AnonRateThrottle):
    """
    Загальний ліміт для гостей без акаунта на ендпоінтах столу, окремий від
    глобального 'anon' (120/хв з IP). Коли ведучий показує QR, 30-40 людей
    з одного Wi-Fi відкривають стіл за хвилину, і глобальний ліміт мапи для
    них затісний.
    """

    scope = 'table_anon'


class TableCreateThrottle(SimpleRateThrottle):
    """Скільки столів людина може створити (на акаунт)."""

    scope = 'table_create'

    def get_cache_key(self, request, view):
        if request.method != 'POST' or not request.user.is_authenticated:
            return None
        return self.cache_format % {'scope': self.scope, 'ident': request.user.pk}


class TableReviewIPThrottle(SimpleRateThrottle):
    """Усі оцінки за столами з однієї адреси (і гості, і з акаунтом)."""

    scope = 'table_review_ip'

    def get_cache_key(self, request, view):
        if request.method != 'POST':
            return None
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


class TableReviewActorThrottle(SimpleRateThrottle):
    """Оцінки однієї людини: акаунт або токен гостя."""

    scope = 'table_review_actor'

    def get_cache_key(self, request, view):
        if request.method != 'POST':
            return None
        if request.user.is_authenticated:
            ident = f'user:{request.user.pk}'
        else:
            from .tables import GUEST_TOKEN_HEADER, guest_key, is_valid_guest_token
            token = request.headers.get(GUEST_TOKEN_HEADER)
            if not token and isinstance(request.data, dict):
                token = request.data.get('guest_token')
            if not is_valid_guest_token(token):
                return None
            ident = guest_key(token)
        return self.cache_format % {'scope': self.scope, 'ident': ident}


class TableClaimThrottle(SimpleRateThrottle):
    """Скільки разів людина може забирати гостьові оцінки (на акаунт)."""

    scope = 'table_claim'

    def get_cache_key(self, request, view):
        if request.method != 'POST' or not request.user.is_authenticated:
            return None
        return self.cache_format % {'scope': self.scope, 'ident': request.user.pk}


class TableGuestJoinIPThrottle(SimpleRateThrottle):
    """
    Скільки нових гостей без акаунта може з'явитись з однієї адреси.

    Викликається з views_tables лише тоді, коли гість справді новий для
    столу (визначити це може тільки база), тому get_cache_key не дивиться
    на метод.
    """

    scope = 'table_guest_join_ip'

    def get_cache_key(self, request, view):
        return self.cache_format % {'scope': self.scope, 'ident': self.get_ident(request)}


# =============================================================================
# «Тут є Борщ» (core/views_tips.py)
# =============================================================================

class TipCreateThrottle(SimpleRateThrottle):
    """Скільки підказок «тут є Борщ» людина може додати (на акаунт)."""

    scope = 'tip_create'

    def get_cache_key(self, request, view):
        if request.method != 'POST' or not request.user.is_authenticated:
            return None
        return self.cache_format % {'scope': self.scope, 'ident': request.user.pk}


class TipVoteThrottle(SimpleRateThrottle):
    """Голоси «так, є» / «вже нема» (на акаунт)."""

    scope = 'tip_vote'

    def get_cache_key(self, request, view):
        if request.method != 'POST' or not request.user.is_authenticated:
            return None
        return self.cache_format % {'scope': self.scope, 'ident': request.user.pk}
