"""
Уніфікація 14.11.2026: назви міст і країн, type_meat лише кодами, автор
борщу один раз обирає тип м'яса.

Міграції 0008 і 0009 перевіряються вперед і назад на точних значеннях з
проду (публічний API, 14.11.2026).
"""

from collections import Counter
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from core.geo import clean_place_text, normalize_city, normalize_country, normalize_place_location
from core.models import Borsch, Place, PlaceType

# (місто, країна): кількість, як на проді 14.11.2026
PROD_PLACES = {
    ('Berlin', 'Німеччина'): 1, ('Berlin', 'Україна'): 1, ('Lisboa', 'Україна'): 1,
    ('Tel Aviv-Yafo', 'Україна'): 1, ('Івано-Франківськ', 'Україна'): 8, ('Буковель', 'Україна'): 7,
    ('Витачів', 'Україна'): 1, ('Вінниця', 'Україна'): 13, ('Дніпро', 'Україна'): 6,
    ('Житомир', 'Україна'): 3, ('Запоріжжя', 'Україна'): 5, ("Кам'янець-Подільський", 'Україна'): 4,
    ('Київ', 'Україна'): 101, ('Кривий Ріг', 'Україна'): 4, ('Кропивницький', 'Україна'): 6,
    ('Луцьк', 'Україна'): 12, ('Львів', 'Україна'): 13, ('Миколаїв', 'Україна'): 5,
    ('Одеса', 'Україна'): 12, ('Полтава', 'Україна'): 9, ('Рівне', 'Україна'): 5,
    ('Ріга', 'Латвія'): 1, ('Суми', 'Україна'): 2, ('Тернопіль', 'Україна'): 14,
    ('Ужгород', 'Україна'): 8, ('Харків', 'Україна'): 11, ('Хмельницький', 'Україна'): 9,
    ('Черкаси', 'Україна'): 4, ('Чернівці', 'Україна'): 10, ('Чернігів', 'Україна'): 5,
    ('Чорна Тиса', 'Україна'): 1, ('Яремче', 'Україна'): 3,
}

# type_meat: кількість, як на проді 14.11.2026 (283 борщі)
PROD_MEAT = {
    'other': 175, 'Невідомо': 53, 'телятина': 13, 'pork': 5, 'свинина': 4, 'яловичина': 3,
    'курка': 3, 'beef': 3, 'інше': 3, 'no_meat': 3, 'Яловичина': 2, 'з телячими щоками': 1,
    'Свинячі ребра': 1, 'телячі реберцями та ': 1, "без м'яса": 1, 'ребро та квасоля': 1,
    'немає у меню': 1, 'chicken': 1, 'свиняча лопатка': 1, 'ребро копчене': 1, 'качка': 1,
    'з копчени реберцем': 1, 'свиняче ребро': 1, 'на яловичому бульйон': 1, 'свинняче ребро': 1,
    'з телятиною': 1, 'квасоля': 1,
}
EXPECTED_FEATURES = {
    'з телячими щоками', 'Свинячі ребра', 'телячі реберцями та', 'ребро та квасоля',
    'свиняча лопатка', 'ребро копчене', 'качка', 'з копчени реберцем',
    'свиняче ребро', 'на яловичому бульйон', 'свинняче ребро', 'з телятиною', 'квасоля',
}


# =============================================================================
# Нормалізатор
# =============================================================================

class GeoNormalizerTests(SimpleTestCase):
    def test_known_cities_from_any_spelling(self):
        cases = {
            'Kyiv': 'Київ', 'Kiev': 'Київ', 'київ': 'Київ', 'Lviv': 'Львів', 'Odessa': 'Одеса',
            'Odesa': 'Одеса', 'Kharkiv': 'Харків', 'Dnipro': 'Дніпро', 'Berlin': 'Берлін',
            'Lisboa': 'Лісабон', 'Lisbon': 'Лісабон', 'Tel Aviv-Yafo': 'Тель-Авів',
            'tel aviv': 'Тель-Авів', 'Tel Aviv – Yafo': 'Тель-Авів', 'Rīga': 'Ріга', 'Riga': 'Ріга',
            'Warszawa': 'Варшава', 'Warsaw': 'Варшава', 'Kraków': 'Краків', 'Krakow': 'Краків',
            'Praha': 'Прага', 'Prague': 'Прага', 'Wien': 'Відень', 'Vienna': 'Відень',
            'London': 'Лондон', 'Paris': 'Париж', 'Tallinn': 'Таллінн', 'Vilnius': 'Вільнюс',
            'Budapest': 'Будапешт', '  Kamianets-Podilskyi ': "Кам'янець-Подільський",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_city(raw), expected)

    def test_known_countries(self):
        cases = {
            'Ukraine': 'Україна', 'Germany': 'Німеччина', 'Deutschland': 'Німеччина',
            'Portugal': 'Португалія', 'Israel': 'Ізраїль', 'Latvia': 'Латвія', 'Poland': 'Польща',
            'Polska': 'Польща', 'Estonia': 'Естонія', 'Lithuania': 'Литва', 'Czechia': 'Чехія',
            'Austria': 'Австрія', 'UK': 'Велика Британія', 'France': 'Франція', 'Hungary': 'Угорщина',
            'україна': 'Україна',
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_country(raw), expected)

    def test_known_city_fixes_a_wrong_default_country(self):
        self.assertEqual(normalize_place_location('Berlin', 'Україна'), ('Берлін', 'Німеччина'))
        self.assertEqual(normalize_place_location('Tel Aviv-Yafo', 'Україна'), ('Тель-Авів', 'Ізраїль'))
        self.assertEqual(normalize_place_location('Lisboa', ''), ('Лісабон', 'Португалія'))
        self.assertEqual(normalize_place_location('Kyiv', 'Ukraine'), ('Київ', 'Україна'))

    def test_unknown_values_only_get_cleaned(self):
        self.assertEqual(
            normalize_place_location("  Кам’янка   Бузька ", ' Україна '), ("Кам'янка Бузька", 'Україна'),
        )
        self.assertEqual(normalize_place_location('Витачів', 'Україна'), ('Витачів', 'Україна'))
        self.assertEqual(normalize_place_location('Springfield', 'Narnia'), ('Springfield', 'Narnia'))
        for variant in ('’', 'ʼ', '‘', '`'):
            self.assertEqual(clean_place_text(f'Кам{variant}янець'), "Кам'янець")


class PlaceApiNormalizesTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username='u', password='x')
        self.staff = User.objects.create_user(username='s', password='x', is_staff=True)
        self.client.force_authenticate(self.user)

    def create(self, **over):
        body = {'name': 'Burgermeister', 'address': 'Oberbaumstr. 8', 'city': 'Berlin',
                'country': 'Україна', 'location_lat': 52.5, 'location_lng': 13.44}
        body.update(over)
        return self.client.post(reverse('place-list'), body, format='json')

    def test_create_normalizes_city_and_country(self):
        response = self.create()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        place = Place.objects.get(pk=response.data['id'])
        self.assertEqual((place.city, place.country), ('Берлін', 'Німеччина'))
        self.assertEqual(response.data['city'], 'Берлін')

    def test_google_path_normalizes_too(self):
        response = self.create(google_place_id='ChIJN1t_tDeuEmsRUsoyG83frY4', city='Tel Aviv-Yafo')
        place = Place.objects.get(pk=response.data['id'])
        self.assertEqual((place.city, place.country), ('Тель-Авів', 'Ізраїль'))

    def test_tip_with_a_new_place_normalizes(self):
        response = self.client.post('/api/tips/', {'new_place': {
            'name': 'Tasca', 'address': 'Rua 1', 'city': 'Lisbon', 'country': 'Portugal',
            'location_lat': 38.71, 'location_lng': -9.14,
        }}, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertEqual(response.data['place']['city'], 'Лісабон')
        self.assertEqual(Place.objects.get(pk=response.data['place']['id']).country, 'Португалія')

    def test_unknown_city_is_kept_but_cleaned(self):
        response = self.create(city="  Кам’янка  Бузька ", country='Україна', name='Кафе')
        self.assertEqual(Place.objects.get(pk=response.data['id']).city, "Кам'янка Бузька")

    def test_staff_update_normalizes_and_fixes_the_country(self):
        place = Place.objects.create(
            name='X', address='a', location_lat=1, location_lng=1, country='Україна', city='Київ',
        )
        self.client.force_authenticate(self.staff)
        url = reverse('place-detail', kwargs={'pk': place.id})
        self.assertEqual(self.client.patch(url, {'city': 'Riga'}, format='json').status_code, 200)
        place.refresh_from_db()
        self.assertEqual((place.city, place.country), ('Ріга', 'Латвія'))
        self.client.patch(url, {'country': 'Latvia'}, format='json')
        place.refresh_from_db()
        self.assertEqual(place.country, 'Латвія')
        self.client.patch(url, {'city': 'Яворів'}, format='json')
        place.refresh_from_db()
        self.assertEqual((place.city, place.country), ('Яворів', 'Латвія'))  # невідоме місто країну не чіпає

    def test_city_filter_accepts_any_spelling(self):
        self.create()
        self.client.force_authenticate(None)
        response = self.client.get(reverse('place-list'), {'city': 'Berlin'})
        self.assertEqual(response.data['count'], 1)


# =============================================================================
# Міграції 0008 і 0009 на точних значеннях з проду
# =============================================================================

class MigrationTestCase(TransactionTestCase):
    """Схема в стані `start`, дані через історичні моделі, далі вперед і назад."""

    start = None

    def setUp(self):
        self.go(self.start)

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def go(self, target):
        executor = MigrationExecutor(connection)
        executor.migrate([('core', target)])
        return executor.loader.project_state([('core', target)]).apps


class PlaceCitiesMigrationTests(MigrationTestCase):
    start = '0007_borsch_creator_dish_features'

    def seed(self, apps):
        Place = apps.get_model('core', 'Place')
        rows = []
        for (city, country), count in PROD_PLACES.items():
            for index in range(count):
                rows.append(Place(
                    name=f'{city} {index}', address='a', location_lat=Decimal('50'),
                    location_lng=Decimal('30'), city=city, country=country,
                ))
        # варіант апострофа, якого на проді нема, але правило його виправляє
        rows.append(Place(name='Криве', address='a', location_lat=1, location_lng=1,
                          city='Кам’янець-Подільський', country=' Україна '))
        Place.objects.bulk_create(rows)
        return Counter((p.city, p.country) for p in rows)

    def test_forward_and_back(self):
        apps = self.go(self.start)
        before = self.seed(apps)
        before_rows = {
            p.pk: (p.city, p.country) for p in apps.get_model('core', 'Place').objects.all()
        }

        apps = self.go('0008_unify_place_cities')
        Place = apps.get_model('core', 'Place')
        Backup = apps.get_model('core', 'DataFixBackup')
        after = Counter(Place.objects.values_list('city', 'country'))
        self.assertEqual(after[('Тель-Авів', 'Ізраїль')], 1)
        self.assertEqual(after[('Берлін', 'Німеччина')], 2)
        self.assertEqual(after[('Лісабон', 'Португалія')], 1)
        self.assertEqual(after[("Кам'янець-Подільський", 'Україна')], 5)
        for bad in ('Berlin', 'Lisboa', 'Tel Aviv-Yafo', 'Кам’янець-Подільський'):
            self.assertFalse(Place.objects.filter(city=bad).exists())
        self.assertEqual(after[('Київ', 'Україна')], 101)
        self.assertEqual(after[('Ріга', 'Латвія')], 1)
        # змінилось лише 5 закладів: 4 з проду + доданий варіант апострофа
        self.assertEqual(Backup.objects.values('object_id').distinct().count(), 5)

        # пізніша ручна правка не перетирається відкатом
        berlin = Place.objects.filter(city='Берлін', country='Німеччина').first()
        Place.objects.filter(pk=berlin.pk).update(city='Берлін-Кройцберг')

        apps = self.go(self.start)
        Place = apps.get_model('core', 'Place')
        restored = {p.pk: (p.city, p.country) for p in Place.objects.all()}
        self.assertEqual(restored[berlin.pk][0], 'Берлін-Кройцберг')
        restored[berlin.pk] = (before_rows[berlin.pk][0], restored[berlin.pk][1])
        self.assertEqual(restored, before_rows)
        self.assertEqual(Counter(restored.values()), before)
        self.assertFalse(apps.get_model('core', 'DataFixBackup').objects.exists())


class TypeMeatMigrationTests(MigrationTestCase):
    start = '0008_unify_place_cities'

    def seed(self, apps):
        Place = apps.get_model('core', 'Place')
        Borsch = apps.get_model('core', 'Borsch')
        place = Place.objects.create(name='Заклад', address='a', location_lat=1, location_lng=1,
                                     country='Україна', city='Київ')
        rows = [
            Borsch(place=place, name=f'{value} {index}', type_meat=value, price_uah=0, weight_grams=0)
            for value, count in PROD_MEAT.items() for index in range(count)
        ]
        Borsch.objects.bulk_create(rows)
        self.assertEqual(len(rows), 283)

    def test_forward_counts_features_constraint_and_back(self):
        apps = self.go(self.start)
        self.seed(apps)
        before = {
            b.pk: (b.type_meat, b.dish_features)
            for b in apps.get_model('core', 'Borsch').objects.all()
        }
        self.assertEqual(Counter(v[0] for v in before.values()), Counter(PROD_MEAT))

        apps = self.go('0009_type_meat_codes')
        Borsch = apps.get_model('core', 'Borsch')
        Backup = apps.get_model('core', 'DataFixBackup')
        totals = Counter(Borsch.objects.values_list('type_meat', flat=True))
        self.assertEqual(totals, Counter({'other': 234, 'beef': 25, 'pork': 15, 'no_meat': 5, 'chicken': 4}))
        changed = Counter(
            Backup.objects.filter(field='type_meat').values_list('new_value', flat=True)
        )
        self.assertEqual(changed, Counter({'other': 59, 'beef': 22, 'pork': 10, 'chicken': 3, 'no_meat': 2}))
        features = set(Borsch.objects.exclude(dish_features=None).values_list('dish_features', flat=True))
        self.assertEqual(features, EXPECTED_FEATURES)
        self.assertEqual(Borsch.objects.exclude(dish_features=None).count(), 13)
        mapped = {old: new for old, new in Backup.objects.filter(field='type_meat')
                  .values_list('old_value', 'new_value')}
        self.assertEqual(mapped['Невідомо'], 'other')
        self.assertEqual(mapped['телятина'], 'beef')
        self.assertEqual(mapped['з копчени реберцем'], 'pork')
        self.assertEqual(mapped['квасоля'], 'no_meat')
        self.assertEqual(mapped['немає у меню'], 'other')
        self.assertIsNone(Borsch.objects.get(pk=[pk for pk, v in before.items() if v[0] == 'немає у меню'][0]).dish_features)
        self.assertEqual(mapped['качка'], 'other')
        self.assertEqual(mapped["без м'яса"], 'no_meat')
        self.assertEqual(mapped['телячі реберцями та '], 'beef')

        # обмеження: вільного тексту більше не вставити
        apps = self.go('0010_type_meat_check_constraint')
        Borsch = apps.get_model('core', 'Borsch')
        some = Borsch.objects.first()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Borsch.objects.filter(pk=some.pk).update(type_meat='Невідомо')
        # пізніша ручна правка
        duck = Borsch.objects.get(dish_features='качка')
        Borsch.objects.filter(pk=duck.pk).update(type_meat='chicken')

        # назад: обмеження знімається, значення точно як були (крім правленого руками)
        apps = self.go(self.start)
        Borsch = apps.get_model('core', 'Borsch')
        after = {b.pk: (b.type_meat, b.dish_features) for b in Borsch.objects.all()}
        self.assertEqual(after[duck.pk], ('chicken', None))
        after[duck.pk] = before[duck.pk]
        self.assertEqual(after, before)
        self.assertFalse(
            apps.get_model('core', 'DataFixBackup').objects.filter(migration='0009_type_meat_codes').exists()
        )


class TypeMeatConstraintTests(TestCase):
    def test_only_codes_fit(self):
        place = Place.objects.create(name='X', address='a', location_lat=1, location_lng=1,
                                     country='Україна', city='Київ')
        for code in ('no_meat', 'chicken', 'pork', 'beef', 'other'):
            Borsch.objects.create(place=place, name=code, type_meat=code, price_uah=0, weight_grams=0)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Borsch.objects.create(place=place, name='x', type_meat='телятина', price_uah=0, weight_grams=0)


# =============================================================================
# Автор один раз обирає тип м'яса
# =============================================================================

class CreatorMeatTypeTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.place_type = PlaceType.objects.create(code='M', label='Кафе')
        self.place = Place.objects.create(
            name='Ватра', address='a', location_lat=Decimal('49.84'), location_lng=Decimal('24.03'),
            country='Україна', city='Львів', type=self.place_type,
        )
        self.creator = User.objects.create_user(username='creator', password='x')
        self.other = User.objects.create_user(username='other', password='x')
        self.staff = User.objects.create_user(username='moder', password='x', is_staff=True)

    def create_borsch(self, user=None, **body):
        self.client.force_authenticate(user or self.creator)
        response = self.client.post(reverse('borsch-list'), {
            'place': str(self.place.id), 'name': 'Борщ дня', **body,
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        return Borsch.objects.get(pk=response.data['id'])

    def patch(self, borsch, body, user):
        self.client.force_authenticate(user)
        return self.client.patch(reverse('borsch-detail', kwargs={'pk': borsch.id}), body, format='json')

    def card(self, borsch, user=None):
        self.client.force_authenticate(user)
        return self.client.get(reverse('borsch-detail', kwargs={'pk': borsch.id})).data

    def test_create_remembers_the_creator(self):
        borsch = self.create_borsch()
        self.assertEqual(borsch.created_by, self.creator)
        self.assertEqual(borsch.type_meat, 'other')

    def test_flags_for_each_viewer(self):
        borsch = self.create_borsch()
        anonymous = self.card(borsch)
        self.assertFalse(anonymous['created_by_me'])
        self.assertFalse(anonymous['meat_editable'])
        mine = self.card(borsch, self.creator)
        self.assertTrue(mine['created_by_me'])
        self.assertTrue(mine['meat_editable'])
        theirs = self.card(borsch, self.other)
        self.assertFalse(theirs['created_by_me'])
        self.assertFalse(theirs['meat_editable'])
        self.assertTrue(self.card(borsch, self.staff)['meat_editable'])
        # і в списку теж
        self.client.force_authenticate(self.creator)
        row = self.client.get(reverse('borsch-list')).data['results'][0]
        self.assertTrue(row['created_by_me'])
        self.assertTrue(row['meat_editable'])
        self.assertNotIn('created_by', row)

    def test_creator_sets_the_meat_once(self):
        borsch = self.create_borsch()
        response = self.patch(borsch, {'type_meat': 'pork'}, self.creator)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        self.assertEqual(response.data['type_meat'], 'pork')
        self.assertTrue(response.data['created_by_me'])
        self.assertFalse(response.data['meat_editable'])
        again = self.patch(borsch, {'type_meat': 'beef'}, self.creator)
        self.assertEqual(again.status_code, status.HTTP_403_FORBIDDEN)
        borsch.refresh_from_db()
        self.assertEqual(borsch.type_meat, 'pork')

    def test_not_the_creator_gets_403(self):
        borsch = self.create_borsch()
        response = self.patch(borsch, {'type_meat': 'pork'}, self.other)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn('type_meat', response.data['detail'])
        borsch.refresh_from_db()
        self.assertEqual(borsch.type_meat, 'other')

    def test_creator_cannot_change_a_meat_that_is_not_other(self):
        borsch = self.create_borsch(type_meat='chicken')
        response = self.patch(borsch, {'type_meat': 'pork'}, self.creator)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_creator_only_with_type_meat_alone_and_a_specific_code(self):
        borsch = self.create_borsch()
        for body in ({'type_meat': 'pork', 'name': 'Інша назва'},
                     {'type_meat': 'pork', 'price_uah': 185},
                     {'type_meat': 'other'}, {'type_meat': 'fish'}, {'type_meat': ''}):
            with self.subTest(body=body):
                self.assertEqual(self.patch(borsch, body, self.creator).status_code, status.HTTP_403_FORBIDDEN)
        borsch.refresh_from_db()
        self.assertEqual((borsch.type_meat, borsch.name), ('other', 'Борщ дня'))

    def test_old_borsch_without_a_creator_stays_staff_only(self):
        old = Borsch.objects.create(place=self.place, name='Старий', price_uah=0, weight_grams=0)
        self.assertEqual(self.patch(old, {'type_meat': 'pork'}, self.creator).status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(self.card(old, self.creator)['meat_editable'])

    def test_staff_can_always_change_it(self):
        borsch = self.create_borsch(type_meat='chicken')
        self.assertEqual(self.patch(borsch, {'type_meat': 'beef'}, self.staff).status_code, status.HTTP_200_OK)
        self.assertEqual(self.patch(borsch, {'type_meat': 'other'}, self.staff).status_code, status.HTTP_200_OK)

    def test_facts_patch_stays_open_for_everyone(self):
        borsch = self.create_borsch()
        self.assertEqual(self.patch(borsch, {'price_uah': 185}, self.other).status_code, status.HTTP_200_OK)

    def test_table_inline_borsch_has_the_host_as_creator(self):
        self.client.force_authenticate(self.creator)
        response = self.client.post('/api/tables/', {
            'place': str(self.place.id), 'borsches': [{'name': 'Новий зі столу'}],
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertEqual(Borsch.objects.get(name='Новий зі столу').created_by, self.creator)

    def test_dish_features_are_read_from_the_model(self):
        borsch = Borsch.objects.create(place=self.place, name='З ребром', price_uah=0, weight_grams=0,
                                       dish_features='свиняче ребро')
        self.assertEqual(self.card(borsch)['dish_features'], 'свиняче ребро')
        plain = Borsch.objects.create(place=self.place, name='Простий', price_uah=0, weight_grams=0)
        self.assertEqual(self.card(plain)['dish_features'], '')
