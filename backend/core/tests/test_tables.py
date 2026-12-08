"""
«Стіл» (етап 2 концепту «Оцінка Борщу 2.0»): API, наосліп, гості, підсумок
і те, як оцінки за столом входять у публічний рейтинг борщу.
"""

import hashlib
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework.throttling import SimpleRateThrottle

from core.models import Borsch, Place, PlaceType, Review, Table, TableBorsch, UserProfile
from core.tables import (
    CODE_ALPHABET,
    clean_guest_name,
    generate_table_code,
    guest_key,
    normalize_code,
)

SCORE_FIELDS = (
    'rating_salt', 'rating_meat', 'rating_beet', 'rating_density',
    'rating_aftertaste', 'rating_serving', 'overall_rating',
)


def scores(value=8, **over):
    data = {field: value for field in SCORE_FIELDS}
    data.update(over)
    return data


class TableFixtures(APITestCase):
    """Заклад «Ватра» з трьома борщами, ще один заклад, ведучий, гості, staff."""

    def setUp(self):
        cache.clear()
        self.place_type = PlaceType.objects.create(code='TBL', label='Ресторан')
        self.place = self._place('Ватра')
        self.other_place = self._place('Сусідній заклад')
        self.red = Borsch.objects.create(
            place=self.place, name='Червоний', type_meat='pork',
            price_uah=Decimal('185.00'), weight_grams=350, photo_urls=['/media/red.jpg'],
        )
        self.green = Borsch.objects.create(
            place=self.place, name='Зелений', type_meat='no_meat',
            price_uah=Decimal('0'), weight_grams=0, photo_urls=[],
        )
        self.white = Borsch.objects.create(
            place=self.place, name='Білий', type_meat='chicken',
            price_uah=Decimal('160.00'), weight_grams=300, photo_urls=[],
        )
        self.foreign = Borsch.objects.create(
            place=self.other_place, name='Чужий', type_meat='beef',
            price_uah=Decimal('200.00'), weight_grams=400,
        )
        self.host = User.objects.create_user(username='host@example.com', password='x')
        UserProfile.objects.create(user=self.host, given_name='Андрій')
        self.alice = User.objects.create_user(username='alice@example.com', password='x')
        UserProfile.objects.create(user=self.alice, given_name='Аліса')
        self.bob = User.objects.create_user(username='bob', password='x')
        self.staff = User.objects.create_user(username='moder', password='x', is_staff=True)

    def _place(self, name):
        return Place.objects.create(
            name=name, address='вул. Тестова, 1',
            location_lat=Decimal('49.839700'), location_lng=Decimal('24.029700'),
            country='Україна', city='Львів', type=self.place_type,
        )

    # --- помічники ------------------------------------------------------------

    def as_user(self, user):
        self.client.force_authenticate(user)

    def as_guest(self):
        self.client.force_authenticate(None)

    def create_table(self, borsches=None, blind=False, title='', user=None):
        self.as_user(user or self.host)
        payload = {
            'place': str(self.place.id),
            'borsches': borsches or [{'id': str(self.red.id)}],
            'blind': blind,
            'title': title,
        }
        response = self.client.post('/api/tables/', payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.as_guest()
        return response.data['code'], response

    def three_borsch_table(self, blind=False):
        code, _ = self.create_table(
            borsches=[{'id': str(b.id)} for b in (self.red, self.green, self.white)],
            blind=blind,
        )
        return code

    def rate(self, code, position=1, token=None, name=None, user=None, **score):
        if user is not None:
            self.as_user(user)
        else:
            self.as_guest()
        body = {'position': position, **scores(**score)}
        if name is not None:
            body['guest_name'] = name
        headers = {'HTTP_X_TABLE_GUEST_TOKEN': token} if token else {}
        return self.client.post(f'/api/tables/{code}/reviews/', body, format='json', **headers)

    def close(self, code, user=None):
        self.as_user(user or self.host)
        response = self.client.post(f'/api/tables/{code}/close/')
        self.as_guest()
        return response

    def detail(self, code, user=None, token=None):
        if user is not None:
            self.as_user(user)
        else:
            self.as_guest()
        headers = {'HTTP_X_TABLE_GUEST_TOKEN': token} if token else {}
        return self.client.get(f'/api/tables/{code}/', **headers)

    def table(self, code):
        return Table.objects.get(code=code)


# =============================================================================
# Коди
# =============================================================================

class TableCodeTests(TestCase):
    def test_codes_use_only_the_unambiguous_alphabet(self):
        for char in '0O1IL':
            self.assertNotIn(char, CODE_ALPHABET)
        for _ in range(300):
            code = generate_table_code()
            self.assertEqual(len(code), 6)
            self.assertTrue(set(code) <= set(CODE_ALPHABET), code)

    def test_normalize_accepts_lowercase_and_spaces_rejects_garbage(self):
        self.assertEqual(normalize_code(' k7m2qx '), 'K7M2QX')
        for bad in ('', 'K7M2Q', 'K7M2QX0', 'O7M2QX', 'K7M2QXAAA', 'K7M-2QX', None):
            with self.subTest(bad=bad):
                self.assertIsNone(normalize_code(bad))

    def test_a_taken_code_is_skipped(self):
        place_type = PlaceType.objects.create(code='C', label='Кафе')
        place = Place.objects.create(
            name='Заклад', address='a', location_lat=1, location_lng=1,
            country='Україна', city='Київ', type=place_type,
        )
        Table.objects.create(place=place, code='AAAAAA')
        picks = iter('AAAAAA' + 'BBBBBB')
        with mock.patch('core.tables.secrets.choice', side_effect=lambda alphabet: next(picks)):
            self.assertEqual(generate_table_code(), 'BBBBBB')

    def test_new_table_gets_a_code_automatically(self):
        place_type = PlaceType.objects.create(code='C', label='Кафе')
        place = Place.objects.create(
            name='Заклад', address='a', location_lat=1, location_lng=1,
            country='Україна', city='Київ', type=place_type,
        )
        table = Table.objects.create(place=place)
        self.assertEqual(normalize_code(table.code), table.code)


class GuestNameTests(TestCase):
    def test_cleaning(self):
        self.assertEqual(clean_guest_name('  Оля ​  К. ')[0], 'Оля К.')
        self.assertEqual(clean_guest_name('Оля\nКовальчук')[0], 'Оля Ковальчук')

    def test_rejections(self):
        for bad in ('', '   ', '​', 'я' * 41, 'Оля https://spam.example', 'www.spam.ua'):
            with self.subTest(bad=bad):
                name, problem = clean_guest_name(bad)
                self.assertIsNone(name)
                self.assertTrue(problem)
                self.assertNotIn('—', problem)  # без довгого тире


# =============================================================================
# Створення
# =============================================================================

class CreateTableTests(TableFixtures):
    def test_anonymous_cannot_create(self):
        response = self.client.post('/api/tables/', {
            'place': str(self.place.id), 'borsches': [{'id': str(self.red.id)}],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(Table.objects.exists())

    def test_create_returns_code_share_url_and_ordered_borsches(self):
        code, response = self.create_table(
            borsches=[{'id': str(self.white.id)}, {'id': str(self.red.id)}],
            title='  День   борщу​ у Львові ',
        )
        data = response.data
        self.assertEqual(len(code), 6)
        self.assertEqual(data['share_url'], f'https://map.navernyborshchu.com/t/{code}')
        self.assertEqual(data['status'], 'open')
        self.assertTrue(data['is_host'])
        self.assertEqual(data['title'], 'День борщу у Львові')
        self.assertEqual(data['host_name'], 'Андрій')
        self.assertEqual([b['position'] for b in data['borsches']], [1, 2])
        self.assertEqual([b['borsch']['name'] for b in data['borsches']], ['Білий', 'Червоний'])
        table = self.table(code)
        self.assertEqual(table.host, self.host)
        self.assertEqual(
            list(table.entries.order_by('position').values_list('borsch_id', flat=True)),
            [self.white.id, self.red.id],
        )

    def test_inline_new_borsch_with_facts(self):
        code, response = self.create_table(borsches=[{
            'name': 'Борщ з чорносливом', 'type_meat': 'pork',
            'price_uah': '210', 'weight_grams': 400,
        }])
        created = Borsch.objects.get(name='Борщ з чорносливом')
        self.assertEqual(created.place, self.place)
        self.assertEqual(created.price_uah, Decimal('210.00'))
        self.assertEqual(created.weight_grams, 400)
        self.assertIsNotNone(created.price_confirmed_at)
        self.assertIsNotNone(created.weight_confirmed_at)
        self.assertEqual(response.data['borsches'][0]['borsch']['id'], str(created.id))

    def test_inline_new_borsch_without_facts_keeps_zero_unknown(self):
        self.create_table(borsches=[{'name': 'Борщ дня'}])
        created = Borsch.objects.get(name='Борщ дня')
        self.assertEqual(created.price_uah, 0)
        self.assertEqual(created.weight_grams, 0)
        self.assertIsNone(created.price_confirmed_at)
        self.assertEqual(created.type_meat, 'other')

    def test_inline_name_that_already_exists_reuses_the_borsch(self):
        before = Borsch.objects.count()
        code, _ = self.create_table(borsches=[{'name': '  зелений ', 'price_uah': '150'}])
        self.assertEqual(Borsch.objects.count(), before)
        self.assertEqual(self.table(code).entries.get().borsch, self.green)
        self.green.refresh_from_db()
        self.assertEqual(self.green.price_uah, Decimal('150.00'))  # ціна вписалась як факт
        self.assertIsNotNone(self.green.price_confirmed_at)

    def test_host_facts_for_existing_borsch_go_through_fact_logic(self):
        Borsch.objects.filter(pk=self.red.pk).update(price_confirmed_at=None, weight_confirmed_at=None)
        self.create_table(borsches=[{'id': str(self.red.id), 'price_uah': '190', 'weight_grams': 380}])
        self.red.refresh_from_db()
        self.assertEqual(self.red.price_uah, Decimal('190.00'))
        self.assertEqual(self.red.weight_grams, 380)
        self.assertIsNotNone(self.red.price_confirmed_at)
        self.assertIsNotNone(self.red.weight_confirmed_at)

    def test_validation_errors(self):
        self.as_user(self.host)
        cases = {
            'borsch from another place': [{'id': str(self.foreign.id)}],
            'empty': [],
            'duplicate id': [{'id': str(self.red.id)}, {'id': str(self.red.id)}],
            'id and name': [{'id': str(self.red.id), 'name': 'x'}],
            'neither': [{'price_uah': '100'}],
            'blank name': [{'name': '   '}],
            'zero price': [{'id': str(self.red.id), 'price_uah': '0'}],
            'too many': [{'name': f'Борщ {i}'} for i in range(11)],
            'type_meat on existing': [{'id': str(self.red.id), 'type_meat': 'beef'}],
            'name duplicates an id': [{'id': str(self.green.id)}, {'name': 'Зелений'}],
        }
        for label, borsches in cases.items():
            with self.subTest(label):
                response = self.client.post('/api/tables/', {
                    'place': str(self.place.id), 'borsches': borsches,
                }, format='json')
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        response = self.client.post('/api/tables/', {
            'place': '00000000-0000-0000-0000-000000000000', 'borsches': [{'name': 'x'}],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Table.objects.exists())
        self.assertFalse(Borsch.objects.filter(name__startswith='Борщ ').exists())

    def test_create_is_throttled_per_account(self):
        with mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'table_create': '2/day'}):
            self.create_table()
            self.create_table()
            self.as_user(self.host)
            response = self.client.post('/api/tables/', {
                'place': str(self.place.id), 'borsches': [{'id': str(self.red.id)}],
            }, format='json')
            self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
            # інший ведучий не постраждав
            self.create_table(user=self.alice)


# =============================================================================
# Перегляд і наосліп
# =============================================================================

class TableDetailTests(TableFixtures):
    def test_public_detail_by_code_case_insensitive(self):
        code, _ = self.create_table()
        response = self.detail(code.lower())
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.data
        self.assertEqual(data['code'], code)
        self.assertFalse(data['is_host'])
        self.assertFalse(data['names_hidden'])
        self.assertEqual(data['borsches'][0]['borsch']['name'], 'Червоний')
        self.assertEqual(data['borsches'][0]['borsch']['price_uah'], '185.00')
        self.assertEqual(data['place']['name'], 'Ватра')
        self.assertIsNone(data['me'])

    def test_unknown_or_malformed_code_is_404(self):
        self.assertEqual(self.detail('ZZZZZZ').status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.detail('0OIL1x').status_code, status.HTTP_404_NOT_FOUND)

    def test_blind_open_table_hides_names_ids_and_photos_from_guests(self):
        code = self.three_borsch_table(blind=True)
        for viewer in (None, self.alice):
            with self.subTest(viewer=viewer):
                response = self.detail(code, user=viewer)
                data = response.data
                self.assertTrue(data['names_hidden'])
                self.assertEqual([b['position'] for b in data['borsches']], [1, 2, 3])
                self.assertTrue(all(b['borsch'] is None for b in data['borsches']))
                body = response.content.decode()
                for borsch in (self.red, self.green, self.white):
                    self.assertNotIn(str(borsch.id), body)
                    self.assertNotIn(borsch.name, body)
                self.assertNotIn('/media/red.jpg', body)

    def test_blind_open_table_shows_everything_to_the_host_and_staff(self):
        code = self.three_borsch_table(blind=True)
        for viewer in (self.host, self.staff):
            with self.subTest(viewer=viewer.username):
                data = self.detail(code, user=viewer).data
                self.assertFalse(data['names_hidden'])
                self.assertEqual(
                    [b['borsch']['name'] for b in data['borsches']],
                    ['Червоний', 'Зелений', 'Білий'],
                )

    def test_blind_names_are_revealed_after_close(self):
        code = self.three_borsch_table(blind=True)
        self.close(code)
        data = self.detail(code).data
        self.assertFalse(data['names_hidden'])
        self.assertEqual(data['borsches'][1]['borsch']['name'], 'Зелений')

    def test_progress_counts_for_all_rater_names_for_host_only(self):
        code = self.three_borsch_table()
        self.rate(code, 1, user=self.alice)
        self.rate(code, 2, user=self.alice)
        self.rate(code, 3, user=self.alice)
        olya = self.rate(code, 1, name='Оля').data['guest_token']
        self.rate(code, 2, token=olya)

        public = self.detail(code, user=self.bob)
        data = public.data
        self.assertEqual([b['rated_count'] for b in data['borsches']], [2, 2, 1])
        self.assertEqual(data['progress']['raters_total'], 2)
        self.assertEqual(data['progress']['raters_complete'], 1)
        self.assertEqual(data['progress']['guests_total'], 1)
        self.assertEqual(data['progress']['guest_limit'], 40)
        self.assertNotIn('raters', data['borsches'][0])
        self.assertNotIn('Оля', public.content.decode())
        self.assertNotIn('Аліса', public.content.decode())

        host_view = self.detail(code, user=self.host).data
        self.assertEqual(
            host_view['borsches'][0]['raters'],
            [{'name': 'Аліса', 'guest': False}, {'name': 'Оля', 'guest': True}],
        )
        # пошта ніде не просвічує, навіть ведучому
        self.assertNotIn('@', str(host_view['borsches']))

    def test_me_section_for_guest_token_and_for_user(self):
        code = self.three_borsch_table(blind=True)
        token = self.rate(code, 2, name='Оля', rating_salt=3).data['guest_token']

        me = self.detail(code, token=token).data['me']
        self.assertEqual(me['kind'], 'guest')
        self.assertEqual(me['name'], 'Оля')
        self.assertEqual(me['rated_positions'], [2])
        self.assertEqual(me['reviews'][0]['position'], 2)
        self.assertEqual(me['reviews'][0]['rating_salt'], '3.0')

        self.rate(code, 1, user=self.alice)
        me = self.detail(code, user=self.alice).data['me']
        self.assertEqual(me['kind'], 'user')
        self.assertEqual(me['name'], 'Аліса')
        self.assertEqual(me['rated_positions'], [1])

    def test_host_lists_own_tables(self):
        code, _ = self.create_table()
        self.create_table(user=self.alice)
        self.rate(code, 1, user=self.bob)
        self.as_user(self.host)
        response = self.client.get('/api/tables/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        row = response.data['results'][0]
        self.assertEqual(row['code'], code)
        self.assertEqual(row['borsch_count'], 1)
        self.assertEqual(row['review_count'], 1)
        self.as_guest()
        self.assertEqual(self.client.get('/api/tables/').status_code, status.HTTP_401_UNAUTHORIZED)


# =============================================================================
# Оцінки за столом
# =============================================================================

class TableReviewTests(TableFixtures):
    def test_signed_in_user_rates_once_per_borsch_and_can_update(self):
        code = self.three_borsch_table()
        first = self.rate(code, 1, user=self.alice, overall_rating=6)
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertTrue(first.data['created'])
        self.assertIsNone(first.data['guest_token'])
        second = self.rate(code, 1, user=self.alice, overall_rating=9)
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertFalse(second.data['created'])
        reviews = Review.objects.filter(table__code=code, user=self.alice)
        self.assertEqual(reviews.count(), 1)
        self.assertEqual(reviews.get().overall_rating, Decimal('9.0'))
        self.assertEqual(second.data['rated_positions'], [1])

    def test_guest_needs_a_name(self):
        code = self.three_borsch_table()
        response = self.rate(code, 1)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data['code'], 'guest_name')
        self.assertFalse(Review.objects.exists())

    def test_guest_gets_a_token_stored_only_as_a_hash(self):
        code = self.three_borsch_table()
        response = self.rate(code, 1, name='Оля')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        token = response.data['guest_token']
        self.assertTrue(token)
        review = Review.objects.get()
        self.assertIsNone(review.user)
        self.assertEqual(review.guest_name, 'Оля')
        self.assertEqual(
            review.temp_user_id,
            'table_guest:' + hashlib.sha256(token.encode()).hexdigest(),
        )
        self.assertNotIn(token, review.temp_user_id)
        self.assertEqual(response.data['review']['guest_name'], 'Оля')

    def test_guest_with_token_rates_the_rest_and_updates_without_repeating_the_name(self):
        code = self.three_borsch_table()
        token = self.rate(code, 1, name='Оля').data['guest_token']
        second = self.rate(code, 2, token=token)
        self.assertEqual(second.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.data['review']['guest_name'], 'Оля')
        self.assertEqual(second.data['guest_token'], token)
        again = self.rate(code, 2, token=token, overall_rating=3)
        self.assertEqual(again.status_code, status.HTTP_200_OK)
        self.assertEqual(again.data['rated_positions'], [1, 2])
        self.assertEqual(Review.objects.filter(temp_user_id=guest_key(token)).count(), 2)

    def test_token_also_accepted_in_the_body(self):
        code = self.three_borsch_table()
        token = self.rate(code, 1, name='Оля').data['guest_token']
        self.as_guest()
        response = self.client.post(f'/api/tables/{code}/reviews/', {
            'position': 1, 'guest_token': token, **scores(5),
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(Review.objects.count(), 1)

    def test_two_guests_are_two_people(self):
        code = self.three_borsch_table()
        self.rate(code, 1, name='Оля')
        self.rate(code, 1, name='Оля')  # ще одна Оля без токена: окрема людина
        self.assertEqual(Review.objects.filter(table__code=code).count(), 2)

    def test_known_guest_can_rename(self):
        code = self.three_borsch_table()
        token = self.rate(code, 1, name='Оля').data['guest_token']
        self.rate(code, 2, token=token)
        self.rate(code, 3, token=token, name='Ольга')
        self.assertEqual(
            set(Review.objects.filter(temp_user_id=guest_key(token)).values_list('guest_name', flat=True)),
            {'Ольга'},
        )

    def test_signed_in_user_guest_fields_are_ignored(self):
        code = self.three_borsch_table()
        self.as_user(self.alice)
        response = self.client.post(f'/api/tables/{code}/reviews/', {
            'position': 1, 'guest_name': 'Хтось', 'guest_token': 'x' * 32, **scores(),
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        review = Review.objects.get()
        self.assertEqual(review.user, self.alice)
        self.assertEqual(review.temp_user_id, '')
        self.assertIsNone(review.guest_name)

    def test_bad_token_unknown_position_and_bad_scores(self):
        code = self.three_borsch_table()
        bad_token = self.rate(code, 1, token='short', name='Оля')
        self.assertEqual(bad_token.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(bad_token.data['code'], 'bad_guest_token')

        unknown = self.rate(code, 4, name='Оля')
        self.assertEqual(unknown.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(unknown.data['code'], 'unknown_position')

        for bad in ({'rating_salt': 11}, {'overall_rating': -1}, {'rating_meat': '7.25'}):
            with self.subTest(bad=bad):
                response = self.rate(code, 1, name='Оля', **bad)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

        self.as_guest()
        missing = self.client.post(f'/api/tables/{code}/reviews/', {
            'position': 1, 'guest_name': 'Оля', 'rating_salt': 5,
        }, format='json')
        self.assertEqual(missing.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Review.objects.exists())

    def test_closed_table_takes_no_ratings(self):
        code = self.three_borsch_table()
        token = self.rate(code, 1, name='Оля').data['guest_token']
        self.close(code)
        for response in (self.rate(code, 2, token=token), self.rate(code, 1, user=self.alice)):
            self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
            self.assertEqual(response.data['code'], 'table_closed')
        self.assertEqual(Review.objects.count(), 1)

    def test_blind_rating_response_does_not_leak_the_borsch(self):
        code = self.three_borsch_table(blind=True)
        response = self.rate(code, 2, name='Оля')
        body = response.content.decode()
        self.assertNotIn(str(self.green.id), body)
        self.assertNotIn('Зелений', body)
        self.assertEqual(response.data['review']['position'], 2)
        self.assertFalse(response.data['review']['counts_publicly'])

    def test_guest_limit_per_table(self):
        code = self.three_borsch_table()
        with mock.patch('core.tables.GUEST_LIMIT', 2):
            first = self.rate(code, 1, name='Гість 1').data['guest_token']
            self.rate(code, 1, name='Гість 2')
            third = self.rate(code, 1, name='Гість 3')
            self.assertEqual(third.status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(third.data['code'], 'guest_limit')
            # той, хто вже за столом, оцінює далі
            self.assertEqual(self.rate(code, 2, token=first).status_code, status.HTTP_201_CREATED)
            # людина з акаунтом ліміту гостей не підлягає
            self.assertEqual(self.rate(code, 1, user=self.alice).status_code, status.HTTP_201_CREATED)

    def test_default_guest_limit_is_forty(self):
        from core import tables
        self.assertEqual(tables.GUEST_LIMIT, 40)

    def test_new_guests_from_one_address_are_throttled(self):
        code = self.three_borsch_table()
        with mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'table_guest_join_ip': '2/hour'}):
            token = self.rate(code, 1, name='Гість 1').data['guest_token']
            self.rate(code, 1, name='Гість 2')
            third = self.rate(code, 1, name='Гість 3')
            self.assertEqual(third.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
            self.assertEqual(self.rate(code, 2, token=token).status_code, status.HTTP_201_CREATED)
        self.assertEqual(Review.objects.filter(guest_name='Гість 3').count(), 0)

    def test_all_table_ratings_from_one_address_are_throttled(self):
        code = self.three_borsch_table()
        with mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'table_review_ip': '3/hour'}):
            self.rate(code, 1, user=self.alice)
            self.rate(code, 2, user=self.alice)
            self.rate(code, 1, user=self.bob)
            response = self.rate(code, 2, user=self.bob)
            self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_one_person_is_throttled_without_blocking_the_table(self):
        code = self.three_borsch_table()
        with mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'table_review_actor': '2/hour'}):
            self.rate(code, 1, user=self.alice)
            self.rate(code, 2, user=self.alice)
            self.assertEqual(self.rate(code, 3, user=self.alice).status_code, status.HTTP_429_TOO_MANY_REQUESTS)
            self.assertEqual(self.rate(code, 1, user=self.bob).status_code, status.HTTP_201_CREATED)
            # Перший запит гостя ще без токена: його рахує ліміт нових гостей
            # з адреси (table_guest_join_ip), а цей ліміт рахує з токеном.
            token = self.rate(code, 1, name='Оля').data['guest_token']
            self.rate(code, 2, token=token)
            self.rate(code, 3, token=token)
            self.assertEqual(self.rate(code, 1, token=token).status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_guests_at_a_table_have_their_own_anonymous_limit(self):
        """QR показали, 30-40 людей з одного Wi-Fi відкрили стіл за хвилину."""
        code = self.three_borsch_table()
        with mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'anon': '2/min', 'table_anon': '100/min'}):
            for _ in range(5):
                self.assertEqual(self.detail(code).status_code, status.HTTP_200_OK)
        cache.clear()
        with mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'table_anon': '2/min'}):
            self.detail(code)
            self.detail(code)
            self.assertEqual(self.detail(code).status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    def test_the_usual_review_ip_limit_does_not_apply_at_a_table(self):
        """14 людей в одному Wi-Fi: звичайні 10 оцінок на годину з IP тут замало."""
        code = self.three_borsch_table()
        for index in range(12):
            response = self.rate(code, 1, name=f'Гість {index}')
            self.assertEqual(response.status_code, status.HTTP_201_CREATED, index)


# =============================================================================
# Закриття і підсумок
# =============================================================================

class CloseAndResultsTests(TableFixtures):
    def test_only_host_or_staff_can_close(self):
        code = self.three_borsch_table()
        self.as_guest()
        self.assertEqual(self.client.post(f'/api/tables/{code}/close/').status_code, status.HTTP_401_UNAUTHORIZED)
        refused = self.close(code, user=self.alice)
        self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(refused.data['code'], 'not_host')
        self.assertTrue(self.table(code).is_open)

        closed = self.close(code)
        self.assertEqual(closed.status_code, status.HTTP_200_OK)
        self.assertEqual(closed.data['status'], 'closed')
        self.assertIsNotNone(closed.data['closed_at'])
        closed_at = self.table(code).closed_at

        again = self.close(code)
        self.assertEqual(again.status_code, status.HTTP_200_OK)
        self.assertEqual(self.table(code).closed_at, closed_at)

        other = self.three_borsch_table()
        self.assertEqual(self.close(other, user=self.staff).status_code, status.HTTP_200_OK)

    def test_results_wait_for_close_except_for_the_host(self):
        code = self.three_borsch_table()
        self.rate(code, 1, user=self.alice)
        self.as_guest()
        early = self.client.get(f'/api/tables/{code}/results/')
        self.assertEqual(early.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(early.data['code'], 'table_open')
        self.as_user(self.alice)
        self.assertEqual(self.client.get(f'/api/tables/{code}/results/').status_code, status.HTTP_403_FORBIDDEN)
        self.as_user(self.host)
        self.assertEqual(self.client.get(f'/api/tables/{code}/results/').status_code, status.HTTP_200_OK)

    def test_results_averages_counts_and_most_divisive_criterion(self):
        code = self.three_borsch_table(blind=True)
        # Червоний (№1): сіль ділить стіл (2 проти 10), решта одностайно.
        self.rate(code, 1, user=self.alice, rating_salt=2, rating_meat=8, overall_rating=7)
        self.rate(code, 1, user=self.bob, rating_salt=10, rating_meat=6, overall_rating=8)
        token = self.rate(code, 1, name='Оля', rating_salt=6, rating_meat=7, overall_rating=9).data['guest_token']
        # Зелений (№2): одна оцінка, суперечок нема.
        self.rate(code, 2, token=token, overall_rating=5)
        # Білий (№3): ніхто не оцінив.
        self.close(code)

        self.as_guest()
        response = self.client.get(f'/api/tables/{code}/results/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.data
        self.assertEqual(data['raters_total'], 3)
        self.assertFalse(data['names_hidden'])
        self.assertEqual(data['overall_average'], 7.3)  # (7 + 8 + 9 + 5) / 4 = 7.25

        red, green, white = data['borsches']
        self.assertEqual(red['borsch']['name'], 'Червоний')  # назви відкриті після закриття
        self.assertEqual(red['rater_count'], 3)
        self.assertEqual(red['averages']['rating_salt'], 6.0)
        self.assertEqual(red['averages']['rating_meat'], 7.0)
        self.assertEqual(red['averages']['overall_rating'], 8.0)
        self.assertEqual(red['most_divisive']['criterion'], 'rating_salt')
        self.assertEqual(red['most_divisive']['stddev'], 3.27)

        self.assertEqual(green['rater_count'], 1)
        self.assertIsNone(green['most_divisive'])
        self.assertEqual(white['rater_count'], 0)
        self.assertIsNone(white['averages']['overall_rating'])

        self.assertEqual(data['most_divisive'], {'position': 1, 'criterion': 'rating_salt', 'stddev': 3.27})

    def test_unanimous_table_has_no_divisive_criterion(self):
        code = self.three_borsch_table()
        self.rate(code, 1, user=self.alice)
        self.rate(code, 1, user=self.bob)
        self.close(code)
        data = self.client.get(f'/api/tables/{code}/results/').data
        self.assertIsNone(data['borsches'][0]['most_divisive'])
        self.assertIsNone(data['most_divisive'])


# =============================================================================
# Публічний рейтинг борщу
# =============================================================================

class PublicRatingTests(TableFixtures):
    def stored(self, borsch):
        borsch.refresh_from_db()
        return borsch.overall_rating

    def public_card(self, borsch):
        self.as_guest()
        return self.client.get(f'/api/borsches/{borsch.id}/').data

    def test_signed_in_rating_at_an_open_table_counts_at_once(self):
        code = self.three_borsch_table()
        self.rate(code, 1, user=self.alice, overall_rating=6)
        self.assertEqual(self.stored(self.red), Decimal('6.0'))
        card = self.public_card(self.red)
        self.assertEqual(card['rating_count'], 1)
        self.assertEqual(len(card['ratings']), 1)

    def test_guest_rating_counts_only_after_close(self):
        Review.objects.create(borsch=self.red, message='', **scores(4))
        code = self.three_borsch_table()
        self.rate(code, 1, name='Оля', overall_rating=10)

        self.assertEqual(self.stored(self.red), Decimal('4.0'))
        card = self.public_card(self.red)
        self.assertEqual(card['rating_count'], 1)
        self.assertEqual([r['overall_rating'] for r in card['ratings']], [Decimal('4.0')])
        self.assertEqual(card['rating_sum'], Decimal('4.0'))

        self.close(code)
        self.assertEqual(self.stored(self.red), Decimal('7.0'))
        card = self.public_card(self.red)
        self.assertEqual(card['rating_count'], 2)
        self.assertEqual(card['rating_sum'], Decimal('14.0'))

    def test_blind_open_table_counts_nothing_and_hides_from_my_reviews(self):
        code = self.three_borsch_table(blind=True)
        self.rate(code, 2, user=self.alice, overall_rating=9)
        self.assertEqual(self.stored(self.green), Decimal('0.0'))

        self.as_user(self.alice)
        mine = self.client.get('/api/reviews/', {'mine': 'true'})
        self.assertEqual(mine.data['count'], 0)
        self.assertNotIn('Зелений', mine.content.decode())
        review = Review.objects.get(user=self.alice)
        self.assertEqual(self.client.get(f'/api/reviews/{review.id}/').status_code, status.HTTP_404_NOT_FOUND)

        self.close(code)
        self.assertEqual(self.stored(self.green), Decimal('9.0'))
        self.as_user(self.alice)
        mine = self.client.get('/api/reviews/', {'mine': 'true'})
        self.assertEqual(mine.data['count'], 1)
        self.assertEqual(mine.data['results'][0]['borsch_name'], 'Зелений')

    def test_public_review_list_hides_open_guest_reviews_then_shows_them(self):
        code = self.three_borsch_table()
        self.rate(code, 1, name='Оля')
        self.rate(code, 1, user=self.alice)
        self.as_guest()
        listed = self.client.get('/api/reviews/', {'borsch_id': str(self.red.id)}).data
        self.assertEqual(listed['count'], 1)
        self.assertEqual(listed['results'][0]['author_username'], 'Аліса')   # ім'я з профілю, не нік (NAV-217)

        self.close(code)
        listed = self.client.get('/api/reviews/', {'borsch_id': str(self.red.id)}).data
        self.assertEqual(listed['count'], 2)
        guest_row = [r for r in listed['results'] if r['guest_name']][0]
        self.assertEqual(guest_row['guest_name'], 'Оля')
        self.assertTrue(guest_row['temp_user_id'].startswith('table_guest:'))

    def test_closing_through_the_model_also_recalculates(self):
        """Адмінка закриває стіл через save(), не через API."""
        code = self.three_borsch_table()
        self.rate(code, 1, name='Оля', overall_rating=10)
        table = self.table(code)
        table.status = Table.STATUS_CLOSED
        table.save()
        self.assertEqual(self.stored(self.red), Decimal('10.0'))

    def test_deleting_a_table_removes_its_reviews_and_recalculates(self):
        code = self.three_borsch_table()
        self.rate(code, 1, user=self.alice, overall_rating=2)
        self.assertEqual(self.stored(self.red), Decimal('2.0'))
        self.table(code).delete()
        self.assertFalse(Review.objects.exists())
        self.assertFalse(TableBorsch.objects.exists())
        self.assertEqual(self.stored(self.red), Decimal('0.0'))

    def test_deleting_a_borsch_on_a_table_does_not_explode(self):
        code = self.three_borsch_table()
        self.rate(code, 1, user=self.alice)
        self.red.delete()
        data = self.detail(code).data
        self.assertEqual([b['position'] for b in data['borsches']], [2, 3])

    def test_recalculate_command_agrees(self):
        code = self.three_borsch_table()
        self.rate(code, 1, name='Оля', overall_rating=10)
        self.rate(code, 1, user=self.alice, overall_rating=4)
        out = StringIO()
        call_command('recalculate_borsch_ratings', stdout=out)
        self.assertIn('fixed 0', out.getvalue())
        self.assertEqual(self.stored(self.red), Decimal('4.0'))
