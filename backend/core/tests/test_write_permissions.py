"""
Хто може змінювати заклади й борщі.

До цієї правки будь-хто з акаунтом міг видалити будь-який борщ чи заклад
(каскадом разом з усіма оцінками) або перезаписати його через PUT. Тепер:
читають усі, POST і PATCH для всіх, хто увійшов, а DELETE і PUT лише staff.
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

from core.models import Borsch, Place, PlaceType, Review


class WritePermissionsTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.place_type = PlaceType.objects.create(code='PERM', label='Кафе')
        self.place = Place.objects.create(
            name='Заклад', address='вул. Тестова, 1',
            location_lat=Decimal('50.450100'), location_lng=Decimal('30.523400'),
            country='Україна', city='Київ', type=self.place_type,
        )
        self.borsch = Borsch.objects.create(
            place=self.place, name='Борщ', type_meat='beef',
            price_uah=Decimal('150.00'), weight_grams=400, photo_urls=[],
        )
        Review.objects.create(
            borsch=self.borsch, message='', rating_salt=7, rating_meat=7,
            rating_beet=7, rating_density=7, rating_aftertaste=7,
            rating_serving=7, overall_rating=7,
        )
        self.user = User.objects.create_user(username='taster', password='x')
        self.staff = User.objects.create_user(username='moder', password='x', is_staff=True)

    def _borsch_url(self):
        return reverse('borsch-detail', kwargs={'pk': self.borsch.id})

    def _place_url(self):
        return reverse('place-detail', kwargs={'pk': self.place.id})

    # --- DELETE -------------------------------------------------------------

    def test_signed_in_user_cannot_delete_a_borsch(self):
        self.client.force_authenticate(self.user)
        response = self.client.delete(self._borsch_url())

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Borsch.objects.filter(pk=self.borsch.pk).exists())
        # каскад не зачепив оцінки
        self.assertEqual(Review.objects.filter(borsch=self.borsch).count(), 1)
        self.assertIn('модератор', response.data['detail'])

    def test_signed_in_user_cannot_delete_a_place(self):
        self.client.force_authenticate(self.user)
        response = self.client.delete(self._place_url())

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertTrue(Place.objects.filter(pk=self.place.pk).exists())
        self.assertTrue(Borsch.objects.filter(pk=self.borsch.pk).exists())

    def test_anonymous_cannot_delete(self):
        self.assertEqual(self.client.delete(self._borsch_url()).status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.delete(self._place_url()).status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertTrue(Borsch.objects.filter(pk=self.borsch.pk).exists())

    def test_staff_can_delete_a_borsch(self):
        self.client.force_authenticate(self.staff)
        response = self.client.delete(self._borsch_url())

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Borsch.objects.filter(pk=self.borsch.pk).exists())

    def test_staff_can_delete_a_place(self):
        self.client.force_authenticate(self.staff)
        response = self.client.delete(self._place_url())

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Place.objects.filter(pk=self.place.pk).exists())

    def test_inactive_staff_cannot_delete(self):
        self.staff.is_active = False
        self.staff.save(update_fields=['is_active'])
        self.client.force_authenticate(self.staff)

        response = self.client.delete(self._borsch_url())

        self.assertIn(response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))
        self.assertTrue(Borsch.objects.filter(pk=self.borsch.pk).exists())

    # --- PUT ----------------------------------------------------------------

    def test_signed_in_user_cannot_put_a_borsch(self):
        self.client.force_authenticate(self.user)
        response = self.client.put(self._borsch_url(), {
            'name': 'Перезаписано', 'type_meat': 'pork',
            'price_uah': '1.00', 'weight_grams': 1, 'photo_urls': [],
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn('PATCH', response.data['detail'])
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.name, 'Борщ')

    def test_signed_in_user_cannot_put_a_place(self):
        self.client.force_authenticate(self.user)
        response = self.client.put(self._place_url(), {
            'name': 'Перезаписано', 'address': 'x', 'location_lat': '1',
            'location_lng': '1', 'country': 'x', 'city': 'x', 'type': self.place_type.id,
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.place.refresh_from_db()
        self.assertEqual(self.place.name, 'Заклад')

    def test_staff_can_put_a_borsch(self):
        self.client.force_authenticate(self.staff)
        response = self.client.put(self._borsch_url(), {
            'name': 'Борщ (виправлено)', 'type_meat': 'pork',
            'price_uah': '160.00', 'weight_grams': 350, 'photo_urls': [],
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.name, 'Борщ (виправлено)')

    # --- те, що мусить лишитись відкритим -----------------------------------

    def test_signed_in_user_can_still_create_a_place_and_a_borsch(self):
        self.client.force_authenticate(self.user)
        place = self.client.post(reverse('place-list'), {
            'name': 'Новий заклад', 'address': 'вул. Нова, 2',
            'location_lat': '49.839700', 'location_lng': '24.029700',
            'country': 'Україна', 'city': 'Львів', 'type': self.place_type.id,
        }, format='json')
        self.assertEqual(place.status_code, status.HTTP_201_CREATED)

        borsch = self.client.post(reverse('borsch-list'), {
            'place': place.data['id'], 'name': 'Новий борщ', 'type_meat': 'beef',
            'price_uah': '175.00', 'weight_grams': 350,
        }, format='json')
        self.assertEqual(borsch.status_code, status.HTTP_201_CREATED)

    def test_signed_in_user_can_still_patch_price_and_weight(self):
        self.client.force_authenticate(self.user)
        response = self.client.patch(self._borsch_url(), {
            'price_uah': '185.00', 'weight_grams': 350,
        }, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.price_uah, Decimal('185.00'))
        self.assertEqual(self.borsch.weight_grams, 350)

    def test_place_patch_is_staff_only_now(self):
        """З 14.11.2026 PATCH закладу лише staff (див. test_patch_identity.py)."""
        self.client.force_authenticate(self.user)
        response = self.client.patch(self._place_url(), {'address': 'вул. Нова, 3'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.client.force_authenticate(self.staff)
        response = self.client.patch(self._place_url(), {'address': 'вул. Нова, 3'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.place.refresh_from_db()
        self.assertEqual(self.place.address, 'вул. Нова, 3')

    def test_signed_in_user_can_still_upload_a_photo(self):
        media_dir = tempfile.mkdtemp(prefix='test_media_perm_')
        self.addCleanup(shutil.rmtree, media_dir, ignore_errors=True)
        self.client.force_authenticate(self.user)
        # Справжній JPEG, а не байти-заглушка: PR #19 перевіряє, що це фото.
        buffer = io.BytesIO()
        Image.new('RGB', (2, 2), (180, 30, 40)).save(buffer, format='JPEG')
        photo = SimpleUploadedFile('b.jpg', buffer.getvalue(), content_type='image/jpeg')
        with override_settings(MEDIA_ROOT=media_dir, MEDIA_URL='/media/',
                               PENDING_PHOTOS_ROOT=media_dir + '-pending'):
            response = self.client.post(
                f'/api/borsches/{self.borsch.id}/upload_photo/',
                {'photo': photo},
                format='multipart',
            )
        self.addCleanup(shutil.rmtree, media_dir + '-pending', ignore_errors=True)

        # з 16.11.2026 фото від людини спершу на перевірці (NAV-218)
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(response.data['status'], 'pending')

    def test_anonymous_can_still_read(self):
        self.assertEqual(self.client.get(self._borsch_url()).status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get(self._place_url()).status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get(reverse('borsch-list')).status_code, status.HTTP_200_OK)
