"""
API «Столу» (етап 2 концепту «Оцінка Борщу 2.0», 14.11.2026).

    GET  /api/tables/                     мої столи (ведучий), з акаунтом
    POST /api/tables/                     створити стіл, з акаунтом
    GET  /api/tables/{code}/              стіл за кодом, публічно
    POST /api/tables/{code}/reviews/      оцінити борщ за столом (акаунт або гість з ім'ям)
    POST /api/tables/{code}/close/        закрити стіл, лише ведучий або staff
    POST /api/tables/{code}/claim/        гість увійшов: забрати свої гостьові оцінки на акаунт
    GET  /api/tables/{code}/results/      підсумок: ведучий будь-коли, решта після закриття

Хто що бачить:
- Стіл наосліп, поки відкритий: гості бачать борщі лише під номерами 1, 2, 3,
  без id, назв і фото. Ведучий бачить усе (він ставить миски на стіл і має
  знати, яка де). Після закриття назви бачать усі.
- Хто саме оцінив (імена) бачить лише ведучий; решта бачить лише кількість.
- Чи входить оцінка в публічний рейтинг борщу: core.ratings.public_reviews_q.

Помилки, специфічні для столу, мають вигляд {"error": "...", "code": "..."},
помилки валідації полів як усюди в DRF: {"поле": ["..."]}.
"""

import statistics
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Count
from django.utils import timezone
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from . import tables as table_rules
from .facts import write_facts
from .models import Borsch, Review, Table, TableBorsch
from .scheme3 import V3_FIELDS
from .tips import convert_tips_if_rated
from .pagination import CustomPageNumberPagination
from .ratings import recalculate_borsch_ratings
from .serializers_tables import (
    CRITERIA,
    SCORE_FIELDS,
    TableBorschCardSerializer,
    TableCreateSerializer,
    TableReviewInputSerializer,
    TableReviewOutSerializer,
)
from .tables import (
    claimed_key,
    GUEST_TOKEN_HEADER,
    clean_guest_name,
    display_name,
    guest_key,
    is_valid_guest_token,
    new_guest_token,
    normalize_code,
    share_url,
)
from .throttles import (
    TableAnonRateThrottle,
    TableCreateThrottle,
    TableGuestJoinIPThrottle,
    TableReviewActorThrottle,
    TableReviewIPThrottle,
    TableClaimThrottle,
)

_datetime = serializers.DateTimeField()

SCHEME_FIELDS = ('scheme',) + V3_FIELDS


def _dt(value):
    return _datetime.to_representation(value) if value else None


def _error(message, code, http_status):
    return Response({'error': message, 'code': code}, status=http_status)


class Viewer:
    """Хто дивиться на стіл: ведучий, staff, людина з акаунтом чи гість з токеном."""

    def __init__(self, request, table):
        user = request.user if request.user and request.user.is_authenticated else None
        self.user = user
        self.is_staff = bool(user and user.is_staff)
        self.is_host = bool(user and table.host_id == user.pk)
        self.guest_token = None
        if user is None:
            token = request.headers.get(GUEST_TOKEN_HEADER)
            if not token and request.method == 'POST' and isinstance(request.data, dict):
                token = request.data.get('guest_token')
            if is_valid_guest_token(token):
                self.guest_token = token

    @property
    def can_see_everything(self):
        return self.is_host or self.is_staff

    def own_reviews(self, reviews):
        if self.user is not None:
            return [r for r in reviews if r.user_id == self.user.pk]
        if self.guest_token:
            key = guest_key(self.guest_token)
            return [r for r in reviews if r.user_id is None and r.temp_user_id == key]
        return []


def _actor(review):
    return f'u:{review.user_id}' if review.user_id else f'g:{review.temp_user_id}'


def _rater_name(review):
    if review.user_id:
        return display_name(review.user)
    return review.guest_name or 'Гість'


def _place(place):
    return {
        'id': str(place.id),
        'name': place.name,
        'address': place.address,
        'city': place.city,
        'latitude': float(place.location_lat),
        'longitude': float(place.location_lng),
    }


def _entries(table):
    return list(
        TableBorsch.objects.filter(table=table).select_related('borsch').order_by('position')
    )


def _table_reviews(table):
    return list(
        Review.objects.filter(table=table)
        .select_related('user', 'user__profile')
        .order_by('created_at', 'id')
    )


def names_hidden(table, viewer):
    return table.blind and table.is_open and not viewer.can_see_everything


def table_detail(table, viewer, entries=None, reviews=None):
    entries = _entries(table) if entries is None else entries
    reviews = _table_reviews(table) if reviews is None else reviews
    hidden = names_hidden(table, viewer)
    positions = {entry.borsch_id: entry.position for entry in entries}

    by_borsch = {}
    for review in reviews:
        by_borsch.setdefault(review.borsch_id, []).append(review)

    borsches = []
    for entry in entries:
        rated = by_borsch.get(entry.borsch_id, [])
        item = {
            'position': entry.position,
            'borsch': None if hidden else TableBorschCardSerializer(entry.borsch).data,
            'rated_count': len(rated),
        }
        if viewer.can_see_everything:
            item['raters'] = [
                {'name': _rater_name(r), 'guest': r.user_id is None} for r in rated
            ]
        borsches.append(item)

    actors = {}
    for review in reviews:
        actors.setdefault(_actor(review), set()).add(review.borsch_id)
    all_borsches = set(positions)
    guests = {key for key in actors if key.startswith('g:')}

    me = None
    own = viewer.own_reviews(reviews)
    if viewer.user is not None or own:
        me = {
            'kind': 'user' if viewer.user is not None else 'guest',
            'name': display_name(viewer.user) if viewer.user is not None else own[0].guest_name,
            'rated_positions': sorted(positions[r.borsch_id] for r in own if r.borsch_id in positions),
            'reviews': TableReviewOutSerializer(own, many=True, context={'positions': positions}).data,
        }

    return {
        'code': table.code,
        'share_url': share_url(table.code),
        'title': table.title,
        'status': table.status,
        'blind': table.blind,
        'names_hidden': hidden,
        'is_host': viewer.is_host,
        'host_name': display_name(table.host) if table.host_id else None,
        'created_at': _dt(table.created_at),
        'closed_at': _dt(table.closed_at),
        'place': _place(table.place),
        'borsches': borsches,
        'progress': {
            'raters_total': len(actors),
            'raters_complete': sum(1 for seen in actors.values() if all_borsches and all_borsches <= seen),
            'guests_total': len(guests),
            'guest_limit': table_rules.GUEST_LIMIT,
        },
        'me': me,
    }


def _mean(values):
    """Середнє по тих, хто відповів (з «Оцінювання 3.0» критерій може бути null)."""
    values = [v for v in values if v is not None]
    if not values:
        return None
    total = sum(values, Decimal('0'))
    return float((total / Decimal(len(values))).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP))


def _most_divisive(reviews):
    """
    Критерій з найбільшим стандартним відхиленням (від 2 відповідей, і не 0).
    Рахується по тих, хто цей критерій заповнив: пропущений складник схеми 3
    (null) не стає нулем і не розкидає оцінки штучно.
    """
    best = None
    for field in CRITERIA:
        values = [float(getattr(r, field)) for r in reviews if getattr(r, field) is not None]
        if len(values) < 2:
            continue
        spread = statistics.pstdev(values)
        if spread > 0 and (best is None or spread > best[1]):
            best = (field, spread)
    if best is None:
        return None
    return {'criterion': best[0], 'stddev': round(best[1], 2)}


def table_results(table, viewer):
    entries = _entries(table)
    reviews = _table_reviews(table)
    hidden = names_hidden(table, viewer)
    by_borsch = {}
    for review in reviews:
        by_borsch.setdefault(review.borsch_id, []).append(review)

    items = []
    table_divisive = None
    for entry in entries:
        rated = by_borsch.get(entry.borsch_id, [])
        divisive = _most_divisive(rated)
        if divisive and (table_divisive is None or divisive['stddev'] > table_divisive['stddev']):
            table_divisive = {'position': entry.position, **divisive}
        items.append({
            'position': entry.position,
            'borsch': None if hidden else TableBorschCardSerializer(entry.borsch).data,
            'rater_count': len(rated),
            'averages': {
                field: _mean([getattr(r, field) for r in rated])
                for field in SCORE_FIELDS
            },
            'most_divisive': divisive,
        })

    return {
        'code': table.code,
        'title': table.title,
        'status': table.status,
        'blind': table.blind,
        'names_hidden': hidden,
        'closed_at': _dt(table.closed_at),
        'place': _place(table.place),
        'raters_total': len({_actor(r) for r in reviews}),
        'overall_average': _mean([r.overall_rating for r in reviews]) if reviews else None,
        'borsches': items,
        'most_divisive': table_divisive,
    }


def refresh_table_borsches(table):
    """
    Перерахувати рейтинг кожного борщу, що має оцінку за цим столом.
    Сигнал Table.post_save робить те саме; тут для того ж, для чого
    ReviewViewSet._recalculate_borsch_ratings (див. core/ratings.py).
    """
    ids = set(Review.objects.filter(table=table).values_list('borsch_id', flat=True))
    for borsch in Borsch.objects.filter(pk__in=ids):
        recalculate_borsch_ratings(borsch)


class TableViewSet(viewsets.GenericViewSet):
    """«Стіл»: див. docstring модуля."""

    queryset = Table.objects.select_related('place', 'host', 'host__profile')
    lookup_field = 'code'
    lookup_value_regex = '[^/.]+'
    pagination_class = CustomPageNumberPagination
    # Замість глобального 'anon' свій загальний ліміт гостей (core/throttles.py).
    throttle_classes = [TableAnonRateThrottle, UserRateThrottle]

    def get_serializer_class(self):
        """
        Лише для HTML-сторінок DRF (browsable API) і OPTIONS: відповіді тут
        збираються вручну, а вхід кожна дія перевіряє своїм серіалізатором.
        Без цього /api/tables/ у браузері падав з AssertionError (16.11.2026).
        """
        return TableReviewInputSerializer if self.action == 'reviews' else TableCreateSerializer

    def get_permissions(self):
        if self.action in ('list', 'create', 'close', 'claim'):
            return [permissions.IsAuthenticated()]
        return [permissions.AllowAny()]

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.action == 'create':
            throttles.append(TableCreateThrottle())
        elif self.action == 'reviews':
            throttles.extend([TableReviewIPThrottle(), TableReviewActorThrottle()])
        elif self.action == 'claim':
            throttles.append(TableClaimThrottle())
        return throttles

    def get_object(self):
        code = normalize_code(self.kwargs.get(self.lookup_field))
        table = self.get_queryset().filter(code=code).first() if code else None
        if table is None:
            raise NotFound('Стіл з таким кодом не знайдено.')
        return table

    # --- мої столи ------------------------------------------------------------

    def list(self, request):
        queryset = (
            self.get_queryset()
            .filter(host=request.user)
            .annotate(
                borsch_count=Count('entries', distinct=True),
                review_count=Count('reviews', distinct=True),
            )
            # Meta.ordering не діє на запити з GROUP BY (annotate), тож явно.
            .order_by('-created_at', 'id')
        )
        page = self.paginate_queryset(queryset)
        data = [
            {
                'code': table.code,
                'share_url': share_url(table.code),
                'title': table.title,
                'status': table.status,
                'blind': table.blind,
                'created_at': _dt(table.created_at),
                'closed_at': _dt(table.closed_at),
                'place': _place(table.place),
                'borsch_count': table.borsch_count,
                'review_count': table.review_count,
            }
            for table in page
        ]
        return self.get_paginated_response(data)

    # --- створити -------------------------------------------------------------

    def create(self, request):
        serializer = TableCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        place = data['place']

        with transaction.atomic():
            borsches = []
            for item, borsch in data['resolved']:
                if borsch is None:
                    # Новий борщ: невідомі ціна чи грамовка лишаються 0,
                    # як у решті каталогу; дату ставить Borsch.save().
                    borsch = Borsch.objects.create(
                        place=place,
                        name=item['name'],
                        type_meat=item.get('type_meat', 'other'),
                        price_uah=item.get('price_uah') or 0,
                        weight_grams=item.get('weight_grams') or 0,
                        photo_urls=[],
                        created_by=request.user,
                    )
                else:
                    changed = write_facts(
                        borsch,
                        price=item.get('price_uah'),
                        weight=item.get('weight_grams'),
                    )
                    if changed:
                        borsch.save(update_fields=changed + ['updated_at'])
                borsches.append(borsch)

            table = Table.objects.create(
                host=request.user,
                place=place,
                blind=data['blind'],
                title=data['title'],
            )
            TableBorsch.objects.bulk_create([
                TableBorsch(table=table, borsch=borsch, position=index)
                for index, borsch in enumerate(borsches, start=1)
            ])

        table = self.get_queryset().get(pk=table.pk)
        return Response(
            table_detail(table, Viewer(request, table)),
            status=status.HTTP_201_CREATED,
        )

    # --- переглянути ----------------------------------------------------------

    def retrieve(self, request, code=None):
        table = self.get_object()
        return Response(table_detail(table, Viewer(request, table)))

    # --- оцінити --------------------------------------------------------------

    @action(detail=True, methods=['post'], url_path='reviews')
    def reviews(self, request, code=None):
        table = self.get_object()
        serializer = TableReviewInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = request.user if request.user.is_authenticated else None

        token = None
        if user is None:
            raw = request.headers.get(GUEST_TOKEN_HEADER) or data.get('guest_token') or ''
            if raw and not is_valid_guest_token(raw):
                return _error(
                    'Токен гостя пошкоджений. Надішліть оцінку без нього, щоб отримати новий.',
                    'bad_guest_token', status.HTTP_400_BAD_REQUEST,
                )
            token = raw or None

        with transaction.atomic():
            # Блокуємо стіл: закриття і нові гості не проскочать між перевіркою і записом.
            table = Table.objects.select_for_update().get(pk=table.pk)
            if not table.is_open:
                return _error(
                    'Стіл уже закрито, оцінки більше не приймаються.',
                    'table_closed', status.HTTP_409_CONFLICT,
                )
            entry = (
                TableBorsch.objects.select_related('borsch')
                .filter(table=table, position=data['position'])
                .first()
            )
            if entry is None:
                return _error(
                    f"На цьому столі нема борщу №{data['position']}.",
                    'unknown_position', status.HTTP_400_BAD_REQUEST,
                )

            name = None
            if user is not None:
                lookup = {'user': user}
                key = ''
            else:
                key = guest_key(token) if token else None
                previous = list(
                    Review.objects.filter(table=table, user__isnull=True, temp_user_id=key)
                    .order_by('created_at')
                    .values_list('guest_name', flat=True)[:1]
                ) if key else []
                known = bool(previous)
                if known:
                    name = previous[0]
                    if data.get('guest_name'):
                        name, problem = clean_guest_name(data['guest_name'])
                        if problem:
                            return _error(problem, 'guest_name', status.HTTP_400_BAD_REQUEST)
                        Review.objects.filter(
                            table=table, user__isnull=True, temp_user_id=key
                        ).update(guest_name=name)
                else:
                    name, problem = clean_guest_name(data.get('guest_name'))
                    if problem:
                        return _error(problem, 'guest_name', status.HTTP_400_BAD_REQUEST)
                    guests = (
                        Review.objects.filter(table=table, user__isnull=True)
                        .order_by()
                        .values('temp_user_id')
                        .distinct()
                        .count()
                    )
                    if guests >= table_rules.GUEST_LIMIT:
                        return _error(
                            f'За цим столом уже {table_rules.GUEST_LIMIT} гостей без акаунта. '
                            'Увійдіть через Google, щоб оцінити.',
                            'guest_limit', status.HTTP_403_FORBIDDEN,
                        )
                    join = TableGuestJoinIPThrottle()
                    if not join.allow_request(request, self):
                        self.throttled(request, join.wait())
                    token = token or new_guest_token()
                    key = guest_key(token)
                lookup = {'user': None, 'temp_user_id': key}

            # Повна заміна оцінки: обидві схеми (rating_*, scheme і поля
            # схеми 3) уже зведені в TableReviewInputSerializer.apply_scheme.
            scores = {field: data.get(field) for field in SCORE_FIELDS + SCHEME_FIELDS}
            review = Review.objects.filter(table=table, borsch=entry.borsch, **lookup).first()
            created = review is None
            if created:
                review = Review(
                    table=table,
                    borsch=entry.borsch,
                    user=user,
                    temp_user_id=key,
                    guest_name=name or None,
                )
            for field, value in scores.items():
                setattr(review, field, value)
            review.message = data.get('message', '')
            if user is None:
                review.guest_name = name or review.guest_name
            review.save()

        recalculate_borsch_ratings(entry.borsch)

        positions = {
            e.borsch_id: e.position
            for e in TableBorsch.objects.filter(table=table)
        }
        own = Review.objects.filter(table=table, **lookup)
        review.table = table
        body = {
            'created': created,
            'review': TableReviewOutSerializer(review, context={'positions': positions}).data,
            'rated_positions': sorted(positions[r.borsch_id] for r in own if r.borsch_id in positions),
            'guest_token': token if user is None else None,
        }
        return Response(body, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)

    # --- забрати гостьові оцінки -----------------------------------------------

    @action(detail=True, methods=['post'], url_path='claim')
    def claim(self, request, code=None):
        """
        Гість оцінив за столом, потім увійшов: його оцінки за ЦИМ столом
        переходять на акаунт. Токен гостя в заголовку X-Table-Guest-Token
        (або в полі guest_token).

        - Переноситься лише те, що цей токен оцінив за цим столом: user стає
          акаунтом, guest_name прибирається (тепер це звичайна оцінка
          людини, з її іменем з профілю), temp_user_id стає claimed_key.
        - Якщо акаунт уже має свою оцінку того самого борщу за цим столом,
          лишається його власна, а гостьова видаляється (dropped): за
          столом одна людина оцінює борщ один раз.
        - Відкритий і закритий стіл однаково.
        - Повторний виклик тим самим акаунтом нічого не переносить: 200.
        - Невідомий за цим столом токен, або вже забраний іншим акаунтом:
          404, однаково, тож відповідь не каже, чи є токен деінде.
        - Рейтинг зачеплених борщів і підказки «тут є Борщ» перераховуються:
          за відкритим столом не наосліп оцінка з акаунтом публічна одразу.
        """
        table = self.get_object()
        user = request.user
        token = request.headers.get(GUEST_TOKEN_HEADER)
        if not token and isinstance(request.data, dict):
            token = request.data.get('guest_token')
        if not is_valid_guest_token(token):
            return _error(
                'Потрібен токен гостя: заголовок X-Table-Guest-Token.',
                'bad_guest_token', status.HTTP_400_BAD_REQUEST,
            )
        key, claimed = guest_key(token), claimed_key(token)

        moved = dropped = 0
        touched = set()
        with transaction.atomic():
            # Той самий замок, що й в оцінках і закритті: нічого не проскочить між ними.
            table = Table.objects.select_for_update().get(pk=table.pk)
            guest_reviews = list(
                Review.objects.filter(table=table, user__isnull=True, temp_user_id=key)
            )
            if not guest_reviews:
                already = Review.objects.filter(
                    table=table, user=user, temp_user_id=claimed
                ).exists()
                if already:
                    return Response({'moved': 0, 'dropped': 0, 'table': table.code})
                return _error(
                    'За цим столом нема гостьових оцінок з таким токеном.',
                    'guest_not_found', status.HTTP_404_NOT_FOUND,
                )

            own = {
                review.borsch_id: review
                for review in Review.objects.filter(table=table, user=user)
            }
            for review in guest_reviews:
                touched.add(review.borsch_id)
                kept = own.get(review.borsch_id)
                if kept is not None:
                    review.delete()
                    dropped += 1
                    # Позначка на власній оцінці, щоб повторний claim теж упізнався.
                    if not kept.temp_user_id:
                        kept.temp_user_id = claimed
                        kept.save(update_fields=['temp_user_id'])
                    continue
                review.user = user
                review.temp_user_id = claimed
                review.guest_name = None
                review.save(update_fields=['user', 'temp_user_id', 'guest_name', 'updated_at'])
                moved += 1

        for borsch in Borsch.objects.filter(pk__in=touched):
            recalculate_borsch_ratings(borsch)
        convert_tips_if_rated(table.place_id)
        return Response({'moved': moved, 'dropped': dropped, 'table': table.code})

    # --- закрити --------------------------------------------------------------

    @action(detail=True, methods=['post'], url_path='close')
    def close(self, request, code=None):
        table = self.get_object()
        viewer = Viewer(request, table)
        if not viewer.can_see_everything:
            return _error('Закрити стіл може лише ведучий.', 'not_host', status.HTTP_403_FORBIDDEN)

        with transaction.atomic():
            locked = Table.objects.select_for_update().get(pk=table.pk)
            if locked.is_open:
                locked.status = Table.STATUS_CLOSED
                locked.closed_at = timezone.now()
                locked.save(update_fields=['status', 'closed_at'])
        refresh_table_borsches(locked)

        table = self.get_queryset().get(pk=table.pk)
        return Response(table_detail(table, Viewer(request, table)))

    # --- підсумок -------------------------------------------------------------

    @action(detail=True, methods=['get'], url_path='results')
    def results(self, request, code=None):
        table = self.get_object()
        viewer = Viewer(request, table)
        if table.is_open and not viewer.can_see_everything:
            return _error(
                'Підсумок з\'явиться, коли ведучий закриє стіл.',
                'table_open', status.HTTP_403_FORBIDDEN,
            )
        return Response(table_results(table, viewer))
