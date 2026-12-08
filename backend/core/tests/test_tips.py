"""
«Я знаю, тут є Борщ» (етап 3 концепту «Оцінка Борщу 2.0»): підказки, голоси,
стани і перетворення на звичайну мітку з першою публічною оцінкою.
"""

from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework.throttling import SimpleRateThrottle

from core.models import Borsch, Place, PlaceType, Review, Table, TableBorsch, Tip, TipVote, UserProfile

GID = 'ChIJN1t_tDeuEmsRUsoyG83frY4'
SCORES = dict(
    rating_salt=8, rating_meat=8, rating_beet=8, rating_density=8,
    rating_aftertaste=8, rating_serving=8, overall_rating=8,
)


class TipFixtures(APITestCase):
    def setUp(self):
        cache.clear()
        self.place_type = PlaceType.objects.create(code='T', label='Кафе')
        self.lviv = self._place('Ватра', 'Львів', '49.841700', '24.031500')
        self.kyiv = self._place('Пузата хата', 'Київ', '50.450100', '30.523400')
        self.author = User.objects.create_user(username='author@example.com', password='x')
        UserProfile.objects.create(user=self.author, given_name='Оля')
        self.alice = User.objects.create_user(username='alice', password='x')
        self.bob = User.objects.create_user(username='bob', password='x')
        self.staff = User.objects.create_user(username='moder', password='x', is_staff=True)

    def _place(self, name, city, lat, lng):
        return Place.objects.create(
            name=name, address='вул. Тестова, 1', location_lat=Decimal(lat),
            location_lng=Decimal(lng), country='Україна', city=city, type=self.place_type,
        )

    def as_user(self, user):
        self.client.force_authenticate(user)

    def add_tip(self, place=None, user=None, **body):
        self.as_user(user or self.author)
        if 'new_place' not in body:
            body.setdefault('place', str((place or self.lviv).id))
        return self.client.post('/api/tips/', body, format='json')

    def vote(self, tip_id, kind, user):
        self.as_user(user)
        return self.client.post(f'/api/tips/{tip_id}/{kind}/')

    def tip(self, tip_id):
        return Tip.objects.get(pk=tip_id)


class CreateTipTests(TipFixtures):
    def test_anonymous_cannot_add(self):
        response = self.client.post('/api/tips/', {'place': str(self.lviv.id)}, format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertFalse(Tip.objects.exists())

    def test_add_for_an_existing_place(self):
        response = self.add_tip(note='  Борщ   у меню​, 150 грн ')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        data = response.data
        self.assertFalse(data['reused'])
        self.assertEqual(data['status'], 'open')
        self.assertEqual(data['note'], 'Борщ у меню, 150 грн')
        self.assertEqual(data['author_name'], 'Оля')
        self.assertTrue(data['is_author'])
        self.assertEqual(data['place']['id'], str(self.lviv.id))
        self.assertEqual(data['place']['latitude'], 49.8417)
        tip = self.tip(data['id'])
        self.assertEqual(tip.author, self.author)
        self.assertNotIn('@', str(data))

    def test_add_with_a_new_place_from_google(self):
        response = self.add_tip(new_place={
            'name': 'Криївка', 'address': 'пл. Ринок, 14', 'city': 'Львів', 'country': 'Україна',
            'location_lat': 49.8419, 'location_lng': 24.0322, 'google_place_id': GID,
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertFalse(response.data['place_reused'])
        place = Place.objects.get(google_place_id=GID)
        self.assertEqual(response.data['place']['id'], str(place.id))
        self.assertEqual(response.data['place']['google_place_id'], GID)

    def test_new_place_that_already_exists_is_not_duplicated(self):
        Place.objects.filter(pk=self.lviv.pk).update(google_place_id=GID)
        response = self.add_tip(new_place={
            'name': 'Vatra', 'address': 'x', 'city': 'Львів', 'country': 'Україна',
            'location_lat': 49.8, 'location_lng': 24.0, 'google_place_id': GID,
        })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data['place_reused'])
        self.assertEqual(response.data['place']['id'], str(self.lviv.id))
        self.assertEqual(Place.objects.count(), 2)

    def test_bad_bodies(self):
        cases = {
            'neither': {},
            'both': {'place': str(self.lviv.id), 'new_place': {'name': 'x'}},
            'unknown place': {'place': '00000000-0000-0000-0000-000000000000'},
            'long note': {'place': str(self.lviv.id), 'note': 'я' * 141},
            'link in note': {'place': str(self.lviv.id), 'note': 'дивись https://spam.example'},
            'bad new place': {'new_place': {'name': 'Без координат'}},
        }
        self.as_user(self.author)
        for label, body in cases.items():
            with self.subTest(label):
                response = self.client.post('/api/tips/', body, format='json')
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST, response.content)
        self.assertFalse(Tip.objects.exists())

    def test_place_that_already_has_a_rating_is_409(self):
        borsch = Borsch.objects.create(place=self.lviv, name='Борщ', price_uah=150, weight_grams=300)
        Review.objects.create(borsch=borsch, message='', **SCORES)
        response = self.add_tip()
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(response.data['code'], 'already_rated')
        self.assertEqual(response.data['place'], str(self.lviv.id))
        self.assertFalse(Tip.objects.exists())

    def test_place_with_only_an_unrated_borsch_takes_a_tip(self):
        Borsch.objects.create(place=self.lviv, name='Борщ', price_uah=0, weight_grams=0)
        self.assertEqual(self.add_tip().status_code, status.HTTP_201_CREATED)

    def test_second_person_saying_the_same_confirms_instead_of_duplicating(self):
        first = self.add_tip()
        second = self.add_tip(user=self.alice, note='інша примітка')
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertTrue(second.data['reused'])
        self.assertEqual(second.data['id'], first.data['id'])
        self.assertEqual(second.data['status'], 'confirmed')
        self.assertEqual(second.data['my_vote'], 'confirm')
        self.assertEqual(Tip.objects.count(), 1)

    def test_author_repeating_does_not_confirm(self):
        first = self.add_tip()
        again = self.add_tip()
        self.assertEqual(again.status_code, status.HTTP_200_OK)
        self.assertEqual(again.data['id'], first.data['id'])
        self.assertEqual(again.data['status'], 'open')
        self.assertFalse(TipVote.objects.exists())

    def test_create_is_throttled(self):
        with mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'tip_create': '2/day'}):
            self.add_tip(place=self.lviv)
            self.add_tip(place=self.kyiv)
            third = self.add_tip(place=self.lviv)
            self.assertEqual(third.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
            self.assertEqual(self.add_tip(place=self.kyiv, user=self.alice).status_code, status.HTTP_200_OK)


class VoteTests(TipFixtures):
    def setUp(self):
        super().setUp()
        self.tip_id = self.add_tip().data['id']

    def test_author_cannot_confirm_own_tip(self):
        response = self.vote(self.tip_id, 'confirm', self.author)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(response.data['code'], 'own_tip')
        self.assertEqual(self.tip(self.tip_id).status, 'open')

    def test_one_independent_confirmation_confirms(self):
        response = self.vote(self.tip_id, 'confirm', self.alice)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], 'confirmed')
        self.assertEqual(response.data['confirmations'], 1)
        self.assertEqual(response.data['my_vote'], 'confirm')
        self.assertIsNotNone(self.tip(self.tip_id).status_changed_at)

    def test_one_vote_per_person(self):
        self.vote(self.tip_id, 'confirm', self.alice)
        again = self.vote(self.tip_id, 'confirm', self.alice)
        self.assertEqual(again.status_code, status.HTTP_200_OK)
        self.assertEqual(again.data['confirmations'], 1)
        self.assertEqual(TipVote.objects.count(), 1)

    def test_changing_your_mind_replaces_the_vote(self):
        self.vote(self.tip_id, 'confirm', self.alice)
        changed = self.vote(self.tip_id, 'gone', self.alice)
        self.assertEqual(changed.data['confirmations'], 0)
        self.assertEqual(changed.data['gone_votes'], 1)
        self.assertEqual(changed.data['my_vote'], 'gone')
        self.assertEqual(changed.data['status'], 'open')
        self.assertEqual(TipVote.objects.count(), 1)

    def test_two_gone_votes_make_it_gone(self):
        self.vote(self.tip_id, 'confirm', self.alice)
        first = self.vote(self.tip_id, 'gone', self.bob)
        self.assertEqual(first.data['status'], 'confirmed')
        second = self.vote(self.tip_id, 'gone', self.author)  # автор теж може сказати «вже нема»
        self.assertEqual(second.data['status'], 'gone')

    def test_staff_gone_is_enough(self):
        response = self.vote(self.tip_id, 'gone', self.staff)
        self.assertEqual(response.data['status'], 'gone')

    def test_no_votes_on_a_gone_tip_and_a_new_tip_can_follow(self):
        self.vote(self.tip_id, 'gone', self.staff)
        late = self.vote(self.tip_id, 'confirm', self.alice)
        self.assertEqual(late.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(late.data['code'], 'tip_closed')
        fresh = self.add_tip(user=self.alice)
        self.assertEqual(fresh.status_code, status.HTTP_201_CREATED)
        self.assertNotEqual(fresh.data['id'], self.tip_id)

    def test_anonymous_cannot_vote(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post(f'/api/tips/{self.tip_id}/confirm/').status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.post(f'/api/tips/{self.tip_id}/gone/').status_code, status.HTTP_401_UNAUTHORIZED)

    def test_votes_are_throttled(self):
        with mock.patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'tip_vote': '2/hour'}):
            self.vote(self.tip_id, 'confirm', self.alice)
            self.vote(self.tip_id, 'confirm', self.alice)
            self.assertEqual(
                self.vote(self.tip_id, 'gone', self.alice).status_code,
                status.HTTP_429_TOO_MANY_REQUESTS,
            )


class ConversionTests(TipFixtures):
    """Перша публічна оцінка борщу в закладі робить підказку звичайною міткою."""

    def setUp(self):
        super().setUp()
        self.tip_id = self.add_tip().data['id']
        self.borsch = Borsch.objects.create(place=self.lviv, name='Борщ', price_uah=0, weight_grams=0)

    def test_first_review_through_the_api_converts(self):
        self.as_user(self.alice)
        response = self.client.post('/api/reviews/', {
            'borsch': str(self.borsch.id), 'message': '', **SCORES,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        tip = self.tip(self.tip_id)
        self.assertEqual(tip.status, 'converted')
        self.assertIsNotNone(tip.status_changed_at)

    def test_review_written_outside_the_api_converts_too(self):
        Review.objects.create(borsch=self.borsch, message='', **SCORES)
        self.assertEqual(self.tip(self.tip_id).status, 'converted')

    def test_review_at_another_place_does_not(self):
        other = Borsch.objects.create(place=self.kyiv, name='Борщ', price_uah=0, weight_grams=0)
        Review.objects.create(borsch=other, message='', **SCORES)
        self.assertEqual(self.tip(self.tip_id).status, 'open')

    def test_guest_at_an_open_table_does_not_convert_until_close(self):
        table = Table.objects.create(place=self.lviv, host=self.alice)
        TableBorsch.objects.create(table=table, borsch=self.borsch, position=1)
        Review.objects.create(
            borsch=self.borsch, table=table, temp_user_id='table_guest:x', guest_name='Оля',
            message='', **SCORES,
        )
        self.assertEqual(self.tip(self.tip_id).status, 'open')
        table.status = Table.STATUS_CLOSED
        table.save()
        self.assertEqual(self.tip(self.tip_id).status, 'converted')

    def test_converted_tip_leaves_the_map_and_takes_no_votes(self):
        Review.objects.create(borsch=self.borsch, message='', **SCORES)
        self.client.force_authenticate(None)
        listed = self.client.get('/api/tips/')
        self.assertEqual(listed.data['count'], 0)
        detail = self.client.get(f'/api/tips/{self.tip_id}/')
        self.assertEqual(detail.data['status'], 'converted')
        self.assertEqual(self.vote(self.tip_id, 'confirm', self.alice).status_code, status.HTTP_409_CONFLICT)

    def test_gone_tip_is_not_converted(self):
        self.vote(self.tip_id, 'gone', self.staff)
        Review.objects.create(borsch=self.borsch, message='', **SCORES)
        self.assertEqual(self.tip(self.tip_id).status, 'gone')


class ListTipsTests(TipFixtures):
    def setUp(self):
        super().setUp()
        self.open_id = self.add_tip(place=self.lviv).data['id']
        self.kyiv_id = self.add_tip(place=self.kyiv).data['id']
        self.vote(self.kyiv_id, 'confirm', self.alice)
        self.gone_place = self._place('Закрито', 'Львів', '49.840000', '24.030000')
        self.gone_id = self.add_tip(place=self.gone_place).data['id']
        self.vote(self.gone_id, 'gone', self.staff)
        self.client.force_authenticate(None)

    def ids(self, response):
        return {row['id'] for row in response.data['results']}

    def test_public_list_has_open_and_confirmed_only(self):
        response = self.client.get('/api/tips/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(self.ids(response), {self.open_id, self.kyiv_id})
        row = next(r for r in response.data['results'] if r['id'] == self.kyiv_id)
        self.assertEqual(row['status'], 'confirmed')
        self.assertIn('latitude', row['place'])
        self.assertIsNone(row['my_vote'])
        self.assertFalse(row['is_author'])

    def test_city_filter(self):
        # той самий iexact, що й у /api/places/?city= (SQLite не вміє регістр кирилиці, тож як є)
        self.assertEqual(self.ids(self.client.get('/api/tips/', {'city': 'Львів'})), {self.open_id})

    def test_bbox_filter_is_google_to_url_value_order(self):
        # південь,захід,північ,схід навколо Львова
        response = self.client.get('/api/tips/', {'bbox': '49.80,23.95,49.90,24.10'})
        self.assertEqual(self.ids(response), {self.open_id})
        everywhere = self.client.get('/api/tips/', {'bbox': '44,22,53,41'})
        self.assertEqual(self.ids(everywhere), {self.open_id, self.kyiv_id})

    def test_bad_bbox_is_400(self):
        for bad in ('1,2,3', 'a,b,c,d', '49.9,23.9,49.8,24.1', '0,0,0,200'):
            with self.subTest(bad=bad):
                self.assertEqual(self.client.get('/api/tips/', {'bbox': bad}).status_code, status.HTTP_400_BAD_REQUEST)

    def test_mine_shows_every_status_for_the_author(self):
        self.as_user(self.author)
        mine = self.client.get('/api/tips/', {'mine': 'true'})
        self.assertEqual(self.ids(mine), {self.open_id, self.kyiv_id, self.gone_id})
        self.assertTrue(all(row['is_author'] for row in mine.data['results']))
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get('/api/tips/', {'mine': 'true'}).data['count'], 0)

    def test_my_vote_is_shown_to_the_voter(self):
        self.as_user(self.alice)
        row = next(r for r in self.client.get('/api/tips/').data['results'] if r['id'] == self.kyiv_id)
        self.assertEqual(row['my_vote'], 'confirm')
        self.assertEqual(row['confirmations'], 1)


class DeleteTipTests(TipFixtures):
    def test_only_staff_deletes(self):
        tip_id = self.add_tip().data['id']
        self.client.force_authenticate(None)
        self.assertEqual(self.client.delete(f'/api/tips/{tip_id}/').status_code, status.HTTP_401_UNAUTHORIZED)
        self.as_user(self.author)
        self.assertEqual(self.client.delete(f'/api/tips/{tip_id}/').status_code, status.HTTP_403_FORBIDDEN)
        self.as_user(self.staff)
        self.assertEqual(self.client.delete(f'/api/tips/{tip_id}/').status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Tip.objects.exists())

    def test_no_edit_endpoints(self):
        tip_id = self.add_tip().data['id']
        self.as_user(self.staff)
        self.assertEqual(
            self.client.patch(f'/api/tips/{tip_id}/', {'note': 'x'}, format='json').status_code,
            status.HTTP_405_METHOD_NOT_ALLOWED,
        )
