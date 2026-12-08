"""
Заклад без дублів: Google Place ID і «та сама назва ближче ніж за 50 м»
(core/places.py), плюс новий борщ без відомих ціни й грамовки.
"""

from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from core.models import Borsch, Place, PlaceType
from core.places import distance_m, get_or_create_place, normalize_place_name

GID = 'ChIJN1t_tDeuEmsRUsoyG83frY4'
GID_OTHER = 'ChIJP3Sa8ziYEmsRUKgyFmh9AQM'

# Ватра, пл. Ринок, Львів. 0,0001° широти ≈ 11 м.
LAT, LNG = Decimal('49.841700'), Decimal('24.031500')


class HelpersTests(TestCase):
    def test_normalize_place_name(self):
        same = ['Ресторан «Ватра»', 'ресторан ватра', '  РЕСТОРАН   "Ватра" ', 'Ресторан, Ватра!']
        self.assertEqual({normalize_place_name(n) for n in same}, {'ресторан ватра'})
        self.assertEqual(normalize_place_name("Пив'ярня"), normalize_place_name('Пивʼярня'))
        self.assertNotEqual(normalize_place_name('Ватра'), normalize_place_name('Ватра 2'))

    def test_distance(self):
        self.assertAlmostEqual(distance_m(LAT, LNG, LAT + Decimal('0.001'), LNG), 111.2, delta=0.5)
        self.assertEqual(distance_m(LAT, LNG, LAT, LNG), 0)


class GooglePlaceDedupTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.place_type = PlaceType.objects.create(code='G', label='Ресторан')
        self.user = User.objects.create_user(username='taster', password='x')
        self.staff = User.objects.create_user(username='moder', password='x', is_staff=True)
        self.client.force_authenticate(self.user)

    def body(self, **over):
        """Тіло placesAPI.create з addBorschSubmit.js (без type) плюс google_place_id."""
        data = {
            'name': 'Ватра',
            'address': 'пл. Ринок, 1, Львів',
            'city': 'Львів',
            'country': 'Україна',
            'location_lat': float(LAT),
            'location_lng': float(LNG),
        }
        data.update(over)
        return data

    def post(self, **over):
        return self.client.post(reverse('place-list'), self.body(**over), format='json')

    def test_the_app_body_still_creates(self):
        response = self.post()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertFalse(response.data['reused'])
        self.assertIsNone(response.data['google_place_id'])
        self.assertEqual(Place.objects.count(), 1)

    def test_new_google_place_is_created_with_its_id(self):
        response = self.post(google_place_id=GID)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertFalse(response.data['reused'])
        self.assertEqual(Place.objects.get(pk=response.data['id']).google_place_id, GID)

    def test_same_google_id_returns_the_existing_place(self):
        first = self.post(google_place_id=GID)
        # інша назва й інші координати: Google ID важить більше
        second = self.post(google_place_id=GID, name='Vatra Restaurant',
                           location_lat=50.45, location_lng=30.52)
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertTrue(second.data['reused'])
        self.assertEqual(second.data['id'], first.data['id'])
        self.assertEqual(second.data['name'], 'Ватра')
        self.assertEqual(Place.objects.count(), 1)

    def test_same_name_within_50_m_is_reused_without_an_id(self):
        first = self.post()
        near = self.post(name=' ватра ',
                         location_lat=float(LAT + Decimal('0.0003')))  # ≈ 33 м
        self.assertEqual(near.status_code, status.HTTP_200_OK)
        self.assertTrue(near.data['reused'])
        self.assertEqual(near.data['id'], first.data['id'])

    def test_same_name_further_than_50_m_is_a_new_place(self):
        self.post()
        far = self.post(location_lat=float(LAT + Decimal('0.0008')))  # ≈ 89 м
        self.assertEqual(far.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Place.objects.count(), 2)

    def test_other_name_next_door_is_a_new_place(self):
        self.post()
        other = self.post(name='Криївка', location_lng=float(LNG + Decimal('0.0001')))
        self.assertEqual(other.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Place.objects.count(), 2)

    def test_name_match_fills_a_missing_google_id(self):
        first = self.post()
        again = self.post(google_place_id=GID, name='ВАТРА')
        self.assertTrue(again.data['reused'])
        self.assertEqual(Place.objects.get(pk=first.data['id']).google_place_id, GID)
        # і тепер знаходиться за id навіть з іншою назвою
        by_id = self.post(google_place_id=GID, name='Vatra', location_lat=50.0)
        self.assertEqual(by_id.data['id'], first.data['id'])

    def test_name_match_does_not_overwrite_someone_elses_google_id(self):
        first = self.post(google_place_id=GID)
        again = self.post(google_place_id=GID_OTHER)
        self.assertTrue(again.data['reused'])
        self.assertEqual(again.data['id'], first.data['id'])
        self.assertEqual(Place.objects.get(pk=first.data['id']).google_place_id, GID)
        self.assertFalse(Place.objects.filter(google_place_id=GID_OTHER).exists())

    def test_blank_or_null_google_id_means_none(self):
        self.assertEqual(self.post(google_place_id='').status_code, status.HTTP_201_CREATED)
        self.assertEqual(
            self.post(google_place_id=None, name='Криївка').status_code, status.HTTP_201_CREATED,
        )
        self.assertEqual(Place.objects.filter(google_place_id__isnull=True).count(), 2)

    def test_garbage_google_id_is_400(self):
        for bad in ('short', 'with spaces in it ok?', 'x' * 300):
            with self.subTest(bad=bad):
                self.assertEqual(self.post(google_place_id=bad).status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Place.objects.exists())

    def test_concurrent_create_with_the_same_google_id_reuses(self):
        """Інший запит створив заклад з цим id між нашою перевіркою і записом."""
        def someone_else_was_faster(*args, **kwargs):
            Place.objects.create(
                name='Ватра', address='a', location_lat=LAT, location_lng=LNG,
                country='Україна', city='Львів', google_place_id=GID,
            )
            return None

        with mock.patch('core.places.find_same_place_nearby', side_effect=someone_else_was_faster):
            place, reused = get_or_create_place({
                'name': 'Ватра', 'address': 'a', 'location_lat': LAT, 'location_lng': LNG,
                'country': 'Україна', 'city': 'Львів', 'google_place_id': GID,
            })
        self.assertTrue(reused)
        self.assertEqual(Place.objects.filter(google_place_id=GID).count(), 1)
        self.assertEqual(place.google_place_id, GID)

    def test_list_filter_and_read_field(self):
        created = self.post(google_place_id=GID)
        self.post(name='Криївка', location_lat=50.0)
        self.client.force_authenticate(None)
        listed = self.client.get(reverse('place-list'), {'google_place_id': GID})
        self.assertEqual(listed.data['count'], 1)
        self.assertEqual(listed.data['results'][0]['id'], created.data['id'])
        detail = self.client.get(reverse('place-detail', kwargs={'pk': created.data['id']}))
        self.assertEqual(detail.data['google_place_id'], GID)

    def test_google_id_is_staff_only_on_patch(self):
        place = Place.objects.get(pk=self.post().data['id'])
        url = reverse('place-detail', kwargs={'pk': place.id})
        self.assertEqual(
            self.client.patch(url, {'google_place_id': GID}, format='json').status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.client.force_authenticate(self.staff)
        self.assertEqual(
            self.client.patch(url, {'google_place_id': GID}, format='json').status_code,
            status.HTTP_200_OK,
        )
        place.refresh_from_db()
        self.assertEqual(place.google_place_id, GID)

    def test_staff_patch_cannot_steal_a_used_google_id(self):
        self.post(google_place_id=GID)
        other = Place.objects.get(pk=self.post(name='Криївка', location_lat=50.0).data['id'])
        self.client.force_authenticate(self.staff)
        response = self.client.patch(
            reverse('place-detail', kwargs={'pk': other.id}), {'google_place_id': GID}, format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)


class BorschWithUnknownFactsTests(APITestCase):
    """
    POST /api/borsches/ з самою назвою: «Мені принесли Борщ», ціну й грамовку
    питають після того, як людина поїла.
    """

    def setUp(self):
        cache.clear()
        place_type = PlaceType.objects.create(code='U', label='Кафе')
        self.place = Place.objects.create(
            name='Ватра', address='a', location_lat=LAT, location_lng=LNG,
            country='Україна', city='Львів', type=place_type,
        )
        self.client.force_authenticate(User.objects.create_user(username='u', password='x'))

    def create(self, **body):
        return self.client.post(
            reverse('borsch-list'), {'place': str(self.place.id), **body}, format='json'
        )

    def assert_unknown(self, borsch, price=True, weight=True):
        if price:
            self.assertEqual(borsch.price_uah, 0)
            self.assertIsNone(borsch.price_confirmed_at)
        if weight:
            self.assertEqual(borsch.weight_grams, 0)
            self.assertIsNone(borsch.weight_confirmed_at)

    def test_name_only(self):
        response = self.create(name='Борщ дня')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        borsch = Borsch.objects.get(pk=response.data['id'])
        self.assert_unknown(borsch)
        self.assertEqual(borsch.type_meat, 'other')
        card = self.client.get(reverse('borsch-detail', kwargs={'pk': borsch.id})).data
        self.assertTrue(card['price_needs_confirmation'])
        self.assertTrue(card['weight_needs_confirmation'])

    def test_explicit_zero_is_unknown(self):
        response = self.create(name='Борщ дня', type_meat='pork', price_uah=0, weight_grams=0)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assert_unknown(Borsch.objects.get(pk=response.data['id']))

    def test_one_known_one_unknown(self):
        response = self.create(name='Борщ дня', price_uah='185.00')
        borsch = Borsch.objects.get(pk=response.data['id'])
        self.assertEqual(borsch.price_uah, Decimal('185.00'))
        self.assertIsNotNone(borsch.price_confirmed_at)
        self.assert_unknown(borsch, price=False)

    def test_the_app_body_with_empty_inputs(self):
        """borschAPI.create шле Number('') = 0, коли людина нічого не вписала."""
        response = self.create(name='Борщ', type_meat='other', price_uah=0, weight_grams=0)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_the_app_body_with_values_still_works(self):
        response = self.create(name='Борщ', type_meat='pork', price_uah=185, weight_grams=350)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        borsch = Borsch.objects.get(pk=response.data['id'])
        self.assertIsNotNone(borsch.price_confirmed_at)
        self.assertIsNotNone(borsch.weight_confirmed_at)

    def test_negatives_and_null_are_still_400(self):
        for body in ({'price_uah': -1}, {'weight_grams': -5}, {'price_uah': None}, {'weight_grams': None}):
            with self.subTest(body=body):
                self.assertEqual(self.create(name='Борщ', **body).status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Borsch.objects.exists())

    def test_name_and_place_are_still_required(self):
        self.assertEqual(self.create().status_code, status.HTTP_400_BAD_REQUEST)
        response = self.client.post(reverse('borsch-list'), {'name': 'Борщ'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
