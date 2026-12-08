"""
NAV-228: двійники Борщу й нові назви. Черга BorschCheck, рішення сторожа,
злиття двійника в наявний Борщ, скасування злиття, перейменування.

Привід: 24.11.2026 у «Глеку» Стіл створив другий Борщ, бо назва в меню
відрізнялась від назви на мапі («з грибами та мʼясною пампушкою» проти
«з м‘ясною пампушкою»).
"""

import io
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.contrib.auth.models import Permission, User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from core.auth_service import issue_token
from core.borsch_merge import MERGE_FLAG_REASON, MergeRefused, merge_borsch, merged_target_id, unmerge
from core.models import (
    Borsch, BorschCheck, BorschPhoto, FavoriteBorsch, Place, PlaceType, Review, Table, TableBorsch,
)
from core.photo_moderation import decide as decide_photo

SCORE_FIELDS = (
    'rating_salt', 'rating_meat', 'rating_beet', 'rating_density',
    'rating_aftertaste', 'rating_serving', 'overall_rating',
)
OLD_PHOTOS = [
    '/photos/hlek-spravzhniy-kyyivskyy-borshch-z-myasnoyu-pampushkoyu/1.jpg',
    '/photos/hlek-spravzhniy-kyyivskyy-borshch-z-myasnoyu-pampushkoyu/2.jpg',
]
OLD_NAME = 'Справжній київський борщ з м‘ясною пампушкою'
NEW_NAME = 'Справжній київський борщ з грибами та мʼясною пампушкою'


def scores(value=8):
    return {field: value for field in SCORE_FIELDS}


def jpeg():
    buffer = io.BytesIO()
    Image.new('RGB', (8, 8), (155, 27, 48)).save(buffer, format='JPEG')
    return buffer.getvalue()


@override_settings(BORSCH_CHECK_SETTLE_MINUTES=0, PHOTO_MODERATION=True, MEDIA_URL='/media/')
class CheckBase(APITestCase):
    def setUp(self):
        cache.clear()
        self.root = Path(tempfile.mkdtemp(prefix='nb-borsch-checks-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.media = self.root / 'media'
        self.pending = self.root / 'pending'
        files = override_settings(MEDIA_ROOT=str(self.media), PENDING_PHOTOS_ROOT=self.pending)
        files.enable()
        self.addCleanup(files.disable)

        self.place_type = PlaceType.objects.create(code='UA', label='Ресторан української кухні')
        self.place = self._place('Глек')
        self.other_place = self._place('Сусіди')
        self.old = Borsch.objects.create(
            place=self.place, name=OLD_NAME, type_meat='no_meat',
            price_uah=Decimal('189.00'), weight_grams=350, photo_urls=list(OLD_PHOTOS),
        )
        Borsch.objects.filter(pk=self.old.pk).update(created_at=timezone.now() - timedelta(days=900))
        self.old.refresh_from_db()
        self.legacy_review = Review.objects.create(borsch=self.old, message='', **scores(9))

        self.host = User.objects.create_user(username='host', password='x')
        self.alice = User.objects.create_user(username='alice', password='x')
        self.bob = User.objects.create_user(username='bob', password='x')
        self.staff = User.objects.create_user(username='moder', password='x', is_staff=True)
        self.guard = User.objects.create_user(username='photo-guard')
        self.guard.user_permissions.add(
            Permission.objects.get(codename='moderate_photos'),
            Permission.objects.get(codename='moderate_borsches'),
        )
        self.guard_token, self.guard_key = issue_token(self.guard, 'photo-guard')

    def _place(self, name):
        return Place.objects.create(
            name=name, address='вулиця Велика Житомирська, 6, Київ',
            location_lat=Decimal('50.456041'), location_lng=Decimal('30.518227'),
            country='Україна', city='Київ', type=self.place_type,
        )

    # --- помічники --------------------------------------------------------------

    def as_user(self, user):
        self.client.force_authenticate(user)

    def as_guard(self, method, url, data=None):
        self.client.force_authenticate(None)
        return getattr(self.client, method)(
            url, data or {}, format='json', HTTP_AUTHORIZATION=f'Service {self.guard_key}',
        )

    def queue(self, **params):
        query = '&'.join(f'{k}={v}' for k, v in {'status': 'pending', **params}.items())
        response = self.as_guard('get', f'/api/borsch-checks/?{query}')
        self.assertEqual(response.status_code, 200, response.content)
        return response.data['results']

    def decide(self, check_id, decision, **extra):
        return self.as_guard('post', f'/api/borsch-checks/{check_id}/decide/', {'decision': decision, **extra})

    def table_with_new_name(self, name=NEW_NAME, price=390, weight=430):
        """Як у «Глеку»: Стіл із новою назвою, три оцінки, Стіл закрито."""
        self.as_user(self.host)
        response = self.client.post('/api/tables/', {
            'place': str(self.place.id),
            'borsches': [{'name': name, 'price_uah': price, 'weight_grams': weight, 'type_meat': 'no_meat'}],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        code = response.data['code']
        for user, value in ((self.host, 9), (self.alice, 9), (self.bob, 10)):
            self.as_user(user)
            rated = self.client.post(f'/api/tables/{code}/reviews/', {'position': 1, **scores(value)}, format='json')
            self.assertEqual(rated.status_code, 201, rated.content)
        new = Borsch.objects.get(place=self.place, name=name)
        return code, new

    def close(self, code):
        self.as_user(self.host)
        self.assertEqual(self.client.post(f'/api/tables/{code}/close/').status_code, 200)
        self.client.force_authenticate(None)


# =============================================================================
# Черга: новий Борщ у закладі з іншими
# =============================================================================

class EnqueueTests(CheckBase):
    def test_new_borsch_next_to_others_is_queued(self):
        new = Borsch.objects.create(place=self.place, name='Борщ зелений', price_uah=0, weight_grams=0)
        check = BorschCheck.objects.get(subject_id=new.id)
        self.assertEqual((check.kind, check.status, check.borsch, check.place), ('new', 'pending', new, self.place))
        self.assertEqual(check.subject_name, 'Борщ зелений')

    def test_first_borsch_of_a_venue_is_not_queued(self):
        Borsch.objects.create(place=self.other_place, name='Єдиний', price_uah=0, weight_grams=0)
        self.assertFalse(BorschCheck.objects.filter(place=self.other_place).exists())

    def test_a_table_with_a_new_name_queues_the_new_borsch(self):
        _, new = self.table_with_new_name()
        self.assertTrue(BorschCheck.objects.filter(subject_id=new.id, kind='new', status='pending').exists())

    def test_existing_name_on_a_table_creates_nothing(self):
        self.as_user(self.host)
        response = self.client.post('/api/tables/', {
            'place': str(self.place.id), 'borsches': [{'name': OLD_NAME.upper()}],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Borsch.objects.filter(place=self.place).count(), 1)
        self.assertFalse(BorschCheck.objects.exists())


# =============================================================================
# Черга для сторожа: права і «вже можна дивитись»
# =============================================================================

class QueueTests(CheckBase):
    def test_only_moderators_see_the_queue(self):
        self.as_user(self.alice)
        self.assertEqual(self.client.get('/api/borsch-checks/').status_code, 403)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get('/api/borsch-checks/').status_code, (401, 403))
        self.as_user(self.staff)
        self.assertEqual(self.client.get('/api/borsch-checks/').status_code, 200)

    def test_photo_guard_without_the_new_right_is_refused(self):
        photo_only = User.objects.create_user(username='old-guard')
        photo_only.user_permissions.add(Permission.objects.get(codename='moderate_photos'))
        _, key = issue_token(photo_only, 'old')
        self.client.force_authenticate(None)
        response = self.client.get('/api/borsch-checks/', HTTP_AUTHORIZATION=f'Service {key}')
        self.assertEqual(response.status_code, 403)

    def test_item_carries_the_borsch_and_every_other_borsch_of_the_venue(self):
        code, new = self.table_with_new_name()
        self.close(code)
        [item] = self.queue()
        self.assertEqual(item['kind'], 'new')
        self.assertEqual(item['borsch']['id'], str(new.id))
        self.assertEqual(item['borsch']['name'], NEW_NAME)
        self.assertEqual(item['borsch']['price_uah'], '390.00')
        self.assertEqual(item['borsch']['rating_count'], 3)
        self.assertEqual(item['place']['name'], 'Глек')
        self.assertEqual([o['id'] for o in item['others']], [str(self.old.id)])
        self.assertEqual(item['others'][0]['photo_count'], 2)
        self.assertIsNone(item['wait'])

    def test_open_table_waits(self):
        code, new = self.table_with_new_name()
        [item] = self.queue()
        self.assertEqual(item['wait'], 'table_open')
        self.assertEqual(self.queue(ready=1), [])
        self.close(code)
        self.assertEqual(len(self.queue(ready=1)), 1)

    def test_a_fresh_borsch_settles_first(self):
        with self.settings(BORSCH_CHECK_SETTLE_MINUTES=10):
            Borsch.objects.create(place=self.place, name='Інший', price_uah=0, weight_grams=0)
            [item] = self.queue()
            self.assertEqual(item['wait'], 'settling')
            self.assertEqual(self.queue(ready=1), [])

    def test_photo_under_review_waits(self):
        new = Borsch.objects.create(place=self.place, name='Інший', price_uah=0, weight_grams=0)
        self.as_user(self.alice)
        upload = self.client.post(
            f'/api/borsches/{new.id}/upload_photo/',
            {'photo': SimpleUploadedFile('b.jpg', jpeg(), content_type='image/jpeg')}, format='multipart',
        )
        self.assertEqual(upload.status_code, 202, upload.content)
        [item] = self.queue()
        self.assertEqual(item['wait'], 'photos_pending')


# =============================================================================
# Рішення про новий Борщ
# =============================================================================

class DecideNewTests(CheckBase):
    def test_glek_twin_merges_into_the_old_borsch_with_the_menu_name(self):
        code, new = self.table_with_new_name()
        self.close(code)
        [item] = self.queue(ready=1)
        response = self.decide(item['id'], 'merge', into=str(self.old.id), keep_name='new',
                               reason='Той самий Борщ, у меню нова назва', verdict={'same_as': str(self.old.id)})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual((response.data['status'], response.data['merged_into']), ('merged', str(self.old.id)))

        self.assertFalse(Borsch.objects.filter(pk=new.id).exists())
        self.old.refresh_from_db()
        self.assertEqual(self.old.name, NEW_NAME)
        # ціна й грамовка з меню сьогодні свіжіші за каталог 2023 року
        self.assertEqual((self.old.price_uah, self.old.weight_grams), (Decimal('390.00'), 430))
        self.assertIsNotNone(self.old.price_confirmed_at)
        self.assertEqual(self.old.photo_urls, OLD_PHOTOS)
        self.assertEqual(Review.objects.filter(borsch=self.old).count(), 4)
        # рейтинг перераховано: (9 каталог + 9 + 9 + 10) / 4 = 9,25 → 9,2
        # (core.ratings._quantize округлює до парного, як Decimal за замовчуванням)
        self.assertEqual(self.old.overall_rating, Decimal('9.2'))
        # Стіл тепер показує старий Борщ
        self.assertEqual(TableBorsch.objects.get(table__code=code).borsch_id, self.old.id)
        results = self.client.get(f'/api/tables/{code}/results/').data
        self.assertEqual(results['borsches'][0]['borsch']['id'], str(self.old.id))

        check = BorschCheck.objects.get(pk=item['id'])
        self.assertEqual((check.status, check.decided_by, check.merged_into_ref), ('merged', 'ai', self.old.id))
        self.assertIsNone(check.borsch_id)

    def test_old_links_lead_to_the_borsch_it_was_merged_into(self):
        code, new = self.table_with_new_name()
        self.close(code)
        [item] = self.queue(ready=1)
        self.decide(item['id'], 'merge', into=str(self.old.id))

        response = self.client.get(f'/api/borsches/{new.id}/')
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response['Location'], f'/api/borsches/{self.old.id}/')
        self.assertEqual(response.data['merged_into'], str(self.old.id))
        followed = self.client.get(f'/api/borsches/{new.id}/', follow=True)
        self.assertEqual(followed.data['id'], str(self.old.id))
        self.assertEqual(merged_target_id(new.id), self.old.id)

        # фото й оцінка зі старої відкритої сторінки йдуть у той самий Борщ
        self.as_user(self.alice)
        upload = self.client.post(
            f'/api/borsches/{new.id}/upload_photo/',
            {'photo': SimpleUploadedFile('b.jpg', jpeg(), content_type='image/jpeg')}, format='multipart',
        )
        self.assertEqual(upload.status_code, 202, upload.content)
        self.assertEqual(BorschPhoto.objects.get(pk=upload.data['photo_id']).borsch_id, self.old.id)
        review = self.client.post('/api/reviews/', {'borsch': str(new.id), 'message': '', **scores(7)}, format='json')
        self.assertEqual(review.status_code, 201, review.content)
        self.assertEqual(Review.objects.get(pk=review.data['id']).borsch_id, self.old.id)

    def test_unknown_id_is_still_404(self):
        self.assertEqual(self.client.get('/api/borsches/00000000-0000-0000-0000-000000000000/').status_code, 404)

    def test_distinct_keeps_both(self):
        new = Borsch.objects.create(place=self.place, name='Борщ зелений зі щавлем', price_uah=0, weight_grams=0)
        check = BorschCheck.objects.get(subject_id=new.id)
        response = self.decide(check.id, 'distinct', reason='Зелений борщ: інша страва')
        self.assertEqual((response.status_code, response.data['status']), (200, 'distinct'))
        self.assertTrue(Borsch.objects.filter(pk=new.id).exists())
        self.assertEqual(self.decide(check.id, 'distinct').status_code, 409)

    def test_unsure_is_left_for_a_person(self):
        new = Borsch.objects.create(place=self.place, name='Борщ', price_uah=0, weight_grams=0)
        check = BorschCheck.objects.get(subject_id=new.id)
        response = self.decide(check.id, 'unsure', verdict={'same_as': str(self.old.id), 'confidence': 0.6})
        self.assertEqual(response.data['status'], 'unsure')
        self.assertTrue(Borsch.objects.filter(pk=new.id).exists())

    def test_merge_waits_for_an_open_table(self):
        code, new = self.table_with_new_name()
        check = BorschCheck.objects.get(subject_id=new.id)
        response = self.decide(check.id, 'merge', into=str(self.old.id))
        self.assertEqual((response.status_code, response.data['code']), (409, 'table_open'))
        check.refresh_from_db()
        self.assertEqual(check.status, 'pending')
        self.assertTrue(Borsch.objects.filter(pk=new.id).exists())

    def test_merge_refuses_two_borsch_of_the_same_table(self):
        new = Borsch.objects.create(place=self.place, name='Двійник', price_uah=0, weight_grams=0)
        self.as_user(self.host)
        response = self.client.post('/api/tables/', {
            'place': str(self.place.id), 'borsches': [{'id': str(self.old.id)}, {'id': str(new.id)}],
        }, format='json')
        code = response.data['code']
        self.close(code)
        check = BorschCheck.objects.get(subject_id=new.id)
        response = self.decide(check.id, 'merge', into=str(self.old.id))
        self.assertEqual((response.status_code, response.data['code']), (409, 'same_table'))

    def test_merge_needs_a_borsch_of_the_same_venue(self):
        foreign = Borsch.objects.create(place=self.other_place, name='Чужий', price_uah=0, weight_grams=0)
        new = Borsch.objects.create(place=self.place, name='Двійник', price_uah=0, weight_grams=0)
        check = BorschCheck.objects.get(subject_id=new.id)
        self.assertEqual(self.decide(check.id, 'merge', into=str(foreign.id)).status_code, 400)
        self.assertEqual(self.decide(check.id, 'merge').status_code, 400)
        self.assertEqual(self.decide(check.id, 'merge', into=str(new.id)).status_code, 400)
        self.assertEqual(self.decide(check.id, 'approve').status_code, 400)

    def test_borsch_deleted_meanwhile(self):
        new = Borsch.objects.create(place=self.place, name='Двійник', price_uah=0, weight_grams=0)
        check = BorschCheck.objects.get(subject_id=new.id)
        new.delete()
        response = self.decide(check.id, 'distinct')
        self.assertEqual((response.status_code, response.data['code']), (409, 'gone'))
        check.refresh_from_db()
        self.assertEqual(check.status, 'gone')


# =============================================================================
# Злиття і скасування
# =============================================================================

class MergeTests(CheckBase):
    def _twin(self, **fields):
        data = {'name': 'Двійник', 'price_uah': 0, 'weight_grams': 0, **fields}
        return Borsch.objects.create(place=self.place, **data)

    def test_same_person_rated_both_keeps_the_newer(self):
        twin = self._twin()
        older = Review.objects.create(borsch=self.old, user=self.alice, message='', **scores(4))
        newer = Review.objects.create(borsch=twin, user=self.alice, message='', **scores(10))
        Review.objects.filter(pk=older.pk).update(created_at=timezone.now() - timedelta(days=30))
        check = merge_borsch(twin.id, self.old.id, decided_by='test')
        older.refresh_from_db()
        newer.refresh_from_db()
        self.assertEqual((older.is_flagged, older.moderation_reason), (True, MERGE_FLAG_REASON))
        self.assertFalse(newer.is_flagged)
        self.assertEqual(check.undo['flagged'], [str(older.id)])
        self.old.refresh_from_db()
        # каталог 9 + новіша Аліси 10; стара 4 не рахується
        self.assertEqual(self.old.overall_rating, Decimal('9.5'))

    def test_favorites_move_without_doubles(self):
        twin = self._twin()
        FavoriteBorsch.objects.create(user=self.alice, borsch=twin)
        FavoriteBorsch.objects.create(user=self.bob, borsch=twin)
        FavoriteBorsch.objects.create(user=self.bob, borsch=self.old)
        merge_borsch(twin.id, self.old.id, decided_by='test')
        self.assertEqual(
            sorted(FavoriteBorsch.objects.filter(borsch=self.old).values_list('user__username', flat=True)),
            ['alice', 'bob'],
        )

    def test_facts_type_and_features(self):
        twin = self._twin(type_meat='pork', dish_features='з ребром', price_uah=Decimal('250'))
        self.old.type_meat = 'other'
        self.old.price_confirmed_at = timezone.now() + timedelta(days=1)  # старий підтверджено пізніше
        self.old.save()
        merge_borsch(twin.id, self.old.id, decided_by='test')
        self.old.refresh_from_db()
        self.assertEqual((self.old.type_meat, self.old.dish_features), ('pork', 'з ребром'))
        self.assertEqual(self.old.price_uah, Decimal('189.00'))  # свіжіша ціна лишилась
        self.assertEqual(self.old.name, OLD_NAME)  # keep_name='existing' за замовчуванням

    def test_photos_and_their_files_move(self):
        twin = self._twin()
        self.as_user(self.alice)
        upload = self.client.post(
            f'/api/borsches/{twin.id}/upload_photo/',
            {'photo': SimpleUploadedFile('b.jpg', jpeg(), content_type='image/jpeg')}, format='multipart',
        )
        photo_id = upload.data['photo_id']
        with self.assertRaises(MergeRefused) as refused:
            merge_borsch(twin.id, self.old.id, decided_by='test')
        self.assertEqual(refused.exception.code, 'photos_pending')

        photo = decide_photo(photo_id, 'approve', 'ai')
        old_url = photo.photo_url
        self.assertIn(str(twin.id), old_url)
        check = merge_borsch(twin.id, self.old.id, decided_by='test')
        photo.refresh_from_db()
        self.assertEqual(photo.borsch_id, self.old.id)
        self.assertEqual(photo.photo_url, f'/media/borsches/{self.old.id}/photos/{photo.file_name}')
        self.assertTrue((self.media / 'borsches' / str(self.old.id) / 'photos' / photo.file_name).exists())
        self.assertFalse((self.media / 'borsches' / str(twin.id) / 'photos' / photo.file_name).exists())
        self.old.refresh_from_db()
        self.assertEqual(self.old.photo_urls, OLD_PHOTOS + [photo.photo_url])

        unmerge(check.id, decided_by='test')
        photo.refresh_from_db()
        self.assertEqual((photo.borsch_id, photo.photo_url), (twin.id, old_url))
        self.assertTrue((self.media / 'borsches' / str(twin.id) / 'photos' / photo.file_name).exists())
        self.old.refresh_from_db()
        self.assertEqual(self.old.photo_urls, OLD_PHOTOS)
        self.assertEqual(Borsch.objects.get(pk=twin.id).photo_urls, [old_url])

    def test_unmerge_puts_everything_back(self):
        code, new = self.table_with_new_name()
        self.close(code)
        FavoriteBorsch.objects.create(user=self.alice, borsch=new)
        before_new = {f: getattr(new, f) for f in ('name', 'price_uah', 'weight_grams', 'created_at', 'created_by_id')}
        review_ids = set(Review.objects.filter(borsch=new).values_list('id', flat=True))
        check = merge_borsch(new.id, self.old.id, keep_name='new', decided_by='test')

        out = StringIO()
        call_command('undo_borsch_merge', str(new.id), stdout=out)
        self.assertIn('Повернуто', out.getvalue())

        back = Borsch.objects.get(pk=new.id)
        self.assertEqual({f: getattr(back, f) for f in before_new}, before_new)
        self.assertEqual(set(Review.objects.filter(borsch=back).values_list('id', flat=True)), review_ids)
        self.assertEqual(TableBorsch.objects.get(table__code=code).borsch_id, back.id)
        self.assertTrue(FavoriteBorsch.objects.filter(user=self.alice, borsch=back).exists())
        self.assertEqual(back.overall_rating, Decimal('9.3'))
        self.old.refresh_from_db()
        self.assertEqual(
            (self.old.name, self.old.price_uah, self.old.weight_grams, self.old.overall_rating),
            (OLD_NAME, Decimal('189.00'), 350, Decimal('9.0')),
        )
        check.refresh_from_db()
        self.assertEqual(check.status, 'undone')
        self.assertIsNone(merged_target_id(new.id))
        with self.assertRaises(MergeRefused):
            unmerge(check.id, decided_by='test')

    def test_unmerge_keeps_a_later_rename(self):
        twin = self._twin(name='Новий')
        check = merge_borsch(twin.id, self.old.id, keep_name='new', decided_by='test')
        Borsch.objects.filter(pk=self.old.pk).update(name='Перейменовано вручну')
        unmerge(check.id, decided_by='test')
        self.old.refresh_from_db()
        self.assertEqual(self.old.name, 'Перейменовано вручну')

    def test_chain_of_merges_still_resolves(self):
        a = self._twin(name='A')
        b = self._twin(name='B')
        merge_borsch(a.id, b.id, decided_by='test')
        merge_borsch(b.id, self.old.id, decided_by='test')
        self.assertEqual(merged_target_id(a.id), self.old.id)
        self.assertEqual(self.client.get(f'/api/borsches/{a.id}/', follow=True).data['id'], str(self.old.id))


# =============================================================================
# Нова назва
# =============================================================================

class RenameTests(CheckBase):
    def rename(self, user, name, borsch=None):
        self.as_user(user)
        return self.client.post(f'/api/borsches/{(borsch or self.old).id}/rename/', {'name': name}, format='json')

    def test_a_person_proposes_and_the_ai_decides(self):
        response = self.rename(self.alice, '  Справжній   київський борщ з грибами та мʼясною пампушкою ')
        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual((response.data['status'], response.data['name']), ('pending', NEW_NAME))
        self.old.refresh_from_db()
        self.assertEqual(self.old.name, OLD_NAME)

        [item] = self.queue()
        self.assertEqual((item['kind'], item['proposed_name'], item['subject_name']), ('rename', NEW_NAME, OLD_NAME))
        self.assertIsNone(item['wait'])
        decided = self.decide(item['id'], 'approve', reason='Та сама страва, назва з меню')
        self.assertEqual(decided.data['status'], 'renamed')
        self.old.refresh_from_db()
        self.assertEqual(self.old.name, NEW_NAME)

    def test_reject_keeps_the_name(self):
        self.rename(self.alice, 'Найгірший борщ у місті')
        [item] = self.queue()
        self.assertEqual(self.decide(item['id'], 'reject').data['status'], 'rejected')
        self.old.refresh_from_db()
        self.assertEqual(self.old.name, OLD_NAME)
        self.assertEqual(self.decide(item['id'], 'merge', into=str(self.old.id)).status_code, 409)

    def test_staff_renames_at_once(self):
        response = self.rename(self.staff, NEW_NAME)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual((response.data['status'], response.data['borsch']['name']), ('renamed', NEW_NAME))
        check = BorschCheck.objects.get(kind='rename')
        self.assertEqual((check.status, check.decided_by), ('renamed', 'staff:moder'))

    def test_bad_names(self):
        self.assertEqual(self.rename(self.alice, ' ').status_code, 400)
        self.assertEqual(self.rename(self.alice, 'Бо').data['code'], 'too_short')
        self.assertEqual(self.rename(self.alice, 'Б' * 121).data['code'], 'too_long')
        self.assertEqual(self.rename(self.alice, OLD_NAME.upper()).data['code'], 'same')
        self.assertFalse(BorschCheck.objects.exists())

    def test_guests_cannot_rename(self):
        self.client.force_authenticate(None)
        response = self.client.post(f'/api/borsches/{self.old.id}/rename/', {'name': NEW_NAME}, format='json')
        self.assertIn(response.status_code, (401, 403))

    def test_patch_name_is_still_staff_only(self):
        self.as_user(self.alice)
        response = self.client.patch(f'/api/borsches/{self.old.id}/', {'name': NEW_NAME}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_repeat_updates_the_same_proposal_and_spam_is_capped(self):
        self.rename(self.alice, 'Перша назва')
        self.rename(self.alice, 'Друга назва')
        self.assertEqual(list(BorschCheck.objects.values_list('proposed_name', flat=True)), ['Друга назва'])
        for i in range(4):
            other = Borsch.objects.create(place=self.other_place, name=f'Борщ {i}', price_uah=0, weight_grams=0)
            self.assertEqual(self.rename(self.alice, f'Нова назва {i}', borsch=other).status_code, 202)
        extra = Borsch.objects.create(place=self.other_place, name='Ще один', price_uah=0, weight_grams=0)
        response = self.rename(self.alice, 'Шоста назва', borsch=extra)
        self.assertEqual((response.status_code, response.data['code']), (429, 'too_many'))


class GuardUserCommandTests(APITestCase):
    def test_guard_user_gets_both_rights(self):
        out = StringIO()
        call_command('create_photo_guard_user', '--username', 'guard-x', stdout=out, stderr=StringIO())
        user = User.objects.get(username='guard-x')
        self.assertTrue(user.has_perm('core.moderate_photos'))
        self.assertTrue(user.has_perm('core.moderate_borsches'))
        self.assertFalse(user.is_staff)
