"""
PATCH «особи» борщу й закладу лише staff, факти (ціна, грамовка) усім, хто увійшов.

До 14.11.2026 будь-який акаунт міг перейменувати чужий борщ, стерти йому всі
фото (photo_urls: []) чи підставити чужі посилання, або перенести заклад на
іншу вулицю. Застосунок шле PATCH борщу лише з price_uah / weight_grams
(етап 1, «Ціна досі 185 грн?»), а PATCH закладу не шле зовсім.
"""

import io
import shutil
import tempfile
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from core.models import Borsch, Place, PlaceType


class PatchIdentityBase(APITestCase):
    def setUp(self):
        cache.clear()
        self.place_type = PlaceType.objects.create(code='PID', label='Кафе')
        self.other_type = PlaceType.objects.create(code='PID2', label='Бістро')
        self.place = Place.objects.create(
            name='Ватра', address='пл. Ринок, 1',
            location_lat=Decimal('49.841700'), location_lng=Decimal('24.031500'),
            country='Україна', city='Львів', type=self.place_type,
        )
        self.other_place = Place.objects.create(
            name='Інший', address='вул. Інша, 2',
            location_lat=Decimal('50.450100'), location_lng=Decimal('30.523400'),
            country='Україна', city='Київ', type=self.place_type,
        )
        self.borsch = Borsch.objects.create(
            place=self.place, name='Червоний', type_meat='pork',
            price_uah=Decimal('0'), weight_grams=0,
            photo_urls=['/media/borsches/x/photos/a.jpg'],
        )
        self.user = User.objects.create_user(username='taster', password='x')
        self.staff = User.objects.create_user(username='moder', password='x', is_staff=True)

    def borsch_url(self):
        return reverse('borsch-detail', kwargs={'pk': self.borsch.id})

    def place_url(self):
        return reverse('place-detail', kwargs={'pk': self.place.id})

    def patch(self, url, body, user):
        self.client.force_authenticate(user)
        return self.client.patch(url, body, format='json')


class BorschPatchTests(PatchIdentityBase):
    IDENTITY = {
        'name': 'Перейменовано',
        'type_meat': 'beef',
        'photo_urls': [],
        'place': None,  # підставляється в тесті
    }

    def identity_payloads(self):
        payloads = dict(self.IDENTITY)
        payloads['place'] = str(self.other_place.id)
        return payloads

    def assert_borsch_untouched(self):
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.name, 'Червоний')
        self.assertEqual(self.borsch.type_meat, 'pork')
        self.assertEqual(self.borsch.photo_urls, ['/media/borsches/x/photos/a.jpg'])
        self.assertEqual(self.borsch.place_id, self.place.id)

    def test_normal_user_gets_403_on_each_identity_field(self):
        for field, value in self.identity_payloads().items():
            with self.subTest(field=field):
                response = self.patch(self.borsch_url(), {field: value}, self.user)
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
                self.assertIn(field, response.data['detail'])
                self.assertIn('модератор', response.data['detail'])
        self.assert_borsch_untouched()

    def test_identity_field_next_to_a_fact_rejects_the_whole_request(self):
        response = self.patch(self.borsch_url(), {'price_uah': 185, 'photo_urls': []}, self.user)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assert_borsch_untouched()
        self.assertEqual(self.borsch.price_uah, 0)
        self.assertIsNone(self.borsch.price_confirmed_at)

    def test_normal_user_can_patch_facts(self):
        for body in ({'price_uah': '185.00'}, {'weight_grams': 350},
                     {'price_uah': 190, 'weight_grams': 400}):
            with self.subTest(body=body):
                response = self.patch(self.borsch_url(), body, self.user)
                self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.price_uah, Decimal('190.00'))
        self.assertEqual(self.borsch.weight_grams, 400)
        self.assertIsNotNone(self.borsch.price_confirmed_at)
        self.assertIsNotNone(self.borsch.weight_confirmed_at)
        self.assert_borsch_untouched()

    def test_exact_payloads_the_app_sends(self):
        """
        map/frontend borschAPI.update({weight}) / ({price}) з гілки етапу 1
        (utils/borschFacts.js, saveMissingFacts) шле рівно ці тіла.
        """
        self.assertEqual(
            self.patch(self.borsch_url(), {'weight_grams': 350}, self.user).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.patch(self.borsch_url(), {'price_uah': 185}, self.user).status_code,
            status.HTTP_200_OK,
        )

    def test_read_only_and_unknown_keys_are_still_just_ignored(self):
        response = self.patch(self.borsch_url(), {
            'weight_grams': 300, 'overall_rating': 10, 'id': 'x', 'whatever': 1,
        }, self.user)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.overall_rating, Decimal('0.0'))
        self.assertEqual(self.borsch.weight_grams, 300)

    def test_staff_can_patch_everything(self):
        response = self.patch(self.borsch_url(), {
            'name': 'Червоний з пампушками', 'type_meat': 'beef',
            'photo_urls': [], 'price_uah': 200, 'weight_grams': 450,
        }, self.staff)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.name, 'Червоний з пампушками')
        self.assertEqual(self.borsch.type_meat, 'beef')
        self.assertEqual(self.borsch.photo_urls, [])
        self.assertEqual(self.borsch.price_uah, Decimal('200.00'))

    def test_staff_place_in_patch_is_ignored_as_before(self):
        """place PATCH не змінює ні для кого: його нема в BorschUpdateSerializer."""
        response = self.patch(self.borsch_url(), {'place': str(self.other_place.id)}, self.staff)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.place_id, self.place.id)

    def test_anonymous_patch_is_401(self):
        self.client.force_authenticate(None)
        for body in ({'price_uah': 185}, {'name': 'x'}):
            response = self.client.patch(self.borsch_url(), body, format='json')
            self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assert_borsch_untouched()

    def test_confirm_facts_stays_open(self):
        self.client.force_authenticate(self.user)
        response = self.client.post(
            f'/api/borsches/{self.borsch.id}/confirm_facts/', {'price_uah': 185}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_upload_photo_stays_open(self):
        media_dir = tempfile.mkdtemp(prefix='test_media_identity_')
        self.addCleanup(shutil.rmtree, media_dir, ignore_errors=True)
        buffer = io.BytesIO()
        Image.new('RGB', (2, 2), (180, 30, 40)).save(buffer, format='JPEG')
        self.client.force_authenticate(self.user)
        self.addCleanup(shutil.rmtree, media_dir + '-pending', ignore_errors=True)
        with override_settings(MEDIA_ROOT=media_dir, MEDIA_URL='/media/',
                               PENDING_PHOTOS_ROOT=media_dir + '-pending'):
            response = self.client.post(
                f'/api/borsches/{self.borsch.id}/upload_photo/',
                {'photo': SimpleUploadedFile('b.jpg', buffer.getvalue(), content_type='image/jpeg')},
                format='multipart',
            )
        # З 16.11.2026 фото від людини спершу на перевірці (NAV-218): photo_urls
        # не змінюється, доки фото не схвалять; старе фото не стерлось.
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.photo_urls, ['/media/borsches/x/photos/a.jpg'])

    def test_creating_a_borsch_stays_open(self):
        self.client.force_authenticate(self.user)
        response = self.client.post(reverse('borsch-list'), {
            'place': str(self.place.id), 'name': 'Зелений', 'type_meat': 'no_meat',
            'price_uah': '150.00', 'weight_grams': 300,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)


class PlacePatchTests(PatchIdentityBase):
    def identity_payloads(self):
        return {
            'name': 'Перейменовано',
            'address': 'вул. Чужа, 9',
            'location_lat': '50.000000',
            'location_lng': '30.000000',
            'country': 'Польща',
            'city': 'Краків',
            'type': self.other_type.id,
        }

    def assert_place_untouched(self):
        self.place.refresh_from_db()
        self.assertEqual(self.place.name, 'Ватра')
        self.assertEqual(self.place.address, 'пл. Ринок, 1')
        self.assertEqual(self.place.location_lat, Decimal('49.841700'))
        self.assertEqual(self.place.location_lng, Decimal('24.031500'))
        self.assertEqual(self.place.country, 'Україна')
        self.assertEqual(self.place.city, 'Львів')
        self.assertEqual(self.place.type, self.place_type)

    def test_normal_user_gets_403_on_each_place_field(self):
        for field, value in self.identity_payloads().items():
            with self.subTest(field=field):
                response = self.patch(self.place_url(), {field: value}, self.user)
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
                self.assertIn(field, response.data['detail'])
        self.assert_place_untouched()

    def test_staff_can_patch_every_place_field(self):
        response = self.patch(self.place_url(), self.identity_payloads(), self.staff)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.place.refresh_from_db()
        self.assertEqual(self.place.name, 'Перейменовано')
        self.assertEqual(self.place.city, 'Краків')
        self.assertEqual(self.place.type, self.other_type)
        self.assertEqual(self.place.location_lat, Decimal('50.000000'))

    def test_anonymous_patch_is_401(self):
        self.client.force_authenticate(None)
        response = self.client.patch(self.place_url(), {'name': 'x'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assert_place_untouched()

    def test_creating_a_place_stays_open(self):
        self.client.force_authenticate(self.user)
        response = self.client.post(reverse('place-list'), {
            'name': 'Новий заклад', 'address': 'вул. Нова, 2',
            'location_lat': '49.839700', 'location_lng': '24.029700',
            'country': 'Україна', 'city': 'Львів', 'type': self.place_type.id,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)


class CreateWithPhotoUrlsTests(PatchIdentityBase):
    """
    POST /api/borsches/ з непорожніми photo_urls лише staff: інакше будь-хто
    створює борщ із довільними посиланнями на картинки. Порожнє чи відсутнє
    поле працює як раніше. У закладу полів з посиланнями чи медіа нема.
    """

    def app_borsch_body(self, **extra):
        """
        Рівно те, що шле map/frontend borschAPI.create (main, develop і
        feat/bowl-two-moments, 14.11.2026; виклики з addBorschSubmit.js і
        SelectPlacePageFinish.jsx): ціна й грамовка числами, без photo_urls.
        """
        body = {
            'name': 'Борщ з пампушками',
            'place': str(self.place.id),
            'type_meat': 'pork',
            'price_uah': 185,
            'weight_grams': 350,
        }
        body.update(extra)
        return body

    def create(self, body, user):
        self.client.force_authenticate(user)
        return self.client.post(reverse('borsch-list'), body, format='json')

    def test_app_body_without_photo_urls_still_creates(self):
        response = self.create(self.app_borsch_body(), self.user)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        created = Borsch.objects.get(pk=response.data['id'])
        self.assertEqual(created.photo_urls, [])

    def test_empty_photo_urls_still_creates(self):
        response = self.create(self.app_borsch_body(photo_urls=[]), self.user)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertEqual(Borsch.objects.get(pk=response.data['id']).photo_urls, [])

    def test_normal_user_with_photo_urls_gets_403_and_nothing_is_created(self):
        before = Borsch.objects.count()
        for urls in (['https://evil.example/x.jpg'], ['/media/borsches/x/photos/a.jpg'], 'https://evil.example/x.jpg'):
            with self.subTest(urls=urls):
                response = self.create(self.app_borsch_body(photo_urls=urls), self.user)
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
                self.assertIn('photo_urls', response.data['detail'])
                self.assertIn('upload_photo', response.data['detail'])
        self.assertEqual(Borsch.objects.count(), before)

    def test_staff_can_create_with_photo_urls(self):
        response = self.create(
            self.app_borsch_body(photo_urls=['/media/borsches/x/photos/a.jpg']), self.staff
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertEqual(
            Borsch.objects.get(pk=response.data['id']).photo_urls,
            ['/media/borsches/x/photos/a.jpg'],
        )

    def test_app_place_body_still_creates(self):
        """placesAPI.create з addBorschSubmit.js: без type, координати числами."""
        self.client.force_authenticate(self.user)
        response = self.client.post(reverse('place-list'), {
            'name': 'Нова Ватра',
            'address': 'вул. Нова, 2, Львів',
            'city': 'Львів',
            'country': 'Україна',
            'location_lat': 49.8397,
            'location_lng': 24.0297,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)

    def test_upload_photo_and_confirm_facts_are_not_create(self):
        """Обидва POST, але не створення: правило їх не зачіпає."""
        self.client.force_authenticate(self.user)
        response = self.client.post(
            f'/api/borsches/{self.borsch.id}/confirm_facts/',
            {'weight_grams': 350, 'photo_urls': ['https://evil.example/x.jpg']}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.photo_urls, ['/media/borsches/x/photos/a.jpg'])
