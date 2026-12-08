"""
POST /api/tables/{code}/claim/: гість оцінив за столом, потім увійшов, і його
гостьові оцінки переходять на акаунт.
"""

from decimal import Decimal
from unittest import mock

from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.throttling import SimpleRateThrottle

from core.models import Review, Table, Tip
from core.tables import claimed_key, guest_key
from core.tests.test_tables import TableFixtures


class ClaimTests(TableFixtures):
    def claim(self, code, token, user=None, header=True):
        self.as_user(user or self.alice)
        if header:
            return self.client.post(
                f'/api/tables/{code}/claim/', HTTP_X_TABLE_GUEST_TOKEN=token,
            ) if token is not None else self.client.post(f'/api/tables/{code}/claim/')
        return self.client.post(f'/api/tables/{code}/claim/', {'guest_token': token}, format='json')

    def guest_rates(self, code, positions, name='Оля', token=None, **score):
        for position in positions:
            response = self.rate(code, position, token=token, name=None if token else name, **score)
            self.assertIn(response.status_code, (200, 201), response.content)
            token = response.data['guest_token']
        return token

    def stored(self, borsch):
        borsch.refresh_from_db()
        return borsch.overall_rating

    # --- права і токен ------------------------------------------------------

    def test_anonymous_cannot_claim(self):
        code = self.three_borsch_table()
        token = self.guest_rates(code, [1])
        self.as_guest()
        response = self.client.post(f'/api/tables/{code}/claim/', HTTP_X_TABLE_GUEST_TOKEN=token)
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertIsNone(Review.objects.get().user)

    def test_missing_or_malformed_token_is_400(self):
        code = self.three_borsch_table()
        for token in (None, '', 'short', 'з пробілами і кирилицею' * 2):
            with self.subTest(token=token):
                response = self.claim(code, token)
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
                self.assertEqual(response.data['code'], 'bad_guest_token')

    def test_unknown_token_and_a_token_from_another_table_look_the_same(self):
        code = self.three_borsch_table()
        other = self.three_borsch_table()
        elsewhere = self.guest_rates(other, [1])
        unknown = self.claim(code, 'A' * 32)
        foreign = self.claim(code, elsewhere)
        self.assertEqual(unknown.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(foreign.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(unknown.data, foreign.data)
        self.assertEqual(foreign.data['code'], 'guest_not_found')
        # гостьова оцінка за іншим столом не зачеплена
        self.assertIsNone(Review.objects.get(table__code=other).user)

    # --- перенесення ---------------------------------------------------------

    def test_moves_the_guest_ratings_to_the_account(self):
        code = self.three_borsch_table()
        token = self.guest_rates(code, [1, 2], overall_rating=7)
        response = self.claim(code, token)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data, {'moved': 2, 'dropped': 0, 'table': code})

        reviews = Review.objects.filter(table__code=code)
        self.assertEqual(reviews.count(), 2)
        for review in reviews:
            self.assertEqual(review.user, self.alice)
            self.assertIsNone(review.guest_name)
            self.assertEqual(review.temp_user_id, claimed_key(token))
            self.assertEqual(review.overall_rating, Decimal('7.0'))
        self.assertFalse(Review.objects.filter(temp_user_id=guest_key(token)).exists())

        me = self.detail(code, user=self.alice).data['me']
        self.assertEqual(me['kind'], 'user')
        self.assertEqual(me['rated_positions'], [1, 2])
        # токен гостя тепер ні до чого не веде
        self.assertIsNone(self.detail(code, token=token).data['me'])

    def test_token_in_the_body_works_too(self):
        code = self.three_borsch_table()
        token = self.guest_rates(code, [3])
        response = self.claim(code, token, header=False)
        self.assertEqual(response.data['moved'], 1)

    def test_own_rating_wins_and_the_guest_duplicate_is_dropped(self):
        code = self.three_borsch_table()
        self.rate(code, 1, user=self.alice, overall_rating=9)
        token = self.guest_rates(code, [1, 2], overall_rating=3)
        response = self.claim(code, token)
        self.assertEqual(response.data, {'moved': 1, 'dropped': 1, 'table': code})

        mine = Review.objects.filter(table__code=code, user=self.alice).order_by('borsch__name')
        self.assertEqual(mine.count(), 2)
        self.assertEqual(Review.objects.filter(table__code=code).count(), 2)
        kept = Review.objects.get(table__code=code, user=self.alice, borsch=self.red)
        self.assertEqual(kept.overall_rating, Decimal('9.0'))
        # одна оцінка на людину на борщ за столом, і база це тримає
        self.assertEqual(
            Review.objects.filter(table__code=code, user=self.alice, borsch=self.red).count(), 1
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Review.objects.create(
                table=self.table(code), borsch=self.red, user=self.alice, message='',
                **{f: 5 for f in ('rating_salt', 'rating_meat', 'rating_beet', 'rating_density',
                                  'rating_aftertaste', 'rating_serving', 'overall_rating')},
            )

    def test_progress_counts_the_person_once_after_the_claim(self):
        code = self.three_borsch_table()
        self.rate(code, 1, user=self.alice)
        token = self.guest_rates(code, [2, 3])
        before = self.detail(code, user=self.host).data['progress']
        self.assertEqual(before['raters_total'], 2)
        self.claim(code, token)
        after = self.detail(code, user=self.host).data
        self.assertEqual(after['progress']['raters_total'], 1)
        self.assertEqual(after['progress']['raters_complete'], 1)
        self.assertEqual(after['progress']['guests_total'], 0)
        names = {r['name'] for b in after['borsches'] for r in b['raters']}
        self.assertEqual(names, {'Аліса'})

    # --- повтор і чужий акаунт ------------------------------------------------

    def test_second_call_is_a_200_no_op(self):
        code = self.three_borsch_table()
        token = self.guest_rates(code, [1])
        self.claim(code, token)
        again = self.claim(code, token)
        self.assertEqual(again.status_code, status.HTTP_200_OK)
        self.assertEqual(again.data, {'moved': 0, 'dropped': 0, 'table': code})

    def test_second_call_after_everything_was_dropped_is_still_200(self):
        code = self.three_borsch_table()
        self.rate(code, 1, user=self.alice)
        token = self.guest_rates(code, [1])
        self.assertEqual(self.claim(code, token).data, {'moved': 0, 'dropped': 1, 'table': code})
        again = self.claim(code, token)
        self.assertEqual(again.status_code, status.HTTP_200_OK)
        self.assertEqual(again.data['moved'], 0)

    def test_another_account_cannot_take_an_already_claimed_token(self):
        code = self.three_borsch_table()
        token = self.guest_rates(code, [1])
        self.claim(code, token, user=self.alice)
        response = self.claim(code, token, user=self.bob)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(Review.objects.get().user, self.alice)

    # --- публічний рейтинг ------------------------------------------------------

    def test_open_table_rating_becomes_public_at_once(self):
        code = self.three_borsch_table()
        token = self.guest_rates(code, [1], overall_rating=6)
        self.assertEqual(self.stored(self.red), Decimal('0.0'))  # гість за відкритим столом не рахується
        self.claim(code, token)
        self.assertEqual(self.stored(self.red), Decimal('6.0'))
        self.as_guest()
        card = self.client.get(f'/api/borsches/{self.red.id}/').data
        self.assertEqual(card['rating_count'], 1)

    def test_closed_table_rating_stays_and_a_drop_is_recalculated(self):
        code = self.three_borsch_table()
        self.rate(code, 1, user=self.alice, overall_rating=10)
        token = self.guest_rates(code, [1, 2], overall_rating=4)
        self.close(code)
        self.assertEqual(self.stored(self.red), Decimal('7.0'))   # (10 + 4) / 2
        self.assertEqual(self.stored(self.green), Decimal('4.0'))
        response = self.claim(code, token)
        self.assertEqual(response.data, {'moved': 1, 'dropped': 1, 'table': code})
        self.assertEqual(self.stored(self.red), Decimal('10.0'))  # гостьовий дубль прибрано
        self.assertEqual(self.stored(self.green), Decimal('4.0'))  # перенесена, як і була

    def test_blind_open_table_counts_nothing_until_close(self):
        code = self.three_borsch_table(blind=True)
        token = self.guest_rates(code, [2], overall_rating=8)
        self.claim(code, token)
        self.assertEqual(self.stored(self.green), Decimal('0.0'))
        self.as_user(self.alice)
        self.assertEqual(self.client.get('/api/reviews/', {'mine': 'true'}).data['count'], 0)
        self.close(code)
        self.assertEqual(self.stored(self.green), Decimal('8.0'))

    def test_claim_converts_a_tip_at_the_place(self):
        tip = Tip.objects.create(place=self.place, author=self.bob)
        code = self.three_borsch_table()
        token = self.guest_rates(code, [1])
        tip.refresh_from_db()
        self.assertEqual(tip.status, Tip.STATUS_OPEN)
        self.claim(code, token)
        tip.refresh_from_db()
        self.assertEqual(tip.status, Tip.STATUS_CONVERTED)

    def test_works_on_a_closed_table(self):
        code = self.three_borsch_table()
        token = self.guest_rates(code, [1, 3])
        self.close(code)
        self.assertEqual(self.table(code).status, Table.STATUS_CLOSED)
        self.assertEqual(self.claim(code, token).data['moved'], 2)

    def test_claim_is_throttled(self):
        code = self.three_borsch_table()
        with mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'table_claim': '2/hour'}):
            self.claim(code, 'A' * 32)
            self.claim(code, 'B' * 32)
            self.assertEqual(
                self.claim(code, 'C' * 32).status_code, status.HTTP_429_TOO_MANY_REQUESTS,
            )
