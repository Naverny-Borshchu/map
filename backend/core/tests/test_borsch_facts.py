"""
Ціна й грамовка як факт з датою (core/facts.py).

Застосунок питає «Ціна досі 185 грн?» лише коли значення нема або його
бачили понад пів року тому. Для цього кожен запис ціни чи грамовки ставить
дату, а підтвердження без зміни значення теж її оновлює.
"""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from core.facts import FACT_MAX_AGE, needs_confirmation
from core.models import Borsch, Place, PlaceType, Review


def make_place():
    place_type, _ = PlaceType.objects.get_or_create(code='FACTS', defaults={'label': 'Кафе'})
    return Place.objects.create(
        name='Ватра', address='вул. Тестова, 1',
        location_lat=Decimal('50.450100'), location_lng=Decimal('30.523400'),
        country='Україна', city='Київ', type=place_type,
    )


def make_legacy_borsch(place, price='185.00', weight=0):
    """Запис, як до 14.11.2026: дат нема (None), невідома вага = 0."""
    borsch = Borsch.objects.create(
        place=place, name='Борщ', type_meat='beef',
        price_uah=Decimal(price), weight_grams=weight, photo_urls=[],
    )
    Borsch.objects.filter(pk=borsch.pk).update(price_confirmed_at=None, weight_confirmed_at=None)
    borsch.refresh_from_db()
    return borsch


class NeedsConfirmationRuleTests(TestCase):
    def test_missing_value_always_needs_confirmation(self):
        now = timezone.now()
        self.assertTrue(needs_confirmation(Decimal('0'), now, now))
        self.assertTrue(needs_confirmation(0, now, now))
        self.assertTrue(needs_confirmation(None, now, now))

    def test_unknown_date_needs_confirmation(self):
        self.assertTrue(needs_confirmation(Decimal('185'), None))

    def test_fresh_value_does_not(self):
        now = timezone.now()
        self.assertFalse(needs_confirmation(Decimal('185'), now - timedelta(days=30), now))
        self.assertFalse(needs_confirmation(350, now - FACT_MAX_AGE, now))

    def test_value_older_than_half_a_year_does(self):
        now = timezone.now()
        self.assertTrue(needs_confirmation(Decimal('185'), now - FACT_MAX_AGE - timedelta(days=1), now))


class ModelStampsFactsOnEveryPathTests(TestCase):
    """Адмінка, імпорт і shell пишуть через Borsch.save(), не через API."""

    def setUp(self):
        self.place = make_place()

    def test_new_borsch_with_values_gets_both_dates(self):
        borsch = Borsch.objects.create(
            place=self.place, name='Новий', price_uah=Decimal('150'), weight_grams=400,
        )
        self.assertIsNotNone(borsch.price_confirmed_at)
        self.assertIsNotNone(borsch.weight_confirmed_at)

    def test_new_borsch_with_unknown_weight_has_no_weight_date(self):
        borsch = Borsch.objects.create(
            place=self.place, name='Новий', price_uah=Decimal('150'), weight_grams=0,
        )
        self.assertIsNotNone(borsch.price_confirmed_at)
        self.assertIsNone(borsch.weight_confirmed_at)

    def test_changed_price_gets_a_date_untouched_weight_does_not(self):
        borsch = make_legacy_borsch(self.place, weight=300)
        borsch.price_uah = Decimal('190.00')
        borsch.save()
        borsch.refresh_from_db()
        self.assertIsNotNone(borsch.price_confirmed_at)
        self.assertIsNone(borsch.weight_confirmed_at)

    def test_same_value_saved_again_is_not_a_confirmation_by_itself(self):
        borsch = make_legacy_borsch(self.place)
        borsch.name = 'Борщ український'
        borsch.save()
        borsch.refresh_from_db()
        self.assertIsNone(borsch.price_confirmed_at)

    def test_value_set_to_zero_clears_the_date(self):
        borsch = Borsch.objects.create(
            place=self.place, name='Новий', price_uah=Decimal('150'), weight_grams=400,
        )
        borsch = Borsch.objects.get(pk=borsch.pk)
        borsch.weight_grams = 0
        borsch.save()
        borsch.refresh_from_db()
        self.assertIsNone(borsch.weight_confirmed_at)

    def test_rating_recalculation_does_not_touch_fact_dates(self):
        borsch = make_legacy_borsch(self.place)
        Review.objects.create(
            borsch=borsch, message='', rating_salt=8, rating_meat=8, rating_beet=8,
            rating_density=8, rating_aftertaste=8, rating_serving=8, overall_rating=8,
        )
        borsch.refresh_from_db()
        self.assertEqual(borsch.overall_rating, Decimal('8.0'))
        self.assertIsNone(borsch.price_confirmed_at)

    def test_update_fields_save_also_writes_the_new_date(self):
        borsch = make_legacy_borsch(self.place)
        borsch.price_uah = Decimal('200')
        borsch.save(update_fields=['price_uah'])
        borsch = Borsch.objects.get(pk=borsch.pk)
        self.assertIsNotNone(borsch.price_confirmed_at)


class FactsApiTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.place = make_place()
        self.borsch = make_legacy_borsch(self.place, price='185.00', weight=0)
        self.user = User.objects.create_user(username='taster', password='x')
        self.client.force_authenticate(self.user)

    def detail_url(self):
        return reverse('borsch-detail', kwargs={'pk': self.borsch.id})

    def confirm_url(self):
        return f'/api/borsches/{self.borsch.id}/confirm_facts/'

    # --- читання --------------------------------------------------------------

    def test_serializer_exposes_dates_and_the_ask_flags(self):
        self.client.force_authenticate(None)
        data = self.client.get(self.detail_url()).data
        self.assertIsNone(data['price_confirmed_at'])
        self.assertIsNone(data['weight_confirmed_at'])
        self.assertTrue(data['price_needs_confirmation'])
        self.assertTrue(data['weight_needs_confirmation'])

    def test_fresh_price_is_not_asked_again(self):
        Borsch.objects.filter(pk=self.borsch.pk).update(price_confirmed_at=timezone.now() - timedelta(days=10))
        data = self.client.get(self.detail_url()).data
        self.assertFalse(data['price_needs_confirmation'])
        self.assertTrue(data['weight_needs_confirmation'])  # грамовки нема

    def test_list_also_has_the_flags(self):
        data = self.client.get(reverse('borsch-list')).data['results'][0]
        self.assertIn('price_needs_confirmation', data)
        self.assertIn('weight_confirmed_at', data)

    # --- POST і PATCH ---------------------------------------------------------

    def test_creating_a_borsch_stamps_both_facts(self):
        response = self.client.post(reverse('borsch-list'), {
            'place': str(self.place.id), 'name': 'Зелений', 'type_meat': 'no_meat',
            'price_uah': '140.00', 'weight_grams': 300,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        created = Borsch.objects.get(pk=response.data['id'])
        self.assertIsNotNone(created.price_confirmed_at)
        self.assertIsNotNone(created.weight_confirmed_at)

    def test_patch_with_the_same_price_is_a_confirmation(self):
        response = self.client.patch(self.detail_url(), {'price_uah': '185.00'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertIsNotNone(self.borsch.price_confirmed_at)
        self.assertIsNone(self.borsch.weight_confirmed_at)
        # PATCH віддає борщ цілком, тож застосунок одразу бачить, що питати вже не треба
        self.assertEqual(response.data['id'], str(self.borsch.id))
        self.assertFalse(response.data['price_needs_confirmation'])
        self.assertTrue(response.data['weight_needs_confirmation'])

    def test_patch_filling_missing_weight(self):
        response = self.client.patch(self.detail_url(), {'weight_grams': 350}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.weight_grams, 350)
        self.assertIsNotNone(self.borsch.weight_confirmed_at)

    def test_patch_name_only_does_not_confirm_facts(self):
        # назву змінює лише staff (test_patch_identity.py)
        self.client.force_authenticate(User.objects.create_user(username='moder', password='x', is_staff=True))
        response = self.client.patch(self.detail_url(), {'name': 'Борщ з пампушками'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertIsNone(self.borsch.price_confirmed_at)

    def test_patch_cannot_blank_price_or_weight(self):
        for payload in ({'price_uah': 0}, {'price_uah': '-5'}, {'price_uah': None},
                        {'weight_grams': 0}, {'weight_grams': -1}, {'weight_grams': None}):
            with self.subTest(payload=payload):
                response = self.client.patch(self.detail_url(), payload, format='json')
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.price_uah, Decimal('185.00'))

    # --- confirm_facts --------------------------------------------------------

    def test_confirm_fills_a_missing_value(self):
        response = self.client.post(self.confirm_url(), {'weight_grams': 400}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['weight_grams'], 400)
        self.assertIsNotNone(response.data['weight_confirmed_at'])
        self.assertFalse(response.data['weight_needs_confirmation'])
        self.assertIsNone(response.data['price_confirmed_at'])  # ціну ніхто не підтверджував

    def test_confirm_replaces_a_stale_value(self):
        response = self.client.post(self.confirm_url(), {'price_uah': '210'}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.price_uah, Decimal('210.00'))
        self.assertIsNotNone(self.borsch.price_confirmed_at)

    def test_confirm_list_refreshes_only_that_date(self):
        old = timezone.now() - timedelta(days=300)
        Borsch.objects.filter(pk=self.borsch.pk).update(weight_grams=350, weight_confirmed_at=old)

        response = self.client.post(self.confirm_url(), {'confirm': ['price']}, format='json')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.price_uah, Decimal('185.00'))
        self.assertIsNotNone(self.borsch.price_confirmed_at)
        self.assertEqual(self.borsch.weight_confirmed_at, old)

    def test_confirm_true_refreshes_every_known_value_but_not_a_missing_one(self):
        response = self.client.post(self.confirm_url(), {'confirm': True}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertIsNotNone(self.borsch.price_confirmed_at)
        self.assertIsNone(self.borsch.weight_confirmed_at)
        self.assertEqual(self.borsch.weight_grams, 0)

    def test_confirm_true_with_a_new_value_for_the_other_fact(self):
        response = self.client.post(
            self.confirm_url(), {'confirm': True, 'weight_grams': 300}, format='json'
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.borsch.refresh_from_db()
        self.assertIsNotNone(self.borsch.price_confirmed_at)
        self.assertEqual(self.borsch.weight_grams, 300)

    def test_cannot_confirm_a_value_that_is_not_there(self):
        response = self.client.post(self.confirm_url(), {'confirm': ['weight']}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('confirm', response.data)
        self.borsch.refresh_from_db()
        self.assertIsNone(self.borsch.weight_confirmed_at)

    def test_confirm_never_blanks_a_value(self):
        for payload in ({'price_uah': 0}, {'price_uah': None}, {'price_uah': '-1'},
                        {'weight_grams': 0}, {'weight_grams': None}):
            with self.subTest(payload=payload):
                response = self.client.post(self.confirm_url(), payload, format='json')
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.price_uah, Decimal('185.00'))
        self.assertIsNone(self.borsch.price_confirmed_at)

    def test_nothing_to_do_is_a_400(self):
        for payload in ({}, {'confirm': False}):
            with self.subTest(payload=payload):
                response = self.client.post(self.confirm_url(), payload, format='json')
                self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_confirm_true_with_nothing_known_is_a_400(self):
        Borsch.objects.filter(pk=self.borsch.pk).update(price_uah=0)
        response = self.client.post(self.confirm_url(), {'confirm': True}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_bad_confirm_value_is_a_400(self):
        response = self.client.post(self.confirm_url(), {'confirm': ['colour']}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_typo_sized_values_are_rejected(self):
        response = self.client.post(self.confirm_url(), {'weight_grams': 350000}, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_anonymous_cannot_confirm(self):
        self.client.force_authenticate(None)
        response = self.client.post(self.confirm_url(), {'confirm': True}, format='json')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.borsch.refresh_from_db()
        self.assertIsNone(self.borsch.price_confirmed_at)
