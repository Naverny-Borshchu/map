"""
Черга перевірок Борщу для AI (NAV-228): двійники й нові назви.

    GET  /api/borsch-checks/?status=pending[&ready=1]   черга, найстаріші першими
    POST /api/borsch-checks/{id}/decide/                рішення

ready=1: лише те, на що AI вже варто дивитись (новий Борщ «осів», Стіл
закрито, фото вирішено; core.borsch_checks.wait_reason). Кожен запис несе
сам Борщ і всі інші Борщі того самого закладу.

Рішення:
- kind=new: distinct (окрема страва) | merge (into: id наявного Борщу,
  keep_name: existing | new) | unsure (лишити людині);
- kind=rename: approve | reject | unsure.
Злиття, яке зараз неможливе (Стіл відкрито, фото на перевірці, обидва на
одному Столі), дає 409 з code; запис лишається pending.

Хто: staff або користувач із правом core.moderate_borsches (сторож двійників
ходить із сервісним ключем `Authorization: Service <ключ>`). Решті 403.
"""

import json

from django.db import transaction
from django.utils import timezone
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework_simplejwt.authentication import JWTAuthentication

from .auth_service import ServiceTokenAuthentication
from .borsch_checks import rename_now, wait_reason
from .borsch_merge import MergeRefused, merge_borsch
from .models import Borsch, BorschCheck, ServiceToken
from .pagination import CustomPageNumberPagination
from .ratings import public_reviews_q

VERDICT_MAX_CHARS = 20000
QUEUE_SCAN = 200

_datetime = serializers.DateTimeField()


def _dt(value):
    return _datetime.to_representation(value) if value else None


class CanModerateBorsches(permissions.BasePermission):
    message = 'Вирішувати перевірки Борщів може лише модератор.'

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user and user.is_authenticated and user.is_active
            and (user.is_staff or user.has_perm('core.moderate_borsches'))
        )


class DecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=['distinct', 'merge', 'unsure', 'approve', 'reject'])
    into = serializers.UUIDField(required=False, allow_null=True, default=None)
    keep_name = serializers.ChoiceField(choices=['existing', 'new'], required=False, default='existing')
    reason = serializers.CharField(required=False, allow_blank=True, max_length=2000, default='')
    verdict = serializers.JSONField(required=False, allow_null=True, default=None)

    def validate_verdict(self, value):
        if value is not None and len(json.dumps(value, ensure_ascii=False)) > VERDICT_MAX_CHARS:
            raise serializers.ValidationError(f'Висновок завеликий: до {VERDICT_MAX_CHARS} символів JSON.')
        return value


def borsch_card(borsch):
    """Що AI треба знати про Борщ, щоб порівняти його з іншими."""
    reviews = borsch.reviews.filter(public_reviews_q())
    last = reviews.order_by('-created_at').values_list('created_at', flat=True).first()
    return {
        'id': str(borsch.id),
        'name': borsch.name,
        'type_meat': borsch.type_meat,
        'price_uah': str(borsch.price_uah),
        'weight_grams': borsch.weight_grams,
        'price_confirmed_at': _dt(borsch.price_confirmed_at),
        'weight_confirmed_at': _dt(borsch.weight_confirmed_at),
        'dish_features': borsch.dish_features or '',
        'photo_count': len(borsch.photo_urls or []),
        'created_at': _dt(borsch.created_at),
        'rating_count': reviews.count(),
        'overall_rating': str(borsch.overall_rating),
        'last_rated_at': _dt(last),
        'tables': borsch.tables.count(),
    }


def check_item(check):
    place = check.place
    others = Borsch.objects.filter(place=place).exclude(pk=check.subject_id).order_by('created_at', 'id')
    return {
        'id': str(check.id),
        'kind': check.kind,
        'status': check.status,
        'created_at': _dt(check.created_at),
        'subject_id': str(check.subject_id),
        'subject_name': check.subject_name,
        'proposed_name': check.proposed_name,
        'place': {
            'id': str(place.id), 'name': place.name, 'address': place.address,
            'city': place.city, 'country': place.country,
        },
        'borsch': borsch_card(check.borsch) if check.borsch_id else None,
        'others': [borsch_card(b) for b in others],
        'wait': wait_reason(check),
    }


def decision_payload(check):
    return {
        'id': str(check.id),
        'kind': check.kind,
        'status': check.status,
        'decided_by': check.decided_by,
        'decided_at': _dt(check.decided_at),
        'reason': check.reason,
        'merged_into': str(check.merged_into_ref) if check.merged_into_ref else None,
    }


class BorschCheckViewSet(viewsets.GenericViewSet):
    """Див. docstring модуля."""

    # Сервісний ключ діє лише на модерації (фото й Борщів).
    authentication_classes = [JWTAuthentication, ServiceTokenAuthentication]
    permission_classes = [CanModerateBorsches]
    pagination_class = CustomPageNumberPagination
    queryset = BorschCheck.objects.select_related('borsch', 'place')

    def list(self, request):
        wanted = request.query_params.get('status', BorschCheck.STATUS_PENDING)
        allowed = {choice for choice, _ in BorschCheck.STATUS_CHOICES}
        if wanted not in allowed:
            return Response(
                {'status': [f'Один із: {", ".join(sorted(allowed))}.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        queryset = self.get_queryset().filter(status=wanted).order_by('created_at', 'id')
        if request.query_params.get('ready') in ('1', 'true'):
            queryset = [c for c in queryset[:QUEUE_SCAN] if wait_reason(c) is None]
        page = self.paginate_queryset(queryset)
        return self.get_paginated_response([check_item(c) for c in page])

    @action(detail=True, methods=['post'], url_path='decide')
    def decide(self, request, pk=None):
        self.get_object()  # 404 і права, як на будь-якому detail
        with transaction.atomic():
            # замок: два рішення одночасно не застосуються обидва. Лише рядок перевірки
            # (of=self): borsch nullable, тож select_related дає LEFT JOIN, а Postgres не
            # ставить FOR UPDATE на nullable бік зовнішнього зʼєднання (на SQLite тестів
            # FOR UPDATE не виконується зовсім, тож там цього не видно).
            check = (
                BorschCheck.objects.select_for_update(of=('self',))
                .select_related('borsch', 'place').get(pk=pk)
            )
            return self._decide(request, check)

    def _decide(self, request, check):
        serializer = DecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        decided_by = 'ai' if isinstance(request.auth, ServiceToken) else f'staff:{request.user.username}'
        decision = data['decision']

        if check.status != BorschCheck.STATUS_PENDING:
            return Response(
                {'error': 'Рішення щодо цієї перевірки вже ухвалено.', 'code': 'not_pending'},
                status=status.HTTP_409_CONFLICT,
            )
        if check.borsch_id is None:
            self._close(check, BorschCheck.STATUS_GONE, decided_by, 'Борщу вже нема.', data['verdict'])
            return Response({'error': 'Борщу вже нема.', 'code': 'gone'}, status=status.HTTP_409_CONFLICT)

        allowed = {
            BorschCheck.KIND_NEW: ('distinct', 'merge', 'unsure'),
            BorschCheck.KIND_RENAME: ('approve', 'reject', 'unsure'),
        }[check.kind]
        if decision not in allowed:
            return Response(
                {'decision': [f'Для цієї перевірки: {", ".join(allowed)}.']},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if decision == 'merge':
            into = data.get('into')
            if not into or str(into) == str(check.subject_id):
                return Response({'into': ['Вкажіть id іншого Борщу цього закладу.']},
                                status=status.HTTP_400_BAD_REQUEST)
            if not Borsch.objects.filter(pk=into, place_id=check.place_id).exists():
                return Response({'into': ['Такого Борщу в цьому закладі нема.']},
                                status=status.HTTP_400_BAD_REQUEST)
            try:
                check = merge_borsch(
                    check.subject_id, into, keep_name=data['keep_name'], decided_by=decided_by,
                    reason=data['reason'], verdict=data['verdict'], check=check,
                )
            except MergeRefused as refused:
                return Response({'error': str(refused), 'code': refused.code}, status=status.HTTP_409_CONFLICT)
            return Response(decision_payload(check))

        if decision == 'approve':
            rename_now(check.borsch, check.proposed_name)
            self._close(check, BorschCheck.STATUS_RENAMED, decided_by, data['reason'], data['verdict'])
        else:
            final = {
                'distinct': BorschCheck.STATUS_DISTINCT,
                'reject': BorschCheck.STATUS_REJECTED,
                'unsure': BorschCheck.STATUS_UNSURE,
            }[decision]
            self._close(check, final, decided_by, data['reason'], data['verdict'])
        return Response(decision_payload(check))

    @staticmethod
    def _close(check, final_status, decided_by, reason, verdict):
        check.status = final_status
        check.decided_at = timezone.now()
        check.decided_by = decided_by
        check.reason = reason or ''
        check.verdict = verdict
        check.save(update_fields=['status', 'decided_at', 'decided_by', 'reason', 'verdict'])
