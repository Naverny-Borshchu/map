"""
Посторінкова видача не має ні губити записи, ні показувати їх двічі.

Звідки взявся цей файл. 17.09.2026 на проді /api/borsches/ віддавав на
14 сторінках 277 рядків — рівно стільки, скільки обіцяв `count`, — але лише
258 унікальних id. П'ятнадцять борщів приїжджали двічі (один аж на трьох
сторінках поспіль), тобто дев'ятнадцяти не бачив ніхто: ні застосунок, ні
генератор статичних сторінок, ні людина, яка гортала список до кінця.

Причина не в пагінації, а в сортуванні. `Borsch.Meta.ordering` був
['-overall_rating', 'name'], і цей ключ збігається у 172 записів з оцінкою
0.00. Кожна сторінка — окремий SQL-запит зі своїми LIMIT/OFFSET, а Postgres
при рівних ключах не зобов'язаний повертати рядки в тому самому порядку, що
й для сусіднього запиту. Вікна перекриваються — і частина рядків не потрапляє
в жодне.

Чому тест перевіряє саме контракт сортування, а не «покрути сторінки й
порахуй». Тести ходять по SQLite, а він при рівних ключах майже завжди віддає
рядки в порядку rowid — тобто поведінковий тест зеленів би й ДО виправлення, а
зелений тест, який не вміє впасти, гірший за відсутній. Тому нижче
перевіряється причина: останнє поле сортування мусить бути унікальним.
"""
from django.apps import apps
from django.test import TestCase

from core.models import Borsch, BorschCheck, BorschPhoto, FavoriteBorsch, Place, PlaceType, Review, Table, Tip, UserProfile

# Моделі, які віддаються списком через ViewSet із пагінацією.
PAGINATED_MODELS = [Borsch, Place, PlaceType, Review, UserProfile, FavoriteBorsch, Table, Tip, BorschPhoto, BorschCheck]


def _field(model, name):
    return model._meta.get_field(name.lstrip('-'))


class OrderingContractTests(TestCase):
    def test_ordering_ends_with_a_unique_field(self):
        """Хвіст сортування мусить бути унікальним — інакше сторінки попливуть."""
        for model in PAGINATED_MODELS:
            with self.subTest(model=model.__name__):
                ordering = list(model._meta.ordering or [])
                self.assertTrue(
                    ordering,
                    f'{model.__name__}.Meta.ordering порожній: без сортування '
                    'пагінація не визначена взагалі',
                )
                last = _field(model, ordering[-1])
                self.assertTrue(
                    last.unique or last.primary_key,
                    f'{model.__name__}.Meta.ordering закінчується на '
                    f'{ordering[-1]!r}, а це поле не унікальне. Додай у кінець '
                    "'id' — інакше при рівних ключах сторінки перекриються "
                    'і частина записів не потрапить у видачу.',
                )

    def test_every_model_with_a_viewset_is_covered_here(self):
        """
        Щоб новий список не з'явився повз цю перевірку: якщо в core додали
        модель, яку віддають сторінками, її треба внести в PAGINATED_MODELS.
        """
        known = {m.__name__ for m in PAGINATED_MODELS}
        listed = {
            m.__name__
            for m in apps.get_app_config('core').get_models()
            if m._meta.ordering
        }
        self.assertEqual(
            listed - known,
            set(),
            'Модель із власним сортуванням не перевіряється на стабільність '
            'пагінації — додай її в PAGINATED_MODELS.',
        )


class ViewsetOrderingTests(TestCase):
    """
    Контракт Meta.ordering не досить: get_queryset() у в'юсетах кличе власний
    order_by(), який його повністю замінює. Так і було до 14.11.2026:
    Borsch.Meta.ordering закінчувався на 'id', а BorschViewSet сортував
    '-overall_rating', 'name' без хвоста, і на проді з page_size=20 приходило
    282 рядки, але лише 253 унікальні борщі. SQLite цього не ловить (див.
    шапку файла), тож перевіряємо саме сортування запиту.
    """

    def _ordering(self, viewset_class, user=None, **params):
        from django.contrib.auth.models import AnonymousUser
        from rest_framework.request import Request
        from rest_framework.test import APIRequestFactory

        request = Request(APIRequestFactory().get('/', params))
        request.user = user or AnonymousUser()
        view = viewset_class(request=request, format_kwarg=None, action='list', kwargs={})
        queryset = view.get_queryset()
        return queryset.model, list(queryset.query.order_by or queryset.model._meta.ordering)

    def test_every_paginated_viewset_ends_its_ordering_with_a_unique_field(self):
        from django.contrib.auth.models import User
        from core import viewsets
        from core.views_photos import PhotoModerationViewSet
        from core.views_tips import TipViewSet

        staff = User.objects.create_user(username='staff', password='x', is_staff=True)
        member = User.objects.create_user(username='member', password='x')
        cases = [
            (viewsets.PlaceTypeViewSet, None),
            (viewsets.PlaceViewSet, None),
            (viewsets.BorschViewSet, None),
            (viewsets.ReviewViewSet, None),
            (viewsets.UserProfileViewSet, staff),
            (viewsets.FavoriteBorschViewSet, member),
            (viewsets.UserViewSet, staff),
            (TipViewSet, None),
            (PhotoModerationViewSet, staff),
        ]
        for viewset_class, user in cases:
            with self.subTest(viewset=viewset_class.__name__):
                model, ordering = self._ordering(viewset_class, user)
                self.assertTrue(ordering, f'{viewset_class.__name__}: сортування нема')
                last = _field(model, ordering[-1])
                self.assertTrue(
                    last.unique or last.primary_key,
                    f'{viewset_class.__name__} сортує {ordering}: останнє поле не '
                    "унікальне, сторінки перекриються. Додай у кінець 'id'.",
                )


class BorschPaginationTests(TestCase):
    """
    Поведінковий бік тієї самої історії. На SQLite він зеленів би й до
    виправлення (див. шапку файла), тому його роль — зафіксувати обіцянку:
    скільки записів пообіцяв `count`, стільки різних і має приїхати.
    """

    @classmethod
    def setUpTestData(cls):
        place_type = PlaceType.objects.create(code='CAFE', label='Кафе')
        place = Place.objects.create(
            name='Заклад',
            address='вулиця Тестова, 1',
            location_lat=50.45,
            location_lng=30.52,
            country='Україна',
            city='Київ',
            type=place_type,
        )
        # 45 борщів із однаковим ключем сортування: та сама назва й та сама
        # нульова оцінка. Саме така форма даних і зламала прод.
        for _ in range(45):
            Borsch.objects.create(
                place=place,
                name='Борщ',
                type_meat='other',
                price_uah=100,
                weight_grams=300,
            )

    def test_walking_every_page_returns_each_borsch_exactly_once(self):
        seen = []
        page = 1
        while True:
            response = self.client.get('/api/borsches/', {'page': page})
            self.assertEqual(response.status_code, 200)
            body = response.json()
            seen.extend(item['id'] for item in body['results'])
            if not body.get('next'):
                total = body['count']
                break
            page += 1
            self.assertLess(page, 50, 'пагінація не закінчується')

        self.assertEqual(len(seen), total)
        self.assertEqual(
            len(set(seen)),
            total,
            'один і той самий борщ приїхав двічі — сторінки перекрились',
        )
