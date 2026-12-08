"""
ViewSets Django REST Framework для моделей додатку Core.

Цей файл містить ViewSets для обробки HTTP-запитів:
- list: отримати список об'єктів
- retrieve: отримати один об'єкт по ID
- create: створити новий об'єкт
- update: оновити об'єкт
- destroy: видалити об'єкт

Для борщів додано extra action для завантаження фото.
"""

import os
import uuid
from django.conf import settings
from django.http import Http404
from rest_framework import viewsets, mixins, status, decorators, parsers, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from django.db import models, transaction
from django.utils import timezone
from django.db.models import Avg, Count

from . import photo_moderation
from . import review_rules
from .borsch_checks import RENAME_PENDING_MESSAGE, RenameRejected, request_rename
from .borsch_merge import merged_target_id
from .facts import write_facts
from .geo import normalize_city
from .places import get_or_create_place
from .ratings import public_reviews_q, table_visibility_q
from .models import PlaceType, Place, Borsch, UserProfile, Review, FavoriteBorsch
from .ratings import recalculate_borsch_ratings
from .photo_upload import PhotoRejected, detect_photo_kind
from .serializers import (
    PlaceTypeSerializer,
    PlaceSerializer, PlaceCreateSerializer, PlaceUpdateSerializer,
    BorschSerializer, BorschCreateSerializer, BorschUpdateSerializer,
    BorschConfirmFactsSerializer,
    UserProfileSerializer, UserProfileUpdateSerializer,
    ReviewSerializer, ReviewCreateSerializer, ReviewUpdateSerializer,
    FavoriteBorschSerializer,
    UserSerializer
)
from .permissions import (
    CanEditButOnlyStaffDeletes,
    IsAuthenticatedOrReadOnlyUA,
    IsOwnerOrReadOnly,
)
from .pagination import CustomPageNumberPagination
from .throttles import ReviewCreateIPThrottle, ReviewCreateDeviceThrottle
from django.contrib.auth.models import User


# =============================================================================
# PlaceType ViewSet
# =============================================================================

class PlaceTypeViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet для типів закладів.
    
    Тільки читання (список та детальна інформація).
    Створення/оновлення типів відбувається через адмін-панель.
    """
    queryset = PlaceType.objects.all()
    serializer_class = PlaceTypeSerializer
    permission_classes = [IsAuthenticatedOrReadOnlyUA]
    pagination_class = CustomPageNumberPagination
    
    def get_queryset(self):
        """Отримати список типів, відсортований за назвою."""
        return PlaceType.objects.all().order_by('label', 'code')


# =============================================================================
# Place ViewSet
# =============================================================================

class PlaceViewSet(viewsets.ModelViewSet):
    """
    ViewSet для закладів.
    
    Підтримує CRUD операції:
    - GET /api/places/ - список всіх закладів
    - GET /api/places/{id}/ - детальна інформація
    - POST /api/places/ - створити заклад (потрібна авторизація)
    - PATCH /api/places/{id}/ - оновити заклад (лише модератор, staff)
    - PUT, DELETE /api/places/{id}/ - лише модератор (staff)
    
    Фільтри:
    - search - пошук по назві та адресі
    - city - фільтр по місту
    - type - фільтр по типу закладу
    """
    queryset = Place.objects.all()
    permission_classes = [CanEditButOnlyStaffDeletes]
    # PATCH цих полів лише staff (див. CanEditButOnlyStaffDeletes): у закладу
    # фактів, які доповнює будь-хто, нема, тож це всі поля PlaceUpdateSerializer.
    identity_fields = (
        'name', 'address', 'location_lat', 'location_lng', 'country', 'city', 'type',
        'google_place_id',
    )
    identity_message = 'Змінити назву, адресу, координати чи тип закладу може лише модератор.'
    pagination_class = CustomPageNumberPagination
    
    def get_serializer_class(self):
        """Вибір серіалізатора залежно від дії."""
        if self.action == 'create':
            return PlaceCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return PlaceUpdateSerializer
        return PlaceSerializer
    
    def get_queryset(self):
        """
        Отримати список закладів з фільтрацією.
        
        Параметри запиту:
        - search: пошук по назві або адресі
        - city: фільтр по місту
        - type: фільтр по типу закладу (код або назва типу)
        """
        queryset = Place.objects.all().order_by('name', 'id')
        
        # Пошук по назві та адресі
        search = self.request.query_params.get('search', None)
        if search:
            queryset = queryset.filter(
                models.Q(name__icontains=search) |
                models.Q(address__icontains=search)
            )
        
        # Заклад за Google Place ID: «цей заклад з Google у нас уже є?»
        google_place_id = self.request.query_params.get('google_place_id', None)
        if google_place_id:
            queryset = queryset.filter(google_place_id=google_place_id.strip())

        # Фільтр по місту
        city = self.request.query_params.get('city', None)
        if city:
            # A selected city is an exact facet, not a text search. Using
            # ``icontains`` made ``city=Київ`` include ``Київська обл.``.
            # Same spelling as stored (core/geo.py): ?city=Kyiv finds «Київ».
            queryset = queryset.filter(city__iexact=normalize_city(city))
        
        # Фільтр по типу закладу (підтримка кодів, назв та масивів)
        place_type = self.request.query_params.get('type', None)
        if place_type:
            # Підтримка масивів та рядків
            if place_type.startswith('[') and place_type.endswith(']'):
                place_types = [ptype.strip().strip("'") for ptype in place_type[1:-1].split(',')]
            else:
                place_types = [ptype.strip() for ptype in place_type.split(',')]

            # Фільтрація по коду або назві типу
            queryset = queryset.filter(
                models.Q(type__code__in=place_types) |
                models.Q(type__label__in=place_types)
            )
        
        return queryset

    def create(self, request, *args, **kwargs):
        """
        Створити заклад або взяти наявний (core/places.py): той самий
        google_place_id, або та сама назва ближче ніж за 50 м. Новий: 201,
        наявний: 200. У відповіді reused: true / false.
        """
        serializer = PlaceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        place, reused = get_or_create_place(serializer.validated_data)
        data = dict(PlaceCreateSerializer(place).data)
        data['reused'] = reused
        return Response(
            data, status=status.HTTP_200_OK if reused else status.HTTP_201_CREATED
        )

    @action(detail=False, methods=['get'], url_path='cities')
    def cities(self, request):
        """
        Повертає список міст, в яких є хоча б один борщ,
        з координатами центру міста (середнє арифметичне lat/lng закладів).
        """
        cities_qs = (
            Place.objects.filter(borsches__isnull=False)
            .values('city')
            .annotate(
                lat=Avg('location_lat'),
                lng=Avg('location_lng'),
                borsch_count=Count('borsches', distinct=True),
            )
            .order_by('city')
        )
        data = [
            {
                'city': row['city'],
                'lat': float(row['lat']),
                'lng': float(row['lng']),
                'borsch_count': row['borsch_count'],
            }
            for row in cities_qs
            if row['city']
        ]
        return Response(data)


# =============================================================================
# Borsch ViewSet
# =============================================================================

class BorschViewSet(viewsets.ModelViewSet):
    """
    ViewSet для борщів.
    
    Підтримує CRUD операції:
    - GET /api/borsches/ - список всіх борщів
    - GET /api/borsches/{id}/ - детальна інформація
    - POST /api/borsches/ - створити борщ (потрібна авторизація)
    - PATCH /api/borsches/{id}/ - ціна й грамовка будь-хто з акаунтом, решта полів лише staff
    - PUT, DELETE /api/borsches/{id}/ - лише модератор (staff)
    
    Фільтри:
    - place_id - фільтр по закладу
    - type_meat - фільтр по типу м'яса
    - min_price, max_price - фільтр по ціні
    
    Extra actions:
    - POST /api/borsches/{id}/upload_photo/ - завантажити фото борщу
    - POST /api/borsches/{id}/confirm_facts/ - вписати чи підтвердити ціну й грамовку
    - POST /api/borsches/{id}/rename/ - нова назва (від staff одразу, інакше після AI)

    Борщ, злитий у інший (NAV-228, core/borsch_merge.py): GET його id дає 301 на
    той, у який злили; POST upload_photo / confirm_facts / rename діють на нього.
    """
    queryset = Borsch.objects.all()
    permission_classes = [CanEditButOnlyStaffDeletes]
    # PATCH цих полів лише staff (див. CanEditButOnlyStaffDeletes). Будь-хто,
    # хто увійшов, може PATCH лише факти: price_uah і weight_grams. place
    # PATCH не змінює взагалі (його нема в BorschUpdateSerializer), але від
    # звичайного акаунта це все одно 403, а не тихе ігнорування.
    identity_fields = ('name', 'type_meat', 'photo_urls', 'place')
    identity_message = (
        "Змінити назву, тип м'яса, фото чи заклад борщу може лише модератор. "
        'Ціну й грамовку можна: надішліть лише price_uah і weight_grams.'
    )
    # Виняток (core/permissions.py): автор борщу може один раз обрати тип
    # м'яса, поки він «інше» (PATCH лише з type_meat, один із чотирьох кодів).
    creator_settable_once = ('type_meat', 'other', ('no_meat', 'chicken', 'pork', 'beef'))
    # POST /api/borsches/: непорожні photo_urls від звичайного акаунта дають
    # 403 (порожній список чи відсутнє поле працюють як раніше). Фото додає
    # upload_photo, він приймає лише справжні зображення.
    staff_only_on_create = ('photo_urls',)
    create_message = (
        'Посилання на фото при створенні борщу задає лише модератор. '
        'Створіть борщ без photo_urls і додайте фото через upload_photo.'
    )
    pagination_class = CustomPageNumberPagination
    
    def perform_create(self, serializer):
        """Запам'ятати, хто додав борщ (з 14.11.2026; старі записи без автора)."""
        serializer.save(created_by=self.request.user)

    # Дії, які після злиття двійника мають спрацювати на Борщі, у який його злили:
    # сторінка в застосунку могла відкритись до злиття.
    FOLLOW_MERGED = ('upload_photo', 'confirm_facts', 'rename')

    def _merged_target(self):
        pk = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
        try:
            uuid.UUID(str(pk))
        except (TypeError, ValueError):
            return None
        return merged_target_id(pk)

    def get_object(self):
        try:
            return super().get_object()
        except Http404:
            if self.action not in self.FOLLOW_MERGED:
                raise
            target = self._merged_target()
            if target is None:
                raise
            borsch = Borsch.objects.get(pk=target)
            self.check_object_permissions(self.request, borsch)
            return borsch

    def retrieve(self, request, *args, **kwargs):
        try:
            return super().retrieve(request, *args, **kwargs)
        except Http404:
            target = self._merged_target()
            if target is None:
                raise
            # Відносне посилання: той самий хост і схема, що й у запиті
            # (map.* чи api.*), fetch іде за ним сам.
            pk = str(self.kwargs.get(self.lookup_url_kwarg or self.lookup_field))
            location = request.path.replace(pk, str(target), 1)
            response = Response(
                {'merged_into': str(target), 'detail': 'Цей Борщ злито з іншим, тим самим.'},
                status=status.HTTP_301_MOVED_PERMANENTLY,
                headers={'Location': location},
            )
            response.url = location  # як у HttpResponseRedirect: клієнти, що читають .url
            return response

    @action(detail=True, methods=['post'], url_path='rename')
    def rename(self, request, pk=None):
        """
        Нова назва Борщу (NAV-228): {"name": "..."}.

        Від staff: одразу, 200 {status: "renamed", borsch}. Від решти: у чергу AI
        (core/borsch_checks.py), 202 {status: "pending", check_id, message}; назва
        зміниться, коли AI пропустить (назва того самого Борщу, не іншої страви,
        не сміття). Порожня, задовга чи та сама назва: 400; забагато пропозицій
        у черзі: 429.
        """
        borsch = self.get_object()
        try:
            check = request_rename(borsch, request.data.get('name', ''), request.user)
        except RenameRejected as rejected:
            code = (status.HTTP_429_TOO_MANY_REQUESTS if rejected.code == 'too_many'
                    else status.HTTP_400_BAD_REQUEST)
            return Response({'error': str(rejected), 'code': rejected.code}, status=code)
        if check.status == check.STATUS_RENAMED:
            borsch.refresh_from_db()
            return Response({
                'status': 'renamed',
                'borsch': BorschSerializer(borsch, context={'request': request}).data,
            })
        return Response(
            {'status': 'pending', 'check_id': str(check.id), 'name': check.proposed_name,
             'message': RENAME_PENDING_MESSAGE},
            status=status.HTTP_202_ACCEPTED,
        )

    def get_serializer_class(self):
        """Вибір серіалізатора залежно від дії."""
        if self.action == 'create':
            return BorschCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return BorschUpdateSerializer
        return BorschSerializer
    
    def get_queryset(self):
        """
        Отримати список борщів з фільтрацією.
        
        Параметри запиту:
        - place_id: фільтр по закладу
        - type_meat: фільтр по типу м'яса
        - min_price, max_price: діапазон цін
        """
        # Хвіст 'id' обов'язковий: order_by() тут замінює Meta.ordering, і без
        # унікального поля сторінки на Postgres перекриваються (див.
        # tests/test_pagination_stability.py). Заміряно на проді 14.11.2026
        # з page_size=20: 282 рядки, лише 253 унікальні борщі.
        queryset = Borsch.objects.all().order_by('-overall_rating', 'name', 'id')
        
        # Фільтр по закладу (підтримка кількох значень через кому)
        place_id = self.request.query_params.get('place_id', None)
        if place_id:
            place_ids = [pid.strip() for pid in place_id.split(',')]
            queryset = queryset.filter(place_id__in=place_ids)
        
        # Фільтр по типу м'яса (підтримка кількох значень через кому)
        meat_type = self.request.query_params.get('type_meat', None)
        if meat_type:
            meat_types = [mt.strip() for mt in meat_type.split(',')]
            queryset = queryset.filter(type_meat__in=meat_types)
        
        # Фільтр по ціні
        min_price = self.request.query_params.get('min_price', None)
        max_price = self.request.query_params.get('max_price', None)
        if min_price:
            queryset = queryset.filter(price_uah__gte=min_price)
        if max_price:
            queryset = queryset.filter(price_uah__lte=max_price)
        
        return queryset
    
    @action(detail=True, methods=['post'], url_path='confirm_facts')
    def confirm_facts(self, request, pk=None):
        """
        Одна відповідь на «Ціна досі 185 грн?» (core/facts.py).

        Тіло: {"price_uah"?: число > 0, "weight_grams"?: ціле > 0,
        "confirm"?: true | ["price", "weight"]}. Повертає борщ цілком.
        Значення не стирає ніколи.
        """
        borsch = self.get_object()
        serializer = BorschConfirmFactsSerializer(
            data=request.data, context={'borsch': borsch, 'request': request}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        changed = write_facts(
            borsch,
            price=data.get('price_uah'),
            weight=data.get('weight_grams'),
            confirm=data['confirm'],
        )
        borsch.save(update_fields=changed + ['updated_at'])
        return Response(BorschSerializer(borsch, context={'request': request}).data)

    @decorators.action(
        detail=True,
        methods=['post'],
        parser_classes=[parsers.MultiPartParser],
        url_path='upload_photo'
    )
    def upload_photo(self, request, pk=None):
        """
        Завантажити фото для борщу.
        
        Приймає multipart/form-data з полем 'photo'.
        Зберігає файл у медіа-директорію та повертає URL.

        Лише JPEG, PNG і HEIC/HEIF, тип визначається за вмістом
        (див. core/photo_upload.py). Інше: 400, завеликий файл: 413.

        З 16.11.2026 (NAV-218) фото від звичайного акаунта спершу йде на
        перевірку: 202 {photo_id, status: "pending", message}, файл поза
        MEDIA_ROOT, photo_urls не змінюється (core/photo_moderation.py). Від
        staff, або з PHOTO_MODERATION вимкненим, як і раніше: 201 {photo_url}.
        """
        borsch = self.get_object()
        
        if 'photo' not in request.FILES:
            return Response(
                {'error': 'Файл не знайдено. Використовуйте поле "photo".'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        photo_file = request.FILES['photo']

        try:
            kind = detect_photo_kind(photo_file)
        except PhotoRejected as rejected:
            return Response(
                {'error': str(rejected)},
                status=(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE if rejected.too_large
                        else status.HTTP_400_BAD_REQUEST),
            )

        # Розширення — від справжнього типу, ніколи з імені від клієнта:
        # саме ім'я `x.html` робило з фото сторінку на нашому домені.
        if photo_moderation.needs_review(request.user):
            photo = photo_moderation.save_pending(borsch, photo_file, kind, request.user)
            return Response(
                {
                    'photo_id': str(photo.id),
                    'status': 'pending',
                    'message': photo_moderation.PENDING_MESSAGE,
                },
                status=status.HTTP_202_ACCEPTED,
            )

        photo_url, file_name = photo_moderation.save_public(borsch, photo_file, kind)
        if photo_moderation.moderation_enabled():
            # від staff: одразу схвалено, але з записом у журналі фото
            photo_moderation.record_public(
                borsch, file_name, kind, request.user, f'staff:{request.user.username}',
            )

        return Response(
            {'photo_url': photo_url, 'message': 'Фото успішно завантажено'},
            status=status.HTTP_201_CREATED
        )


# =============================================================================
# UserProfile ViewSet
# =============================================================================

class UserProfileViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """
    ViewSet для профілів користувачів.
    
    GET /api/profile/me/ - отримати профіль поточного користувача
    PATCH /api/profile/me/ - оновити профіль поточного користувача

    Профіль містить пошту й google_id, тому лише для авторизованих, і кожен
    бачить та змінює тільки свій (staff — усі). Раніше список був публічним,
    а будь-хто залогінений міг змінити чи видалити чужий профіль (NAV-168).
    Створення та видалення через API не потрібні: профіль створює вхід через
    Google або /me/.
    """
    queryset = UserProfile.objects.select_related('user')
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.request.user.is_staff:
            return queryset
        return queryset.filter(user=self.request.user)
    
    def get_serializer_class(self):
        """Вибір серіалізатора залежно від дії."""
        if self.action in ['update', 'partial_update']:
            return UserProfileUpdateSerializer
        return UserProfileSerializer
    
    @decorators.action(detail=False, methods=['get', 'patch'])
    def me(self, request):
        """
        Отримати або оновити профіль поточного користувача.
        
        Для анонімних користувачів повертає 401.
        """
        if not request.user.is_authenticated:
            return Response(
                {'error': 'Потрібна авторизація'},
                status=status.HTTP_401_UNAUTHORIZED
            )
        
        # Отримання або створення профілю
        profile, created = UserProfile.objects.get_or_create(
            user=request.user,
            defaults={
                # Не username: з Google він дорівнює початку пошти, а given_name показується публічно (NAV-217).
                'given_name': request.user.first_name or '',
                'surname': request.user.last_name,
            }
        )
        
        if request.method == 'GET':
            serializer = self.get_serializer(profile)
            return Response(serializer.data)
        
        elif request.method == 'PATCH':
            serializer = self.get_serializer(profile, data=request.data, partial=True)
            if serializer.is_valid():
                serializer.save()
                return Response(serializer.data)
            return Response(
                serializer.errors,
                status=status.HTTP_400_BAD_REQUEST
            )


# =============================================================================
# Review ViewSet
# =============================================================================

class ReviewViewSet(viewsets.ModelViewSet):
    """
    ViewSet для відгуків.
    
    Підтримує CRUD операції:
    - GET /api/borsches/{borsch_id}/reviews/ - список відгуків для борщу
    - GET /api/reviews/{id}/ - детальна інформація
    - POST /api/reviews/ - створити відгук (потрібна авторизація); повторна
      оцінка того самого Борщу оновлює наявну (200, updated: true), нових не
      більше DAILY_REVIEW_LIMIT за день (core/review_rules.py)
    - GET /api/reviews/today/?borsch=<id> - скільки ще можна сьогодні
    - PATCH /api/reviews/{id}/ - оновити відгук (потрібна авторизація)
    - DELETE /api/reviews/{id}/ - видалити відгук (потрібна авторизація)
    
    Після створення/оновлення/видалення відгуку автоматично
    перераховуються агреговані рейтинги борщу.
    """
    queryset = Review.objects.all()
    permission_classes = [IsOwnerOrReadOnly]
    pagination_class = CustomPageNumberPagination

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.action == 'create':
            throttles.extend([
                ReviewCreateIPThrottle(),
                ReviewCreateDeviceThrottle(),
            ])
        return throttles

    def get_permissions(self):
        if self.action == 'create':
            return [permissions.IsAuthenticated()]
        return super().get_permissions()
    
    def get_serializer_class(self):
        """Вибір серіалізатора залежно від дії."""
        if self.action == 'create':
            return ReviewCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return ReviewUpdateSerializer
        return ReviewSerializer
    
    def get_queryset(self):
        """
        Отримати список відгуків з фільтрацією по борщу.
        
        Параметр запиту:
        - borsch_id: фільтр по борщу (обов'язковий для list)
        """
        queryset = Review.objects.all().order_by('-created_at', 'id')
        
        # Фільтр по борщу
        borsch_id = self.request.query_params.get('borsch_id', None)
        if borsch_id:
            queryset = queryset.filter(borsch_id=borsch_id)

        # Оцінки «Столу», які ще не публічні (гості незакритого столу, будь-хто
        # за відкритим столом наосліп), не видно ні в списку, ні за id, ні
        # в ?mine=true: інакше borsch_name видав би, який борщ під яким номером.
        if self.request.query_params.get('mine', '').lower() == 'true':
            if not self.request.user.is_authenticated:
                return queryset.none()
            # Автор бачить і свою позначену модератором оцінку (NAV-217):
            # вона лише не рахується й не показується публічно.
            return queryset.filter(user=self.request.user).filter(table_visibility_q())

        return queryset.filter(public_reviews_q())
    
    def create(self, request, *args, **kwargs):
        """
        Нова оцінка (201, updated: false) або оновлення наявної оцінки цього
        Борщу від цієї людини (200, updated: true), core/review_rules.py.
        Нова понад денний ліміт: 429 code daily_limit.
        """
        serializer = self.get_serializer(data=self._follow_merged_borsch(request.data))
        serializer.is_valid(raise_exception=True)
        borsch = serializer.validated_data['borsch']
        who = review_rules.identity(request.user)

        with transaction.atomic():
            # Замок на акаунт: дві одночасні оцінки однієї людини не створять
            # ні двох оцінок того самого Борщу, ні третьої за день.
            User.objects.select_for_update().filter(pk=request.user.pk).first()
            review = review_rules.existing_review(borsch.pk, who)
            updated = review is not None
            if updated:
                review_rules.replace_payload(review, serializer.validated_data)
                review.save()
            else:
                over = review_rules.limit_reached(who, is_staff=request.user.is_staff)
                if over:
                    seconds = int((review_rules.kyiv_day()[1] - timezone.now()).total_seconds())
                    return Response(
                        over, status=status.HTTP_429_TOO_MANY_REQUESTS,
                        headers={'Retry-After': str(max(seconds, 1))},
                    )
                review = serializer.save(user=request.user, temp_user_id='')

        self._recalculate_borsch_ratings(review.borsch)
        data = dict(ReviewCreateSerializer(review, context=self.get_serializer_context()).data)
        data['updated'] = updated
        return Response(data, status=status.HTTP_200_OK if updated else status.HTTP_201_CREATED)

    @staticmethod
    def _follow_merged_borsch(data):
        """
        Оцінка Борщу, який тим часом злили з іншим (NAV-228): чернетка миски чи
        відкрита сторінка ще тримають старий id. Оцінка йде Борщу, у який злили.
        """
        borsch_id = data.get('borsch') if hasattr(data, 'get') else None
        try:
            uuid.UUID(str(borsch_id))
        except (TypeError, ValueError):
            return data
        if Borsch.objects.filter(pk=borsch_id).exists():
            return data
        target = merged_target_id(borsch_id)
        if target is None:
            return data
        data = data.copy() if hasattr(data, 'copy') else dict(data)
        data['borsch'] = str(target)
        return data

    @action(detail=False, methods=['get'], url_path='today')
    def today(self, request):
        """
        Скільки нових оцінок людина вже має сьогодні і чи цей Борщ вона вже
        оцінювала (тоді нова оцінка лише оновить стару і ліміт не діє).
        З акаунтом або з ?temp_user_id= для гостя.
        """
        who = review_rules.identity(request.user, request.query_params.get('temp_user_id', ''))
        if who is None:
            return Response(
                {'detail': 'Потрібен вхід або temp_user_id.', 'code': 'no_identity'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        borsch_id = request.query_params.get('borsch') or None
        if borsch_id:
            try:
                uuid.UUID(str(borsch_id))
            except ValueError:
                return Response({'borsch': ['Це не id Борщу.']}, status=status.HTTP_400_BAD_REQUEST)
        is_staff = bool(request.user.is_authenticated and request.user.is_staff)
        return Response(review_rules.today_state(who, borsch_id, is_staff=is_staff))

    def perform_create(self, serializer):
        """Створити відгук від поточного користувача й оновити агрегати."""
        review = serializer.save(user=self.request.user, temp_user_id='')
        self._recalculate_borsch_ratings(review.borsch)
    
    def perform_update(self, serializer):
        """
        Оновлення відгуку з перерахунком рейтингів борщу.
        """
        review = self.get_object()
        serializer.save()
        
        # Перерахунок рейтингів борщу
        self._recalculate_borsch_ratings(review.borsch)
    
    def perform_destroy(self, instance):
        """
        Видалення відгуку з перерахунком рейтингів борщу.
        """
        borsch = instance.borsch
        instance.delete()
        
        # Перерахунок рейтингів борщу
        self._recalculate_borsch_ratings(borsch)
    
    def _recalculate_borsch_ratings(self, borsch):
        """
        Перерахунок середніх оцінок для борщу.

        The arithmetic now lives in `core.ratings` and is also wired to the
        Review signals, so this call is belt-and-braces: it is idempotent and
        a no-op write when the signal already did the work. It stays because
        it keeps the recalculation visible at the point in the request where
        it matters, and because the API path must not depend on signal
        registration having succeeded. See `core/ratings.py`.
        """
        recalculate_borsch_ratings(borsch)


# =============================================================================
# FavoriteBorsch ViewSet
# =============================================================================

class FavoriteBorschViewSet(viewsets.ModelViewSet):
    """
    ViewSet для обраних борщів.
    
    Підтримує CRUD операції:
    - GET /api/favorites/ - список обраних борщів користувача
    - POST /api/favorites/ - додати борщ до обраних (потрібна авторизація)
    - DELETE /api/favorites/{id}/ - видалити з обраних (потрібна авторизація)
    """
    queryset = FavoriteBorsch.objects.all()
    serializer_class = FavoriteBorschSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = CustomPageNumberPagination
    
    def get_queryset(self):
        """Отримати список обраних борщів поточного користувача."""
        if self.request.user.is_authenticated:
            return FavoriteBorsch.objects.filter(
                user=self.request.user
            ).order_by('-added_at', 'id')
        return FavoriteBorsch.objects.none()
    
    def perform_create(self, serializer):
        """Створення запису з прив'язкою до поточного користувача."""
        if self.request.user.is_authenticated:
            serializer.save(user=self.request.user)
        else:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('Потрібна авторизація для додавання до обраних')


# =============================================================================
# User ViewSet (для сумісності)
# =============================================================================

class UserViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet для користувачів.
    
    Тільки читання (список та детальна інформація), тільки для staff:
    серіалізатор віддає пошту, а список раніше був публічним (NAV-168).
    Автора відгуку показує сам ReviewSerializer (author_username).
    """
    queryset = User.objects.order_by('id')
    serializer_class = UserSerializer
    permission_classes = [permissions.IsAdminUser]
    pagination_class = CustomPageNumberPagination
