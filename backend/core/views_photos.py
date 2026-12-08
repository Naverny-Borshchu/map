"""
Перевірка нових фото (NAV-218): черга, файл і рішення.

    GET  /api/photo-moderation/?status=pending   черга, найстаріші першими
    GET  /api/photo-moderation/{id}/file/        байти файла (і закритого теж)
    POST /api/photo-moderation/{id}/decide/      {decision: approve|reject, reason, verdict}

Хто: staff або користувач із правом core.moderate_photos (сторож фото, який
ходить із сервісним ключем `Authorization: Service <ключ>`). Решті 403.
Логіка рішень у core/photo_moderation.py.
"""

import json

from django.http import FileResponse, Http404
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework_simplejwt.authentication import JWTAuthentication

from .auth_service import ServiceTokenAuthentication
from .models import BorschPhoto, ServiceToken
from .pagination import CustomPageNumberPagination
from .photo_moderation import CONTENT_TYPES, PhotoNotPending, decide as apply_decision, file_path

VERDICT_MAX_CHARS = 20000

_datetime = serializers.DateTimeField()


def _dt(value):
    return _datetime.to_representation(value) if value else None


class CanModeratePhotos(permissions.BasePermission):
    message = 'Перевіряти фото може лише модератор.'

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user and user.is_authenticated and user.is_active
            and (user.is_staff or user.has_perm('core.moderate_photos'))
        )


class DecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=['approve', 'reject'])
    reason = serializers.CharField(required=False, allow_blank=True, max_length=2000, default='')
    verdict = serializers.JSONField(required=False, allow_null=True, default=None)

    def validate_verdict(self, value):
        if value is not None and len(json.dumps(value, ensure_ascii=False)) > VERDICT_MAX_CHARS:
            raise serializers.ValidationError(f'Висновок завеликий: до {VERDICT_MAX_CHARS} символів JSON.')
        return value


def photo_item(photo):
    borsch = photo.borsch
    return {
        'id': str(photo.id),
        'created_at': _dt(photo.created_at),
        'kind': photo.kind,
        'status': photo.status,
        'borsch': {
            'id': str(borsch.id),
            'name': borsch.name,
            'place_name': borsch.place.name,
            'place_city': borsch.place.city,
        },
    }


def decision_payload(photo):
    return {
        'id': str(photo.id),
        'status': photo.status,
        'photo_url': photo.photo_url or None,
        'decided_by': photo.decided_by,
        'decided_at': _dt(photo.decided_at),
        'reason': photo.reason,
    }


class PhotoModerationViewSet(viewsets.GenericViewSet):
    """Див. docstring модуля."""

    # Сервісний ключ діє лише тут: злитий ключ нічого, крім перевірки фото, не дає.
    authentication_classes = [JWTAuthentication, ServiceTokenAuthentication]
    permission_classes = [CanModeratePhotos]
    pagination_class = CustomPageNumberPagination
    queryset = BorschPhoto.objects.select_related('borsch', 'borsch__place')

    def list(self, request):
        wanted = request.query_params.get('status', BorschPhoto.STATUS_PENDING)
        allowed = {choice for choice, _ in BorschPhoto.STATUS_CHOICES}
        if wanted not in allowed:
            return Response(
                {'status': [f'Один із: {", ".join(sorted(allowed))}.']},
                status=status.HTTP_400_BAD_REQUEST,
            )
        queryset = self.get_queryset().filter(status=wanted).order_by('created_at', 'id')
        page = self.paginate_queryset(queryset)
        return self.get_paginated_response([photo_item(photo) for photo in page])

    @action(detail=True, methods=['get'], url_path='file')
    def file(self, request, pk=None):
        photo = self.get_object()
        path = file_path(photo)
        if not path.exists():
            raise Http404('Файл фото не знайдено.')
        response = FileResponse(open(path, 'rb'), content_type=CONTENT_TYPES.get(photo.kind, 'application/octet-stream'))
        response['Content-Disposition'] = f'inline; filename="{photo.file_name}"'
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        return response

    @action(detail=True, methods=['post'], url_path='decide')
    def decide(self, request, pk=None):
        photo = self.get_object()
        serializer = DecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        decided_by = 'ai' if isinstance(request.auth, ServiceToken) else f'staff:{request.user.username}'
        try:
            photo = apply_decision(
                photo.pk, data['decision'], decided_by,
                reason=data.get('reason', ''), verdict=data.get('verdict'),
            )
        except PhotoNotPending as problem:
            return Response(
                {'error': str(problem), 'code': 'not_pending'}, status=status.HTTP_409_CONFLICT,
            )
        return Response(decision_payload(photo))
