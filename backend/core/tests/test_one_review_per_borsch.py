"""
Одна оцінка на людину на Борщ (повторна оновлює попередню) і не більше двох
нових оцінок на день (core/review_rules.py, міграція 0015).
"""

from datetime import datetime
from decimal import Decimal
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from core.models import Borsch, Place, PlaceType, Review, Table, TableBorsch
from core.review_rules import limit_message

KYIV = ZoneInfo('Europe/Kyiv')
OLD = dict(rating_salt=8, rating_meat=8, rating_beet=8, rating_density=8,
           rating_aftertaste=8, rating_serving=8, overall_rating=8)
V3 = dict(scheme=3, meat_amount=3, meat_taste=5, salt=5, density=7, overall_rating=9)


def at_kyiv(*args):
    return datetime(*args, tzinfo=KYIV)


class Base(APITestCase):
    def setUp(self):
        cache.clear()
        place_type = PlaceType.objects.create(code='ONE', label='Кафе')
        self.place = Place.objects.create(
            name='Ватра', address='a', location_lat=Decimal('49.84'), location_lng=Decimal('24.03'),
            country='Україна', city='Львів', type=place_type,
        )
        self.borsches = [
            Borsch.objects.create(place=self.place, name=f'Борщ {i}', price_uah=0, weight_grams=0)
            for i in range(4)
        ]
        self.borsch = self.borsches[0]
        self.user = User.objects.create_user(username='vlasova', password='x')
        self.other = User.objects.create_user(username='other', password='x')
        self.staff = User.objects.create_user(username='moder', password='x', is_staff=True)

    def post(self, borsch=None, user=None, **body):
        cache.clear()  # звичайний тротл 10/год з IP тут не предмет перевірки
        self.client.force_authenticate(user or self.user)
        payload = {'borsch': str((borsch or self.borsch).id), **(body or OLD)}
        return self.client.post(reverse('review-list'), payload, format='json')


# =============================================================================
# Одна оцінка на людину на Борщ
# =============================================================================

class UpsertTests(Base):
    def test_second_rating_updates_the_first(self):
        first = self.post()
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertFalse(first.data['updated'])
        review = Review.objects.get()
        created_at = review.created_at

        second = self.post(**dict(OLD, overall_rating=4, message='Передумала'))
        self.assertEqual(second.status_code, status.HTTP_200_OK, second.content)
        self.assertTrue(second.data['updated'])
        self.assertEqual(second.data['id'], str(review.id))
        self.assertEqual(Review.objects.count(), 1)
        review.refresh_from_db()
        self.assertEqual((review.overall_rating, review.message), (Decimal('4.0'), 'Передумала'))
        self.assertEqual(review.created_at, created_at)
        self.assertGreater(review.updated_at, created_at)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.overall_rating, Decimal('4.0'))

    def test_update_replaces_the_whole_payload_scheme_aware(self):
        self.post(**V3, sides=['salo'])
        self.post(**OLD)   # тепер стара схема: сирі відповіді прибираються
        review = Review.objects.get()
        self.assertEqual(review.scheme, 2)
        self.assertIsNone(review.meat_amount)
        self.assertIsNone(review.sides)
        self.assertEqual(review.rating_meat, Decimal('8.0'))
        self.post(**dict(V3, meat_amount=0, meat_taste=None))   # і назад на схему 3
        review.refresh_from_db()
        self.assertEqual(review.scheme, 3)
        self.assertIsNone(review.rating_meat)
        self.assertEqual(review.rating_salt, Decimal('5.0'))

    def test_validation_still_applies_to_an_update(self):
        self.post()
        bad = self.post(**dict(OLD, rating_salt=None))
        self.assertEqual(bad.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Review.objects.get().rating_salt, Decimal('8.0'))

    def test_different_borsch_creates(self):
        self.post()
        response = self.post(borsch=self.borsches[1])
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Review.objects.count(), 2)

    def test_other_people_rate_separately(self):
        self.post()
        self.assertEqual(self.post(user=self.other).status_code, status.HTTP_201_CREATED)
        self.assertEqual(Review.objects.count(), 2)

    def test_flagged_stays_flagged(self):
        self.post()
        Review.objects.update(is_flagged=True, moderation_reason='Перевірити')
        self.post(**dict(OLD, overall_rating=2))
        review = Review.objects.get()
        self.assertTrue(review.is_flagged)
        self.assertEqual(review.moderation_reason, 'Перевірити')
        self.assertEqual(review.overall_rating, Decimal('2.0'))

    def test_table_reviews_are_untouched(self):
        table = Table.objects.create(place=self.place, host=self.other)
        TableBorsch.objects.create(table=table, borsch=self.borsch, position=1)
        at_table = Review.objects.create(borsch=self.borsch, table=table, user=self.user, message='', **OLD)
        response = self.post(**dict(OLD, overall_rating=3))
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertFalse(response.data['updated'])
        at_table.refresh_from_db()
        self.assertEqual(at_table.overall_rating, Decimal('8.0'))
        self.assertEqual(Review.objects.filter(user=self.user).count(), 2)

    def test_points_are_not_doubled(self):
        self.post()
        self.post(**dict(OLD, overall_rating=6))
        self.client.force_authenticate(None)
        card = self.client.get(reverse('borsch-detail', kwargs={'pk': self.borsch.id})).data
        self.assertEqual(card['rating_count'], 1)
        self.assertEqual(len(card['ratings']), 1)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.client.get(reverse('review-list'), {'mine': 'true'}).data['count'], 1)

    def test_the_newest_of_old_duplicates_is_the_one_updated(self):
        older = Review.objects.create(borsch=self.borsch, user=self.user, message='стара', **OLD)
        newer = Review.objects.create(borsch=self.borsch, user=self.user, message='нова', **OLD)
        Review.objects.filter(pk=older.pk).update(created_at=at_kyiv(2026, 8, 17, 12, 0))
        Review.objects.filter(pk=newer.pk).update(created_at=at_kyiv(2026, 8, 17, 12, 2))
        response = self.post(**dict(OLD, message='третя'))
        self.assertEqual(response.data['id'], str(newer.pk))
        older.refresh_from_db()
        self.assertEqual(older.message, 'стара')

    def test_update_goes_to_the_rating_that_counts_not_a_flagged_copy(self):
        # Як у гостей на копії проду 16.11: новіший повтор модерація вже сховала,
        # рахується старіша. Повтор має оновити саме її, а сховану не чіпати.
        counted = Review.objects.create(borsch=self.borsch, user=self.user, message='рахується', **OLD)
        hidden = Review.objects.create(borsch=self.borsch, user=self.user, message='схована', **OLD,
                                       is_flagged=True, moderation_reason='Повтор з одного device ID')
        Review.objects.filter(pk=counted.pk).update(created_at=at_kyiv(2026, 8, 5, 18, 43))
        Review.objects.filter(pk=hidden.pk).update(created_at=at_kyiv(2026, 8, 5, 18, 46))
        response = self.post(**dict(OLD, overall_rating=3, message='нова думка'))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['id'], str(counted.pk))
        counted.refresh_from_db()
        hidden.refresh_from_db()
        self.assertFalse(counted.is_flagged)
        self.assertEqual(counted.overall_rating, Decimal('3.0'))
        self.assertEqual(hidden.message, 'схована')
        self.assertTrue(hidden.is_flagged)
        self.client.force_authenticate(None)
        card = self.client.get(reverse('borsch-detail', kwargs={'pk': self.borsch.id})).data
        self.assertEqual(card['rating_count'], 1)
        self.assertEqual(Decimal(str(card['overall_rating'])), Decimal('3.0'))


# =============================================================================
# Не більше двох нових оцінок на день
# =============================================================================

class DailyLimitTests(Base):
    def test_third_new_review_of_the_day_is_429(self):
        self.assertEqual(self.post(borsch=self.borsches[0]).status_code, 201)
        self.assertEqual(self.post(borsch=self.borsches[1]).status_code, 201)
        with mock.patch('django.utils.timezone.now', return_value=at_kyiv(2026, 11, 16, 15, 0)):
            Review.objects.update(created_at=at_kyiv(2026, 11, 16, 10, 0))
            response = self.post(borsch=self.borsches[2])
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(response.data, {
            'code': 'daily_limit',
            'detail': 'Сьогодні вже є дві твої оцінки. Наступний Борщ оціниш завтра.',
            'limit': 2,
            'resets_at': '2026-11-17T00:00:00+02:00',
        })
        self.assertEqual(int(response['Retry-After']), 9 * 3600)
        self.assertEqual(Review.objects.count(), 2)

    def test_an_update_is_allowed_at_the_limit(self):
        self.post(borsch=self.borsches[0])
        self.post(borsch=self.borsches[1])
        response = self.post(borsch=self.borsches[0], **dict(OLD, overall_rating=3))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data['updated'])

    def test_next_kyiv_day_is_allowed(self):
        with mock.patch('django.utils.timezone.now', return_value=at_kyiv(2026, 11, 16, 23, 58)):
            self.post(borsch=self.borsches[0])
            self.post(borsch=self.borsches[1])
            self.assertEqual(self.post(borsch=self.borsches[2]).status_code, 429)
        # 23:59 за Києвом це вже 21:59 UTC, а за UTC доба ще та сама; рахує київська
        with mock.patch('django.utils.timezone.now', return_value=at_kyiv(2026, 11, 17, 0, 1)):
            self.assertEqual(self.post(borsch=self.borsches[2]).status_code, status.HTTP_201_CREATED)

    def test_kyiv_midnight_not_utc_midnight(self):
        # 01:30 за Києвом 17.11 = 23:30 UTC 16.11: оцінки «вчора» за UTC, але «сьогодні» за Києвом
        with mock.patch('django.utils.timezone.now', return_value=at_kyiv(2026, 11, 17, 1, 30)):
            self.post(borsch=self.borsches[0])
            self.post(borsch=self.borsches[1])
            self.assertEqual(self.post(borsch=self.borsches[2]).status_code, 429)

    def test_table_reviews_do_not_count(self):
        table = Table.objects.create(place=self.place, host=self.other)
        for position, borsch in enumerate(self.borsches[:3], start=1):
            TableBorsch.objects.create(table=table, borsch=borsch, position=position)
            Review.objects.create(borsch=borsch, table=table, user=self.user, message='', **OLD)
        self.assertEqual(self.post(borsch=self.borsches[0]).status_code, 201)
        self.assertEqual(self.post(borsch=self.borsches[1]).status_code, 201)

    def test_staff_is_unlimited(self):
        for borsch in self.borsches:
            self.assertEqual(self.post(borsch=borsch, user=self.staff).status_code, 201)

    def test_zero_disables(self):
        with override_settings(DAILY_REVIEW_LIMIT=0):
            for borsch in self.borsches:
                self.assertEqual(self.post(borsch=borsch).status_code, 201)

    def test_message_follows_the_limit(self):
        self.assertEqual(limit_message(1), 'Сьогодні вже є твоя оцінка. Наступний Борщ оціниш завтра.')
        self.assertEqual(limit_message(3), 'Сьогодні вже є три твої оцінки. Наступний Борщ оціниш завтра.')
        self.assertEqual(limit_message(7), 'Сьогодні вже є 7 твоїх оцінок. Наступний Борщ оціниш завтра.')


class TodayEndpointTests(Base):
    def today(self, user=None, **params):
        self.client.force_authenticate(user)
        return self.client.get('/api/reviews/today/', params)

    def test_values_for_a_signed_in_person(self):
        with mock.patch('django.utils.timezone.now', return_value=at_kyiv(2026, 11, 16, 12, 0)):
            self.post(borsch=self.borsches[0])
            data = self.today(self.user, borsch=str(self.borsches[0].id)).data
            self.assertEqual(data, {
                'count': 1, 'limit': 2, 'remaining': 1,
                'resets_at': '2026-11-17T00:00:00+02:00', 'already_rated': True,
            })
            self.post(borsch=self.borsches[1])
            data = self.today(self.user, borsch=str(self.borsches[2].id)).data
            self.assertEqual((data['count'], data['remaining'], data['already_rated']), (2, 0, False))

    def test_guest_by_temp_user_id(self):
        Review.objects.create(borsch=self.borsch, temp_user_id='device-abc', message='', **OLD)
        data = self.today(None, temp_user_id='device-abc', borsch=str(self.borsch.id)).data
        self.assertEqual((data['count'], data['remaining'], data['already_rated']), (1, 1, True))
        data = self.today(None, temp_user_id='device-other').data
        self.assertEqual((data['count'], data['already_rated']), (0, False))

    def test_guest_limit_is_counted_per_temp_user_id(self):
        from core.review_rules import identity, limit_reached
        who = identity(None, 'device-abc')
        for borsch in self.borsches[:2]:
            Review.objects.create(borsch=borsch, temp_user_id='device-abc', message='', **OLD)
        self.assertEqual(limit_reached(who)['code'], 'daily_limit')
        self.assertIsNone(limit_reached(identity(None, 'device-other')))

    def test_staff_has_no_limit(self):
        data = self.today(self.staff).data
        self.assertIsNone(data['limit'])
        self.assertIsNone(data['remaining'])

    def test_switched_off(self):
        with override_settings(DAILY_REVIEW_LIMIT=0):
            self.assertIsNone(self.today(self.user).data['limit'])

    def test_no_identity_is_400(self):
        response = self.today(None)
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.today(self.user, borsch='nope').status_code, status.HTTP_400_BAD_REQUEST)


# =============================================================================
# Міграція 0015: наявні повтори
# =============================================================================

class DuplicateMigrationTests(TransactionTestCase):
    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def go(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([('core', target)])
        return executor.loader.project_state([('core', target)]).apps

    def test_forward_flags_older_duplicates_and_back_unflags_exactly_those(self):
        apps = self.go('0014_borsch_photo_service_token')
        UserModel = apps.get_model('auth', 'User')
        Place = apps.get_model('core', 'Place')
        BorschModel = apps.get_model('core', 'Borsch')
        ReviewModel = apps.get_model('core', 'Review')
        TableModel = apps.get_model('core', 'Table')
        user = UserModel.objects.create(username='vlasova_j83')
        place = Place.objects.create(name='X', address='a', location_lat=1, location_lng=1,
                                     country='Україна', city='Київ')
        borsch = BorschModel.objects.create(place=place, name='Б', price_uah=0, weight_grams=0)
        other = BorschModel.objects.create(place=place, name='Інший', price_uah=0, weight_grams=0)

        def review(**kw):
            fields = dict(OLD)
            fields.update(kw.pop('scores', {}))
            r = ReviewModel.objects.create(borsch=kw.pop('borsch', borsch), message='', **fields, **kw)
            return r

        u_old = review(user=user, scores={'overall_rating': 2})
        u_new = review(user=user, scores={'overall_rating': 9})
        g_old = review(temp_user_id='device-ca8', scores={'overall_rating': 3})
        g_mid = review(temp_user_id='device-ca8', scores={'overall_rating': 4}, is_flagged=True,
                       moderation_reason='Тротл')
        g_new = review(temp_user_id='device-ca8', scores={'overall_rating': 5})
        single = review(user=user, borsch=other)
        table = TableModel.objects.create(place=place, code='TBLAAA')
        t_one = review(user=user, table=table)
        t_two = review(user=user, table=table, borsch=other)
        for index, r in enumerate((u_old, g_old, g_mid, t_one, single, u_new, g_new, t_two)):
            ReviewModel.objects.filter(pk=r.pk).update(created_at=at_kyiv(2026, 8, 17, 12, index))

        apps = self.go('0015_flag_duplicate_reviews')
        ReviewModel = apps.get_model('core', 'Review')
        flagged = set(ReviewModel.objects.filter(
            moderation_reason='Повторна оцінка того самого Борщу: рахується новіша',
        ).values_list('pk', flat=True))
        self.assertEqual(flagged, {u_old.pk, g_old.pk})
        for keep in (u_new, g_new, single, t_one, t_two):
            self.assertFalse(ReviewModel.objects.get(pk=keep.pk).is_flagged)
        self.assertEqual(ReviewModel.objects.get(pk=g_mid.pk).moderation_reason, 'Тротл')
        stored = apps.get_model('core', 'Borsch').objects.get(pk=borsch.pk)
        # рахуються u_new (9), g_new (5) і t_one (8, стіл не наосліп, з акаунтом)
        self.assertEqual(stored.overall_rating, Decimal('7.3'))

        # на поточній схемі core.ratings погоджується з тим, що порахувала міграція
        # (для зачепленого Борщу; фікстури історичними моделями сигналів не мають)
        from core.ratings import RATING_FIELDS, compute_borsch_profile, compute_borsch_ratings
        live = Borsch.objects.get(pk=borsch.pk)
        wanted = compute_borsch_ratings(live)
        for field in RATING_FIELDS:
            self.assertEqual(getattr(live, field), wanted[field].quantize(Decimal('0.1')), field)
        self.assertEqual(live.profile, compute_borsch_profile(live))

        apps = self.go('0014_borsch_photo_service_token')
        ReviewModel = apps.get_model('core', 'Review')
        self.assertFalse(ReviewModel.objects.get(pk=u_old.pk).is_flagged)
        self.assertEqual(ReviewModel.objects.get(pk=u_old.pk).moderation_reason, '')
        self.assertFalse(ReviewModel.objects.get(pk=g_old.pk).is_flagged)
        self.assertTrue(ReviewModel.objects.get(pk=g_mid.pk).is_flagged)   # не наша позначка
        stored = apps.get_model('core', 'Borsch').objects.get(pk=borsch.pk)
        self.assertEqual(stored.overall_rating, Decimal('5.4'))   # (2 + 9 + 3 + 5 + 8) / 5, g_mid і далі позначена


class DuplicateMigrationModerationTests(TransactionTestCase):
    """Уже позначені модерацією не вибирають, яка оцінка рахується (копія проду 16.11)."""

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def go(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([('core', target)])
        return executor.loader.project_state([('core', target)]).apps

    def test_a_person_whose_newer_copy_is_hidden_keeps_the_counted_one(self):
        apps = self.go('0014_borsch_photo_service_token')
        Place = apps.get_model('core', 'Place')
        BorschModel = apps.get_model('core', 'Borsch')
        ReviewModel = apps.get_model('core', 'Review')
        place = Place.objects.create(name='X', address='a', location_lat=1, location_lng=1,
                                     country='Україна', city='Київ')
        borsch = BorschModel.objects.create(place=place, name='Б', price_uah=0, weight_grams=0)
        device_reason = 'Повторна оцінка того самого борщу з одного device ID за 24 години.'

        def review(minute, rating, **kw):
            fields = dict(OLD, overall_rating=rating)
            r = ReviewModel.objects.create(borsch=borsch, message='', **fields, **kw)
            ReviewModel.objects.filter(pk=r.pk).update(created_at=at_kyiv(2026, 8, 5, 18, minute))
            return r

        # гість d: рахується старіша 9, новішу 8 модерація вже сховала
        d_counted = review(43, 9, temp_user_id='device-d')
        d_hidden = review(46, 8, temp_user_id='device-d', is_flagged=True, moderation_reason=device_reason)
        # гість c: рахується найстаріша 6, обидві новіші сховані
        c_counted = review(0, 6, temp_user_id='device-c')
        c_hidden_1 = review(2, 8, temp_user_id='device-c', is_flagged=True, moderation_reason=device_reason)
        c_hidden_2 = review(3, 4, temp_user_id='device-c', is_flagged=True, moderation_reason=device_reason)
        # гість k: дві, що рахуються, і новіша схована: рахується новіша з тих двох
        k_old = review(10, 2, temp_user_id='device-k')
        k_counted = review(11, 7, temp_user_id='device-k')
        k_hidden = review(12, 1, temp_user_id='device-k', is_flagged=True, moderation_reason=device_reason)

        apps = self.go('0015_flag_duplicate_reviews')
        ReviewModel = apps.get_model('core', 'Review')
        ours = set(ReviewModel.objects.filter(
            moderation_reason='Повторна оцінка того самого Борщу: рахується новіша',
        ).values_list('pk', flat=True))
        self.assertEqual(ours, {k_old.pk})
        for keep in (d_counted, c_counted, k_counted):
            self.assertFalse(ReviewModel.objects.get(pk=keep.pk).is_flagged, keep.overall_rating)
        for hidden in (d_hidden, c_hidden_1, c_hidden_2, k_hidden):
            row = ReviewModel.objects.get(pk=hidden.pk)
            self.assertTrue(row.is_flagged)
            self.assertEqual(row.moderation_reason, device_reason)
        stored = BorschModel.objects.get(pk=borsch.pk)
        self.assertEqual(stored.overall_rating, Decimal('7.3'))   # (9 + 6 + 7) / 3

        apps = self.go('0014_borsch_photo_service_token')
        ReviewModel = apps.get_model('core', 'Review')
        self.assertFalse(ReviewModel.objects.get(pk=k_old.pk).is_flagged)
        self.assertEqual(ReviewModel.objects.filter(is_flagged=True).count(), 4)
