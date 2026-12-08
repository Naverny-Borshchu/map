"""
«Оцінювання 3.0» (NAV-216): схема 3, перетворення на rating_*, середні без
null, профіль Борщу, Стіл і міграція 0013.
"""

from decimal import Decimal
from io import StringIO

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TransactionTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from core.models import Borsch, Place, PlaceType, Review, Table, TableBorsch
from core.scheme3 import compute_profile, empty_profile, to_legacy_ratings

D = Decimal
OLD_SCORES = dict(
    rating_salt=8, rating_meat=8, rating_beet=8, rating_density=8,
    rating_aftertaste=8, rating_serving=8, overall_rating=8,
)
FULL_V3 = dict(
    scheme=3, meat_amount=3, meat_taste=5, beet_amount=2, beet_flavor=4,
    density=7, salt=5, sides=['pampushky', 'sour_cream'], serving_taste=4,
    aftertaste=3, overall_rating=9,
)


# =============================================================================
# Таблиця «Як це стає рейтингом»
# =============================================================================

class ConversionTableTests(SimpleTestCase):
    def test_meat(self):
        self.assertEqual(to_legacy_ratings({'meat_amount': 1})['rating_meat'], D('4.0'))
        self.assertEqual(to_legacy_ratings({'meat_amount': 2})['rating_meat'], D('7.0'))
        self.assertEqual(to_legacy_ratings({'meat_amount': 3})['rating_meat'], D('10.0'))
        for taste, score in ((1, 2), (2, 4), (3, 6), (4, 8), (5, 10)):
            self.assertEqual(to_legacy_ratings({'meat_taste': taste})['rating_meat'], D(score))
        self.assertEqual(to_legacy_ratings({'meat_amount': 2, 'meat_taste': 4})['rating_meat'], D('7.5'))
        self.assertEqual(to_legacy_ratings({'meat_amount': 1, 'meat_taste': 1})['rating_meat'], D('3.0'))

    def test_no_meat_leaves_the_field_empty(self):
        self.assertIsNone(to_legacy_ratings({'meat_amount': 0})['rating_meat'])

    def test_beet(self):
        for amount, score in ((1, 3), (2, 6), (3, 10)):
            self.assertEqual(to_legacy_ratings({'beet_amount': amount})['rating_beet'], D(score))
        for flavor, score in ((1, 2), (2, 4), (3, 6), (4, 8), (5, 10)):
            self.assertEqual(to_legacy_ratings({'beet_flavor': flavor})['rating_beet'], D(score))
        self.assertEqual(to_legacy_ratings({'beet_amount': 3, 'beet_flavor': 5})['rating_beet'], D('10.0'))
        self.assertEqual(to_legacy_ratings({'beet_amount': 1, 'beet_flavor': 4})['rating_beet'], D('5.5'))

    def test_scales_and_tastes(self):
        result = to_legacy_ratings({'density': 9, 'salt': 5, 'serving_taste': 1, 'aftertaste': 5})
        self.assertEqual(result['rating_density'], D('9'))
        self.assertEqual(result['rating_salt'], D('5'))
        self.assertEqual(result['rating_serving'], D('2'))
        self.assertEqual(result['rating_aftertaste'], D('10'))

    def test_salt_1_to_9_maps_onto_the_old_1_to_10(self):
        for salt in range(1, 9):
            self.assertEqual(to_legacy_ratings({'salt': salt})['rating_salt'], D(salt))
        self.assertEqual(to_legacy_ratings({'salt': 9})['rating_salt'], D('10'))

    def test_skipped_components_are_null(self):
        self.assertEqual(set(to_legacy_ratings({}).values()), {None})


# =============================================================================
# POST / PATCH /api/reviews/
# =============================================================================

class Base(APITestCase):
    def setUp(self):
        cache.clear()
        self.place_type = PlaceType.objects.create(code='V3', label='Кафе')
        self.place = Place.objects.create(
            name='Ватра', address='a', location_lat=D('49.84'), location_lng=D('24.03'),
            country='Україна', city='Львів', type=self.place_type,
        )
        self.borsch = Borsch.objects.create(place=self.place, name='Борщ', price_uah=0, weight_grams=0)
        self.user = User.objects.create_user(username='taster', password='x')
        self.other = User.objects.create_user(username='other', password='x')
        self.client.force_authenticate(self.user)

    def post(self, user=None, **body):
        if user is not None:
            self.client.force_authenticate(user)
        return self.client.post(reverse('review-list'), {'borsch': str(self.borsch.id), **body}, format='json')

    def stored(self):
        self.borsch.refresh_from_db()
        return self.borsch


class ReviewScheme3Tests(Base):
    def test_full_answers_store_raw_values_and_derive_the_old_fields(self):
        response = self.post(**FULL_V3, rating_salt=1, rating_meat=1)  # клієнтські rating_* ігноруються
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        review = Review.objects.get()
        self.assertEqual(review.scheme, 3)
        self.assertEqual((review.meat_amount, review.meat_taste, review.salt), (3, 5, 5))
        self.assertEqual(review.sides, ['sour_cream', 'pampushky'])  # сталий порядок
        self.assertEqual(review.rating_meat, D('10.0'))
        self.assertEqual(review.rating_beet, D('7.0'))   # (6 + 8) / 2
        self.assertEqual(review.rating_density, D('7.0'))
        self.assertEqual(review.rating_salt, D('5.0'))
        self.assertEqual(review.rating_serving, D('8.0'))
        self.assertEqual(review.rating_aftertaste, D('6.0'))
        self.assertEqual(review.overall_rating, D('9.0'))
        borsch = self.stored()
        self.assertEqual(borsch.rating_salt, D('5.0'))
        self.assertEqual(borsch.overall_rating, D('9.0'))

    def test_only_overall(self):
        response = self.post(scheme=3, overall_rating=6)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        review = Review.objects.get()
        for field in ('rating_salt', 'rating_meat', 'rating_beet', 'rating_density',
                      'rating_aftertaste', 'rating_serving'):
            self.assertIsNone(getattr(review, field))
        borsch = self.stored()
        self.assertEqual(borsch.overall_rating, D('6.0'))
        self.assertEqual(borsch.rating_salt, D('0.0'))  # нема даних = 0, як і раніше

    def test_no_meat(self):
        response = self.post(scheme=3, meat_amount=0, overall_rating=7)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertIsNone(Review.objects.get().rating_meat)
        bad = self.post(scheme=3, meat_amount=0, meat_taste=3, overall_rating=7)
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('meat_taste', bad.data)

    def test_nothing_on_the_side_is_an_empty_list(self):
        self.post(scheme=3, sides=[], overall_rating=7)
        self.assertEqual(Review.objects.get().sides, [])

    def test_every_side_code_is_accepted(self):
        codes = ['chili', 'horseradish', 'onion', 'greens', 'croutons', 'bread', 'salo', 'garlic',
                 'pampushky', 'sour_cream']
        response = self.post(scheme=3, sides=codes, overall_rating=7)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertEqual(Review.objects.get().sides, list(reversed(codes)))

    def test_salt_9_is_top_of_the_new_scale(self):
        self.post(scheme=3, salt=9, overall_rating=7)
        self.assertEqual(Review.objects.get().rating_salt, D('10.0'))

    def test_invalid_values(self):
        cases = [
            {'meat_amount': 4}, {'meat_amount': -1}, {'meat_taste': 0}, {'meat_taste': 6},
            {'beet_amount': 0}, {'beet_amount': 4}, {'beet_flavor': 6}, {'density': 0},
            {'density': 11}, {'salt': 0}, {'salt': 10}, {'serving_taste': 0}, {'aftertaste': 6},
            {'sides': ['ketchup']}, {'sides': 'sour_cream'}, {'overall_rating': 0},
            {'overall_rating': 11}, {'scheme': 4},
        ]
        for extra in cases:
            with self.subTest(extra=extra):
                cache.clear()  # ліміт 10 оцінок на годину з IP рахує і відмови
                body = {'scheme': 3, 'overall_rating': 7, **extra}
                self.assertEqual(self.post(**body).status_code, status.HTTP_400_BAD_REQUEST)
        cache.clear()
        response = self.post(scheme=3, salt=5)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('overall_rating', response.data)
        self.assertFalse(Review.objects.exists())

    def test_explicit_nulls_are_skips(self):
        response = self.post(scheme=3, overall_rating=7, salt=None, sides=None, meat_amount=None)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        review = Review.objects.get()
        self.assertIsNone(review.sides)
        self.assertIsNone(review.rating_salt)

    def test_read_serializer_shows_the_new_fields(self):
        self.post(**FULL_V3)
        row = self.client.get(reverse('review-list')).data['results'][0]
        self.assertEqual(row['scheme'], 3)
        self.assertEqual(row['meat_amount'], 3)
        self.assertEqual(row['sides'], ['sour_cream', 'pampushky'])


class ReviewScheme2UnchangedTests(Base):
    def test_old_body_works_as_before(self):
        response = self.post(**OLD_SCORES, message='')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        review = Review.objects.get()
        self.assertEqual(review.scheme, 2)
        self.assertEqual(review.rating_salt, D('8.0'))
        self.assertIsNone(review.meat_amount)

    def test_scheme_2_explicitly(self):
        self.assertEqual(self.post(scheme=2, **OLD_SCORES).status_code, status.HTTP_201_CREATED)

    def test_old_body_still_needs_all_seven(self):
        for field in ('rating_salt', 'rating_meat', 'rating_serving'):
            with self.subTest(field=field):
                body = dict(OLD_SCORES)
                body.pop(field)
                response = self.post(**body)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertIn(field, response.data)
        body = dict(OLD_SCORES, rating_beet=None)
        self.assertEqual(self.post(**body).status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(Review.objects.exists())

    def test_new_fields_without_scheme_3_are_refused(self):
        response = self.post(**OLD_SCORES, salt=5)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('scheme', response.data)

    def test_old_range_still_allows_zero(self):
        self.assertEqual(self.post(**dict(OLD_SCORES, overall_rating=0)).status_code, status.HTTP_201_CREATED)


class ReviewPatchTests(Base):
    def detail(self, review):
        return reverse('review-detail', kwargs={'pk': review.id})

    def test_patch_a_scheme_3_review_recomputes(self):
        self.post(**FULL_V3)
        review = Review.objects.get()
        response = self.client.patch(self.detail(review), {'meat_taste': 1, 'rating_meat': 10}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        review.refresh_from_db()
        self.assertEqual(review.meat_taste, 1)
        self.assertEqual(review.rating_meat, D('6.0'))   # (10 + 2) / 2, клієнтське 10 проігноровано
        self.assertEqual(review.salt, 5)                  # решта відповідей лишилась
        self.assertEqual(self.stored().rating_meat, D('6.0'))

    def test_patch_skipping_a_component(self):
        self.post(**FULL_V3)
        review = Review.objects.get()
        self.client.patch(self.detail(review), {'salt': None}, format='json')
        review.refresh_from_db()
        self.assertIsNone(review.rating_salt)

    def test_patch_meat_to_none_with_taste_left_is_400(self):
        self.post(**FULL_V3)
        review = Review.objects.get()
        response = self.client.patch(self.detail(review), {'meat_amount': 0}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        ok = self.client.patch(self.detail(review), {'meat_amount': 0, 'meat_taste': None}, format='json')
        self.assertEqual(ok.status_code, status.HTTP_200_OK)
        review.refresh_from_db()
        self.assertIsNone(review.rating_meat)

    def test_patch_a_scheme_2_review_as_before(self):
        self.post(**OLD_SCORES)
        review = Review.objects.get()
        response = self.client.patch(self.detail(review), {'rating_salt': 3}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        review.refresh_from_db()
        self.assertEqual((review.scheme, review.rating_salt), (2, D('3.0')))
        refused = self.client.patch(self.detail(review), {'rating_salt': None}, format='json')
        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST)

    def test_patch_converts_an_old_review_to_scheme_3(self):
        self.post(**OLD_SCORES)
        review = Review.objects.get()
        self.client.patch(self.detail(review), {'scheme': 3, 'salt': 4}, format='json')
        review.refresh_from_db()
        self.assertEqual(review.scheme, 3)
        self.assertEqual(review.rating_salt, D('4.0'))
        self.assertIsNone(review.rating_meat)

    def test_cannot_patch_someone_elses(self):
        self.post(**FULL_V3)
        review = Review.objects.get()
        self.client.force_authenticate(self.other)
        self.assertEqual(
            self.client.patch(self.detail(review), {'salt': 9}, format='json').status_code,
            status.HTTP_403_FORBIDDEN,
        )


# =============================================================================
# Середні без null
# =============================================================================

class NullableAveragesTests(Base):
    def test_skipped_fields_do_not_drag_the_average(self):
        Review.objects.create(borsch=self.borsch, message='', **OLD_SCORES)   # усе 8
        Review.objects.create(borsch=self.borsch, message='', scheme=3, meat_amount=0, overall_rating=4)
        borsch = self.stored()
        self.assertEqual(borsch.rating_salt, D('8.0'))   # не 4.0
        self.assertEqual(borsch.rating_meat, D('8.0'))   # «Нема» не топить
        self.assertEqual(borsch.overall_rating, D('6.0'))  # загальна по всіх
        card = self.client.get(reverse('borsch-detail', kwargs={'pk': self.borsch.id})).data
        self.assertEqual(card['rating_count'], 2)

    def test_recalculate_command_agrees(self):
        Review.objects.create(borsch=self.borsch, message='', scheme=3, salt=6, overall_rating=7)
        out = StringIO()
        call_command('recalculate_borsch_ratings', stdout=out)
        self.assertIn('fixed 0', out.getvalue())


# =============================================================================
# Профіль Борщу
# =============================================================================

class ProfileTests(Base):
    def profile(self, borsch=None):
        target = borsch or self.borsch
        return self.client.get(reverse('borsch-detail', kwargs={'pk': target.id})).data['profile']

    def test_empty_profile_shape(self):
        profile = self.profile()
        self.assertEqual(profile, empty_profile())
        self.assertEqual(profile['reviews'], 0)
        self.assertEqual(profile['meat_amount'], {'counts': [0, 0, 0, 0], 'n': 0})
        self.assertEqual(profile['beet_amount'], {'counts': [0, 0, 0], 'n': 0})
        self.assertEqual(profile['beet_flavor'], {'counts': [0, 0, 0, 0, 0], 'n': 0})
        self.assertEqual(profile['density'], {'mean': None, 'n': 0, 'legacy_n': 0})
        self.assertEqual(profile['salt'], {'mean': None, 'n': 0, 'legacy_n': 0, 'low': 0, 'high': 0})
        self.assertEqual(profile['sides']['n'], 0)
        self.assertEqual(profile['sides']['none'], 0)
        self.assertEqual(set(profile['sides']['counts']), {
            'sour_cream', 'pampushky', 'garlic', 'salo', 'bread',
            'croutons', 'greens', 'onion', 'horseradish', 'chili',
        })
        for field in ('meat_taste', 'aftertaste', 'serving_taste'):
            self.assertEqual(profile[field], {'mean': None, 'n': 0})
        row = self.client.get(reverse('borsch-list')).data['results'][0]
        self.assertIn('profile', row)

    def test_profile_from_new_reviews(self):
        self.post(**FULL_V3)
        self.post(user=self.other, scheme=3, meat_amount=0, beet_amount=3, beet_flavor=5, density=9,
                  salt=2, sides=[], serving_taste=2, aftertaste=5, overall_rating=6)
        profile = self.profile()
        self.assertEqual(profile['reviews'], 2)
        self.assertEqual(profile['meat_amount'], {'counts': [1, 0, 0, 1], 'n': 2})
        self.assertEqual(profile['beet_amount'], {'counts': [0, 1, 1], 'n': 2})
        self.assertEqual(profile['beet_flavor'], {'counts': [0, 0, 0, 1, 1], 'n': 2})
        self.assertEqual(profile['density'], {'mean': 8.0, 'n': 2, 'legacy_n': 0})
        self.assertEqual(profile['salt'], {'mean': 3.5, 'n': 2, 'legacy_n': 0, 'low': 1, 'high': 0})
        self.assertEqual(profile['sides']['n'], 2)
        self.assertEqual(profile['sides']['none'], 1)
        self.assertEqual(profile['sides']['counts']['pampushky'], 1)
        self.assertEqual(profile['sides']['counts']['salo'], 0)
        self.assertEqual(profile['meat_taste'], {'mean': 5.0, 'n': 1})
        self.assertEqual(profile['aftertaste'], {'mean': 4.0, 'n': 2})
        self.assertEqual(profile['serving_taste'], {'mean': 3.0, 'n': 2})

    def test_catalogue_density_and_salt_count_but_app_scheme_2_does_not(self):
        legacy = dict(OLD_SCORES, rating_density=9, rating_salt=8)
        Review.objects.create(borsch=self.borsch, message='', temp_user_id='legacy-import:1', **legacy)
        Review.objects.create(borsch=self.borsch, message='', temp_user_id='legacy-import:2',
                              **dict(OLD_SCORES, rating_density=3, rating_salt=2))
        # порожній рядок імпорту (усе 0) у профіль не йде
        Review.objects.create(borsch=self.borsch, message='', temp_user_id='legacy-import:99',
                              **{k: 0 for k in OLD_SCORES})
        # оцінка 2026 зі старої схеми (не каталог) у профіль не йде
        Review.objects.create(borsch=self.borsch, message='', temp_user_id='device-1',
                              **dict(OLD_SCORES, rating_density=10, rating_salt=10))
        self.post(scheme=3, density=6, salt=5, overall_rating=8)
        profile = self.profile()
        self.assertEqual(profile['reviews'], 1)
        self.assertEqual(profile['density'], {'mean': 6.0, 'n': 1, 'legacy_n': 2})   # (9 + 3 + 6) / 3
        self.assertEqual(profile['salt'], {'mean': 5.0, 'n': 1, 'legacy_n': 2, 'low': 1, 'high': 1})

    def test_catalogue_alone_gives_a_profile(self):
        Review.objects.create(borsch=self.borsch, message='', temp_user_id='legacy-import:7',
                              **dict(OLD_SCORES, rating_density=7, rating_salt=5))
        profile = self.profile()
        self.assertEqual(profile['reviews'], 0)
        self.assertEqual(profile['density'], {'mean': 7.0, 'n': 0, 'legacy_n': 1})
        self.assertEqual(profile['salt']['mean'], 5.0)

    def test_catalogue_salt_9_and_10_become_9_on_the_profile_scale(self):
        for index, salt in enumerate((10, 9, 8)):
            Review.objects.create(borsch=self.borsch, message='', temp_user_id=f'legacy-import:{index}',
                                  **dict(OLD_SCORES, rating_salt=salt))
        salt = self.profile()['salt']
        self.assertEqual(salt['mean'], 8.7)   # (9 + 9 + 8) / 3
        self.assertEqual((salt['legacy_n'], salt['high'], salt['low']), (3, 3, 0))

    def test_profile_follows_deletes(self):
        self.post(**FULL_V3)
        Review.objects.get().delete()
        self.assertEqual(self.profile(), empty_profile())

    def test_visibility_open_guest_and_blind_tables(self):
        table = Table.objects.create(place=self.place, host=self.other)
        TableBorsch.objects.create(table=table, borsch=self.borsch, position=1)
        Review.objects.create(borsch=self.borsch, table=table, temp_user_id='table_guest:x', guest_name='Оля',
                              message='', scheme=3, salt=9, overall_rating=8)
        self.assertEqual(self.profile()['reviews'], 0)
        table.status = Table.STATUS_CLOSED
        table.save()
        self.assertEqual(self.profile()['salt']['n'], 1)

        blind = Table.objects.create(place=self.place, host=self.other, blind=True)
        TableBorsch.objects.create(table=blind, borsch=self.borsch, position=1)
        Review.objects.create(borsch=self.borsch, table=blind, user=self.user, message='',
                              scheme=3, salt=1, overall_rating=3)
        self.assertEqual(self.profile()['salt']['n'], 1)

    def test_backfill_command_repairs_a_stale_profile(self):
        self.post(**FULL_V3)
        Borsch.objects.filter(pk=self.borsch.pk).update(profile=None)
        out = StringIO()
        call_command('recalculate_borsch_ratings', stdout=out)
        self.assertIn('fixed 1', out.getvalue())
        self.assertEqual(self.profile()['reviews'], 1)


# =============================================================================
# Стіл (дегустація)
# =============================================================================

class TableScheme3Tests(Base):
    def setUp(self):
        super().setUp()
        self.second = Borsch.objects.create(place=self.place, name='Зелений', price_uah=0, weight_grams=0)
        response = self.client.post('/api/tables/', {
            'place': str(self.place.id),
            'borsches': [{'id': str(self.borsch.id)}, {'id': str(self.second.id)}],
        }, format='json')
        self.code = response.data['code']
        self.client.force_authenticate(None)

    def rate(self, body, token=None, user=None):
        self.client.force_authenticate(user)
        headers = {'HTTP_X_TABLE_GUEST_TOKEN': token} if token else {}
        return self.client.post(f'/api/tables/{self.code}/reviews/', body, format='json', **headers)

    def test_guest_rates_with_scheme_3(self):
        response = self.rate({'position': 1, 'guest_name': 'Оля', **FULL_V3})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        review = Review.objects.get()
        self.assertEqual(review.scheme, 3)
        self.assertEqual(review.rating_meat, D('10.0'))
        self.assertEqual(response.data['review']['scheme'], 3)
        self.assertEqual(response.data['review']['sides'], ['sour_cream', 'pampushky'])
        # повторна оцінка замінює цілком: пропущене стає null
        token = response.data['guest_token']
        again = self.rate({'position': 1, 'scheme': 3, 'overall_rating': 5}, token=token)
        self.assertEqual(again.status_code, status.HTTP_200_OK)
        review.refresh_from_db()
        self.assertIsNone(review.meat_amount)
        self.assertIsNone(review.rating_meat)

    def test_old_table_body_still_works_and_needs_all_seven(self):
        old = {'position': 1, 'guest_name': 'Оля', **OLD_SCORES}
        self.assertEqual(self.rate(old).status_code, status.HTTP_201_CREATED)
        partial = {'position': 2, 'guest_name': 'Тарас', 'overall_rating': 7, 'rating_salt': 5}
        response = self.rate(partial)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('rating_meat', response.data)

    def test_scheme_2_rerating_clears_scheme_3_answers(self):
        first = self.rate({'position': 1, 'guest_name': 'Оля', **FULL_V3})
        token = first.data['guest_token']
        self.rate({'position': 1, **OLD_SCORES}, token=token)
        review = Review.objects.get()
        self.assertEqual(review.scheme, 2)
        self.assertIsNone(review.salt)
        self.assertEqual(review.rating_salt, D('8.0'))

    def test_results_skip_nulls(self):
        self.rate({'position': 1, 'guest_name': 'Оля', 'scheme': 3, 'salt': 2, 'overall_rating': 6})
        self.rate({'position': 1, 'guest_name': 'Тарас', 'scheme': 3, 'salt': 9, 'overall_rating': 8})
        self.rate({'position': 1, 'guest_name': 'Ніна', 'scheme': 3, 'density': 5, 'overall_rating': 7})
        host = User.objects.get(username='taster')
        self.client.force_authenticate(host)
        self.client.post(f'/api/tables/{self.code}/close/')
        data = self.client.get(f'/api/tables/{self.code}/results/').data
        first = data['borsches'][0]
        self.assertEqual(first['averages']['rating_salt'], 6.0)       # (2 + 10) / 2: сіль 9 -> 10, без null
        self.assertEqual(first['averages']['rating_density'], 5.0)     # одна відповідь
        self.assertIsNone(first['averages']['rating_meat'])            # ніхто
        self.assertEqual(first['averages']['overall_rating'], 7.0)
        self.assertEqual(first['most_divisive'], {'criterion': 'rating_salt', 'stddev': 4.0})


# =============================================================================
# Міграція 0013: профіль для наявних Борщів
# =============================================================================

class ProfileMigrationTests(TransactionTestCase):
    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def go(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([('core', target)])
        return executor.loader.project_state([('core', target)]).apps

    def test_forward_fills_back_clears_and_nulls_are_filled_for_not_null(self):
        apps = self.go('0012_review_ratings_nullable')
        Place = apps.get_model('core', 'Place')
        Borsch = apps.get_model('core', 'Borsch')
        Review = apps.get_model('core', 'Review')
        place = Place.objects.create(name='X', address='a', location_lat=1, location_lng=1,
                                     country='Україна', city='Київ')
        with_catalogue = Borsch.objects.create(place=place, name='Каталог', price_uah=0, weight_grams=0)
        plain = Borsch.objects.create(place=place, name='Без оцінок', price_uah=0, weight_grams=0)
        Review.objects.create(borsch=with_catalogue, message='', temp_user_id='legacy-import:5',
                              **dict(OLD_SCORES, rating_density=9, rating_salt=3))
        Review.objects.create(borsch=with_catalogue, message='', temp_user_id='legacy-import:99',
                              **{k: 0 for k in OLD_SCORES})
        skipped = Review.objects.create(borsch=with_catalogue, message='', scheme=3, salt=6, overall_rating=7,
                                        rating_salt=6)
        self.assertEqual(Review.objects.get(pk=skipped.pk).rating_meat, None)

        apps = self.go('0013_fill_borsch_profile')
        Borsch = apps.get_model('core', 'Borsch')
        Review = apps.get_model('core', 'Review')
        profile = Borsch.objects.get(pk=with_catalogue.pk).profile
        self.assertEqual(profile['density'], {'mean': 9.0, 'n': 0, 'legacy_n': 1})
        self.assertEqual(profile['salt'], {'mean': 4.5, 'n': 1, 'legacy_n': 1, 'low': 1, 'high': 0})
        self.assertEqual(profile['reviews'], 1)
        # заморожена копія в міграції рахує так само, як core.scheme3
        self.assertEqual(profile, compute_profile(Review.objects.filter(borsch_id=with_catalogue.pk)))
        self.assertEqual(Borsch.objects.get(pk=plain.pk).profile, empty_profile())

        apps = self.go('0010_type_meat_check_constraint')
        Review = apps.get_model('core', 'Review')
        restored = Review.objects.get(pk=skipped.pk)
        self.assertEqual(restored.rating_meat, D('7.0'))   # null -> overall_rating, щоб повернути NOT NULL
        self.assertEqual(restored.rating_salt, D('6.0'))
        self.assertFalse(hasattr(restored, 'salt'))
        self.assertFalse(any(f.name == 'profile' for f in apps.get_model('core', 'Borsch')._meta.get_fields()))
