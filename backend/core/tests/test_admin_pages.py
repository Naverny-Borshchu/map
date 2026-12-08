"""
Кожна сторінка адмінки й браузерного API відкривається з кодом 200.

Навіщо: прод працює на Python 3.14, а Django 4.2 на 3.14 падає на
copy(django.template.Context) з «'super' object has no attribute 'dicts'».
Inclusion-теги адмінки (submit_row, result_list, pagination...) роблять саме
це, тож списки й форми адмінки віддавали 500, хоча сторінка входу
відкривалась. Лікує це Django 5.2 (Python 3.14 підтримується з 5.2.8).

Тест обходить усі моделі, зареєстровані в admin.site, а не фіксований
список: нова модель в адмінці без запису тут впаде з підказкою, що додати.
"""

import io
import shutil
import tempfile
from decimal import Decimal
from pathlib import Path

from django.contrib import admin
from django.contrib.auth.models import Group, Permission, User
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from PIL import Image
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from core.auth_service import issue_token
from memory.models import MemoryPin, MemoryReport
from core.models import (
    Borsch,
    BorschCheck,
    BorschPhoto,
    DataFixBackup,
    FavoriteBorsch,
    Place,
    PlaceType,
    Review,
    Table,
    TableBorsch,
    Tip,
    TipVote,
    UserProfile,
)

SCORES = dict(
    rating_salt=8, rating_meat=7, rating_beet=9, rating_density=8,
    rating_aftertaste=8, rating_serving=7, overall_rating=8,
)


class AdminPagesRenderTests(TestCase):
    maxDiff = None  # показати всі зламані сторінки, а не перші кілька

    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_superuser(username='admin-staff', email='staff@example.com', password='x')
        cls.alice = User.objects.create_user(username='alice', email='alice@example.com', password='x')
        UserProfile.objects.create(
            user=cls.alice, google_id='g-alice', given_name='Аліса', surname='Борщ', country='Україна',
            avatar_url='https://example.com/a.jpg',
        )
        group = Group.objects.create(name='Модератори')
        group.permissions.add(Permission.objects.get(codename='moderate_photos'))

        place_type = PlaceType.objects.create(code='CAFE', label='Кафе')
        cls.place = Place.objects.create(
            name='Ватра', address='вул. Руська, 1', location_lat=Decimal('49.84'), location_lng=Decimal('24.03'),
            country='Україна', city='Львів', type=place_type,
        )
        cls.borsch = Borsch.objects.create(
            place=cls.place, name='Червоний', type_meat='pork', price_uah=150, weight_grams=350,
            photo_urls=['/media/borsches/x/photos/a.jpg'], created_by=cls.alice,
        )
        Review.objects.create(borsch=cls.borsch, user=cls.alice, message='Смачно', **SCORES)
        FavoriteBorsch.objects.create(user=cls.alice, borsch=cls.borsch)

        cls.table = table = Table.objects.create(place=cls.place, host=cls.alice, title='Застілля')
        TableBorsch.objects.create(table=table, borsch=cls.borsch, position=1)
        Review.objects.create(
            borsch=cls.borsch, table=table, temp_user_id='table_guest:x', guest_name='Оля',
            message='', **SCORES,
        )

        cls.tip = tip = Tip.objects.create(place=cls.place, author=cls.alice, note='Є борщ')
        TipVote.objects.create(tip=tip, user=cls.staff, kind=TipVote.KIND_CONFIRM)

        DataFixBackup.objects.create(
            migration='0009_type_meat_codes', model='Borsch', object_id=str(cls.borsch.pk),
            field='type_meat', old_value='свинина', new_value='pork',
        )
        cls.photo = BorschPhoto.objects.create(
            borsch=cls.borsch, file_name='0f8fad5b-d9cb-469f-a165-70867728950e.jpg', kind='jpeg',
            uploaded_by=cls.alice,
        )
        issue_token(cls.alice, 'photo-guard')
        # NAV-228: другий Борщ у тому самому закладі ставить перевірку двійника
        twin = Borsch.objects.create(place=cls.place, name='Червоний з пампушками', price_uah=0, weight_grams=0)
        assert BorschCheck.objects.filter(subject_id=twin.pk).exists()

        # Мапа памʼяті (memory/): пін і скарга на нього
        pin = MemoryPin.objects.create(
            from_name='Полтава', from_lat=Decimal('49.59'), from_lng=Decimal('34.55'),
            text='Борщ з квасолею, як у бабусі', signature='Оля',
        )
        MemoryReport.objects.create(pin=pin, reason='spam')

        refresh = RefreshToken.for_user(cls.alice)  # пише OutstandingToken
        BlacklistedToken.objects.create(token=OutstandingToken.objects.get(jti=refresh['jti']))

    def setUp(self):
        cache.clear()  # ліміти DRF спільні між тестами
        self.client.force_login(self.staff)
        self.pending = Path(tempfile.mkdtemp(prefix='nb-admin-pages-'))
        self.addCleanup(shutil.rmtree, self.pending, ignore_errors=True)
        override = override_settings(PENDING_PHOTOS_ROOT=self.pending)
        override.enable()
        self.addCleanup(override.disable)

    def open_all(self, client, urls, method='get', **extra):
        """Відкриває кожен URL і повертає список зламаних (усі, а не лише перший)."""
        broken = []
        for url, data in urls:
            try:
                response = getattr(client, method)(url, data or {}, **extra)
            except Exception as exc:  # тестовий клієнт перекидає виняток в'юхи замість 500
                broken.append(f'{method.upper()} {url}: {type(exc).__name__}: {exc}')
                # інакше залишок винятку клієнт перекине на наступному URL
                client.exc_info = None
                continue
            if response.status_code != 200:
                broken.append(f'{method.upper()} {url}: HTTP {response.status_code}')
        return broken

    def admin_model_urls(self):
        """URL кожної стандартної сторінки кожної моделі з admin.site."""
        request = RequestFactory().get('/admin/')
        request.user = self.staff
        gets, posts, missing = [], [], []
        for model, model_admin in admin.site._registry.items():
            opts = model._meta
            prefix = f'admin:{opts.app_label}_{opts.model_name}'
            obj = model._default_manager.order_by('pk').first()
            if obj is None:
                missing.append(opts.label)
                continue
            changelist = reverse(f'{prefix}_changelist')
            gets.append((changelist, None))
            if model_admin.get_search_fields(request):
                gets.append((changelist, {'q': 'борщ'}))
            if model_admin.has_add_permission(request):
                gets.append((reverse(f'{prefix}_add'), None))
            gets.append((reverse(f'{prefix}_change', args=[obj.pk]), None))
            gets.append((reverse(f'{prefix}_history', args=[obj.pk]), None))
            if model_admin.has_delete_permission(request, obj):
                gets.append((reverse(f'{prefix}_delete', args=[obj.pk]), None))
                # сторінка підтвердження дії «видалити вибрані» (без 'post' нічого не видаляє)
                posts.append((changelist, {'action': 'delete_selected', '_selected_action': [str(obj.pk)]}))
        return gets, posts, missing

    def test_every_registered_model_page_renders(self):
        gets, posts, missing = self.admin_model_urls()
        self.assertEqual(
            missing, [],
            'Для цих моделей з адмінки нема запису в setUpTestData, тож їхня форма не перевіряється: додайте запис',
        )
        self.assertGreaterEqual(len(admin.site._registry), 15)
        broken = self.open_all(self.client, gets) + self.open_all(self.client, posts, method='post')
        self.assertEqual(broken, [], f'{len(broken)} сторінок адмінки не відкрились')

    def test_admin_index_and_custom_pages_render(self):
        Path(self.pending, str(self.borsch.pk)).mkdir(parents=True)
        buffer = io.BytesIO()
        Image.new('RGB', (8, 8), (155, 27, 48)).save(buffer, format='JPEG')
        Path(self.pending, str(self.borsch.pk), self.photo.file_name).write_bytes(buffer.getvalue())

        urls = [
            (reverse('admin:index'), None),
            (reverse('admin:app_list', args=['core']), None),
            (reverse('admin:password_change'), None),
            (reverse('admin:auth_user_password_change', args=[self.alice.pk]), None),
            # кастомні сторінки: /admin/... з core/admin_extra.py і /api/admin/... з core/urls.py
            (reverse('admin:stats'), None),
            (reverse('admin:analytics'), None),
            (reverse('admin:analytics-data'), {'days': '30'}),
            ('/api/admin/stats/', None),
            ('/api/admin/analytics/', None),
            (reverse('admin:core_borschphoto_file', args=[self.photo.pk]), None),
        ]
        self.assertEqual(self.open_all(self.client, urls), [])

        response = self.client.get(reverse('admin:stats'))
        self.assertContains(response, 'Django')

    def test_browsable_api_pages_render(self):
        api = APIClient()
        api.force_authenticate(self.staff)  # staff бачить і HTML-форми запису
        urls = [
            ('/api/', None),
            ('/api/borsches/', None),
            (f'/api/borsches/{self.borsch.pk}/', None),
            ('/api/places/', None),
            (f'/api/places/{self.place.pk}/', None),
            ('/api/reviews/', None),
            ('/api/place-types/', None),
        ]
        self.assertEqual(self.open_all(api, urls, HTTP_ACCEPT='text/html'), [])
        response = api.get('/api/borsches/', HTTP_ACCEPT='text/html')
        self.assertTrue(response['Content-Type'].startswith('text/html'), response['Content-Type'])
        self.assertContains(response, 'Червоний')

    def test_every_api_section_renders_in_the_browser(self):
        # Кожен розділ роутера (а не вибрані): 16.11.2026 /api/tables/ і /api/tips/
        # падали з AssertionError (без serializer_class), бо їх не було в списку.
        # Staff бачить усе (200); звичайна людина 200 або 403, але не виняток.
        from core.urls import router
        lists = [(f'/api/{prefix}/', None) for prefix, _viewset, _basename in router.registry]
        details = [
            (f'/api/tables/{self.table.code}/', None),
            (f'/api/tables/{self.table.code}/results/', None),
            (f'/api/tips/{self.tip.pk}/', None),
        ]
        staff = APIClient()
        staff.force_authenticate(self.staff)
        self.assertEqual(self.open_all(staff, lists + details, HTTP_ACCEPT='text/html'), [])
        self.assertEqual(self.open_all(staff, [(u, None) for u, _ in lists], method='options'), [])
        person = APIClient()
        person.force_authenticate(self.alice)
        broken = [b for b in self.open_all(person, lists + details, HTTP_ACCEPT='text/html')
                  if not b.endswith('HTTP 403')]
        self.assertEqual(broken, [])
