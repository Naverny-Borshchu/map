"""
API «Я знаю, тут є Борщ» (етап 3 концепту «Оцінка Борщу 2.0»).

    GET    /api/tips/                  публічно: чинні підказки (open, confirmed) з координатами
    GET    /api/tips/{id}/             публічно: одна підказка в будь-якому стані
    POST   /api/tips/                  з акаунтом: «Тут є Борщ» (наявний заклад або новий)
    POST   /api/tips/{id}/confirm/     з акаунтом: «так, є» (не автор)
    POST   /api/tips/{id}/gone/        з акаунтом: «вже нема»
    DELETE /api/tips/{id}/             лише staff

Правила стану: core/tips.py. Помилки, специфічні для підказок, мають вигляд
{"error": "...", "code": "..."}, помилки валідації полів як усюди в DRF.
"""

from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery
from rest_framework import mixins, permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .models import Place, Tip, TipVote
from .pagination import CustomPageNumberPagination
from .geo import normalize_city
from .places import get_or_create_place
from .serializers import PlaceCreateSerializer
from .tables import display_name
from .throttles import TipCreateThrottle, TipVoteThrottle
from .tips import (
    active_tip_at,
    clean_note,
    place_has_public_rating,
    record_vote,
)

_datetime = serializers.DateTimeField()


def _dt(value):
    return _datetime.to_representation(value) if value else None


def _error(message, code, http_status, **extra):
    return Response({'error': message, 'code': code, **extra}, status=http_status)


def _annotated(queryset, user):
    queryset = queryset.select_related('place', 'author', 'author__profile').annotate(
        # Автор свою підказку не підтверджує (core/tips.py), тож це всі «так, є».
        confirmations=Count('votes', filter=Q(votes__kind=TipVote.KIND_CONFIRM)),
        gone_votes=Count('votes', filter=Q(votes__kind=TipVote.KIND_GONE)),
    )
    if user is not None and user.is_authenticated:
        queryset = queryset.annotate(
            my_vote=Subquery(
                TipVote.objects.filter(tip=OuterRef('pk'), user=user).values('kind')[:1]
            )
        )
    return queryset


def tip_payload(tip, user=None):
    place = tip.place
    signed_in = user is not None and user.is_authenticated
    return {
        'id': str(tip.id),
        'status': tip.status,
        'note': tip.note,
        'author_name': display_name(tip.author) if tip.author_id else None,
        'is_author': bool(signed_in and tip.author_id == user.pk),
        'confirmations': getattr(tip, 'confirmations', 0),
        'gone_votes': getattr(tip, 'gone_votes', 0),
        'my_vote': getattr(tip, 'my_vote', None) if signed_in else None,
        'created_at': _dt(tip.created_at),
        'status_changed_at': _dt(tip.status_changed_at),
        'place': {
            'id': str(place.id),
            'name': place.name,
            'address': place.address,
            'city': place.city,
            'latitude': float(place.location_lat),
            'longitude': float(place.location_lng),
            'google_place_id': place.google_place_id,
        },
    }


def _parse_bbox(raw):
    """
    bbox=<південь>,<захід>,<північ>,<схід> (широта, довгота, широта, довгота),
    тобто рівно LatLngBounds.toUrlValue() з Google Maps.
    """
    try:
        south, west, north, east = (Decimal(part.strip()) for part in raw.split(','))
    except (ValueError, InvalidOperation):
        raise ValidationError({'bbox': ['Формат: південь,захід,північ,схід (числа через кому).']})
    if not (-90 <= south <= north <= 90) or not (-180 <= west <= east <= 180):
        raise ValidationError({'bbox': ['Межі не в тому порядку чи поза діапазоном.']})
    return south, west, north, east


class TipCreateSerializer(serializers.Serializer):
    place = serializers.PrimaryKeyRelatedField(queryset=Place.objects.all(), required=False)
    new_place = PlaceCreateSerializer(required=False)
    note = serializers.CharField(required=False, allow_blank=True, max_length=400, default='')

    def validate_note(self, value):
        note, problem = clean_note(value)
        if problem:
            raise serializers.ValidationError(problem)
        return note

    def validate(self, attrs):
        if bool(attrs.get('place')) == bool(attrs.get('new_place')):
            raise serializers.ValidationError(
                'Вкажіть або place (id наявного закладу), або new_place (новий заклад).'
            )
        return attrs


class TipViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """«Я знаю, тут є Борщ»: див. docstring модуля."""

    queryset = Tip.objects.all()
    pagination_class = CustomPageNumberPagination
    # Лише для HTML-сторінок DRF (browsable API) і OPTIONS: відповіді тут
    # збираються вручну (tip_payload), вхід create перевіряє цей самий
    # серіалізатор. Без нього /api/tips/ у браузері падав з AssertionError.
    serializer_class = TipCreateSerializer

    def get_permissions(self):
        if self.action == 'destroy':
            return [permissions.IsAdminUser()]
        if self.action in ('create', 'confirm', 'gone'):
            return [permissions.IsAuthenticated()]
        return [permissions.AllowAny()]

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.action == 'create':
            throttles.append(TipCreateThrottle())
        elif self.action in ('confirm', 'gone'):
            throttles.append(TipVoteThrottle())
        return throttles

    def get_queryset(self):
        queryset = _annotated(Tip.objects.all(), self.request.user)
        if self.action != 'list':
            return queryset.order_by('-created_at', 'id')

        params = self.request.query_params
        if params.get('mine', '').lower() == 'true':
            if not self.request.user.is_authenticated:
                return queryset.none()
            queryset = queryset.filter(author=self.request.user)
        else:
            queryset = queryset.filter(status__in=Tip.ACTIVE_STATUSES)

        city = params.get('city')
        if city:
            queryset = queryset.filter(place__city__iexact=normalize_city(city))
        bbox = params.get('bbox')
        if bbox:
            south, west, north, east = _parse_bbox(bbox)
            queryset = queryset.filter(
                place__location_lat__gte=south, place__location_lat__lte=north,
                place__location_lng__gte=west, place__location_lng__lte=east,
            )
        # Meta.ordering не діє на запити з GROUP BY (annotate), тож явно і з хвостом id.
        return queryset.order_by('-created_at', 'id')

    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response([tip_payload(tip, request.user) for tip in page])

    def retrieve(self, request, *args, **kwargs):
        return Response(tip_payload(self.get_object(), request.user))

    def _fresh(self, tip_id):
        return _annotated(Tip.objects.filter(pk=tip_id), self.request.user).get()

    # --- додати ---------------------------------------------------------------

    def create(self, request, *args, **kwargs):
        serializer = TipCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = request.user

        place_reused = None
        with transaction.atomic():
            if data.get('place'):
                place = data['place']
            else:
                place, place_reused = get_or_create_place(data['new_place'])
            # Блокуємо заклад: два одночасні «Тут є Борщ» не створять дві підказки.
            place = Place.objects.select_for_update().get(pk=place.pk)

            if place_has_public_rating(place.pk):
                return _error(
                    'Тут уже є оцінений борщ: він на мапі звичайною міткою.',
                    'already_rated', status.HTTP_409_CONFLICT, place=str(place.pk),
                )

            tip = active_tip_at(place.pk)
            reused = tip is not None
            if reused:
                # Ще одна людина каже «тут є Борщ»: це підтвердження наявної підказки.
                tip = Tip.objects.select_for_update().get(pk=tip.pk)
                if tip.author_id != user.pk:
                    record_vote(tip, user, TipVote.KIND_CONFIRM)
            else:
                tip = Tip.objects.create(place=place, author=user, note=data.get('note', ''))

        body = tip_payload(self._fresh(tip.pk), user)
        body['reused'] = reused
        if place_reused is not None:
            body['place_reused'] = place_reused
        return Response(body, status=status.HTTP_200_OK if reused else status.HTTP_201_CREATED)

    # --- голоси ---------------------------------------------------------------

    def _vote(self, request, kind):
        tip = self.get_object()
        user = request.user
        with transaction.atomic():
            tip = Tip.objects.select_for_update().get(pk=tip.pk)
            if not tip.is_active:
                return _error(
                    'За цю підказку вже не голосують: її оцінили або борщу тут вже нема.',
                    'tip_closed', status.HTTP_409_CONFLICT,
                )
            if kind == TipVote.KIND_CONFIRM and tip.author_id == user.pk:
                return _error(
                    'Свою підказку підтверджує хтось інший.',
                    'own_tip', status.HTTP_403_FORBIDDEN,
                )
            record_vote(tip, user, kind)
        return Response(tip_payload(self._fresh(tip.pk), user))

    @action(detail=True, methods=['post'], url_path='confirm')
    def confirm(self, request, pk=None):
        return self._vote(request, TipVote.KIND_CONFIRM)

    @action(detail=True, methods=['post'], url_path='gone')
    def gone(self, request, pk=None):
        return self._vote(request, TipVote.KIND_GONE)
