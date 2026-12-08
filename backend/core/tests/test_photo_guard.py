"""
Перевірка нових фото (NAV-218): черга, файл поза MEDIA_ROOT, рішення,
сервісний ключ сторожа і команда create_photo_guard_user.
"""

import io
import os
import re
import shutil
import stat
import tempfile
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import Permission, User
from django.core.cache import cache
from django.core.checks import run_checks
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.http import Http404
from django.test import RequestFactory, override_settings
from django.urls import reverse
from django.views.static import serve
from PIL import Image
from rest_framework import status
from rest_framework.test import APITestCase

from core.auth_service import issue_token
from core.models import Borsch, BorschPhoto, Place, PlaceType, ServiceToken
from core.photo_moderation import PENDING_MESSAGE, public_file_mode

OLD_URL = '/media/borsches/old/photos/old.jpg'


def jpeg(color=(155, 27, 48)):
    buffer = io.BytesIO()
    Image.new('RGB', (8, 8), color).save(buffer, format='JPEG')
    return buffer.getvalue()


def png():
    buffer = io.BytesIO()
    Image.new('RGB', (8, 8), (10, 120, 30)).save(buffer, format='PNG')
    return buffer.getvalue()


HEIC = b'\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic' + b'\x00' * 64


class PhotoGuardBase(APITestCase):
    def setUp(self):
        cache.clear()
        self.root = Path(tempfile.mkdtemp(prefix='nb-photo-guard-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.media = self.root / 'media'
        self.pending = self.root / 'pending_photos'
        self.override = override_settings(
            MEDIA_ROOT=str(self.media), MEDIA_URL='/media/', PENDING_PHOTOS_ROOT=self.pending,
            PHOTO_MODERATION=True,
        )
        self.override.enable()
        self.addCleanup(self.override.disable)

        place_type = PlaceType.objects.create(code='PG', label='Кафе')
        self.place = Place.objects.create(
            name='Ватра', address='a', location_lat=Decimal('49.84'), location_lng=Decimal('24.03'),
            country='Україна', city='Львів', type=place_type,
        )
        self.borsch = Borsch.objects.create(
            place=self.place, name='Червоний', price_uah=0, weight_grams=0, photo_urls=[OLD_URL],
        )
        self.user = User.objects.create_user(username='taster', password='x')
        self.staff = User.objects.create_user(username='moder', password='x', is_staff=True)
        self.guard = User.objects.create_user(username='photo-guard')
        self.guard.user_permissions.add(Permission.objects.get(codename='moderate_photos'))
        self.guard_token, self.guard_key = issue_token(self.guard, 'photo-guard')

    # --- помічники --------------------------------------------------------------

    def upload(self, content=None, name='b.jpg', user=None, content_type='image/jpeg'):
        self.client.force_authenticate(user or self.user)
        response = self.client.post(
            f'/api/borsches/{self.borsch.id}/upload_photo/',
            {'photo': SimpleUploadedFile(name, content or jpeg(), content_type=content_type)},
            format='multipart',
        )
        self.client.force_authenticate(None)
        return response

    def as_guard(self, method, url, data=None, key=None):
        self.client.force_authenticate(None)
        headers = {'HTTP_AUTHORIZATION': f'Service {key or self.guard_key}'}
        return getattr(self.client, method)(url, data or {}, format='json', **headers)

    def decide(self, photo_id, decision='approve', **extra):
        return self.as_guard('post', f'/api/photo-moderation/{photo_id}/decide/',
                             {'decision': decision, **extra})

    def files_under(self, root):
        return sorted(str(p.relative_to(root)) for p in Path(root).rglob('*') if p.is_file())


# =============================================================================
# Завантаження
# =============================================================================

class UploadTests(PhotoGuardBase):
    def test_upload_by_a_person_goes_to_review(self):
        content = jpeg()
        response = self.upload(content)
        self.assertEqual(response.status_code, status.HTTP_202_ACCEPTED, response.content)
        self.assertEqual(response.data['status'], 'pending')
        self.assertEqual(response.data['message'], PENDING_MESSAGE)
        photo = BorschPhoto.objects.get(pk=response.data['photo_id'])
        self.assertEqual((photo.status, photo.kind, photo.uploaded_by), ('pending', 'jpeg', self.user))
        self.assertRegex(photo.file_name, r'^[0-9a-f]{32}\.jpg$')

        path = self.pending / str(self.borsch.id) / photo.file_name
        self.assertEqual(path.read_bytes(), content)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o750)
        self.assertEqual(self.files_under(self.media) if self.media.exists() else [], [])

        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.photo_urls, [OLD_URL])
        card = self.client.get(reverse('borsch-detail', kwargs={'pk': self.borsch.id})).data
        self.assertEqual(card['photo_urls'], [OLD_URL])

    def test_type_checks_still_run_before_the_queue(self):
        response = self.upload(b'<html><script>alert(1)</script></html>', name='x.jpg')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(BorschPhoto.objects.exists())
        self.assertFalse(self.pending.exists() and self.files_under(self.pending))

    def test_staff_upload_is_public_at_once(self):
        response = self.upload(user=self.staff)
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        url = response.data['photo_url']
        self.assertRegex(url, rf'^/media/borsches/{self.borsch.id}/photos/[0-9a-f]{{32}}\.jpg$')
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.photo_urls, [OLD_URL, url])
        self.assertTrue((self.media / url[len('/media/'):]).exists())
        photo = BorschPhoto.objects.get()
        self.assertEqual((photo.status, photo.decided_by, photo.photo_url), ('approved', 'staff:moder', url))

    def test_switch_off_is_the_old_behaviour(self):
        with override_settings(PHOTO_MODERATION=False):
            response = self.upload()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.borsch.refresh_from_db()
        self.assertEqual(len(self.borsch.photo_urls), 2)
        self.assertFalse(BorschPhoto.objects.exists())

    def test_switch_reads_the_environment(self):
        import importlib
        import naverny_borschu_api.settings as project_settings
        self.addCleanup(importlib.reload, project_settings)
        for value, expected in (('0', False), ('off', False), ('false', False), ('No', False),
                                ('1', True), ('on', True)):
            with self.subTest(value=value), mock.patch.dict(os.environ, {'PHOTO_MODERATION': value}):
                self.assertIs(importlib.reload(project_settings).PHOTO_MODERATION, expected)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('PHOTO_MODERATION', None)
            self.assertIs(importlib.reload(project_settings).PHOTO_MODERATION, True)  # за замовчуванням увімкнено


class PendingIsPrivateTests(PhotoGuardBase):
    def test_a_pending_file_is_not_reachable_under_media_url(self):
        photo = BorschPhoto.objects.get(pk=self.upload().data['photo_id'])
        on_disk = self.pending / str(self.borsch.id) / photo.file_name
        self.assertTrue(on_disk.exists())
        # поза MEDIA_ROOT, тож nginx (він віддає лише MEDIA_ROOT) файла не бачить
        with self.assertRaises(ValueError):
            on_disk.resolve().relative_to(self.media.resolve())
        request = RequestFactory().get('/media/x')
        for path in (
            f'borsches/{self.borsch.id}/photos/{photo.file_name}',    # туди, де він буде після схвалення
            f'{self.borsch.id}/{photo.file_name}',                     # той самий шлях, що в PENDING_PHOTOS_ROOT
            f'../pending_photos/{self.borsch.id}/{photo.file_name}',   # спроба вийти з MEDIA_ROOT
        ):
            with self.subTest(path=path), self.assertRaises((Http404, SuspiciousFileOperation)):
                serve(request, path, document_root=str(self.media))

    def test_startup_check_refuses_a_pending_dir_inside_media(self):
        from django.conf import settings as live
        self.assertNotIn('core.E001', [e.id for e in run_checks()])
        with override_settings(PENDING_PHOTOS_ROOT=Path(live.MEDIA_ROOT) / 'pending'):
            self.assertIn('core.E001', [e.id for e in run_checks()])

    def test_project_default_is_outside_media(self):
        import naverny_borschu_api.settings as project
        with self.assertRaises(ValueError):
            Path(project.PENDING_PHOTOS_ROOT).resolve().relative_to(Path(project.MEDIA_ROOT).resolve())


# =============================================================================
# Черга, файл, права
# =============================================================================

class ModerationQueueTests(PhotoGuardBase):
    def test_list_oldest_first_with_the_contract_shape(self):
        first = self.upload().data['photo_id']
        second = self.upload(png(), name='p.png', content_type='image/png').data['photo_id']
        BorschPhoto.objects.filter(pk=second).update(created_at='2026-11-16T00:00:00Z')
        BorschPhoto.objects.filter(pk=first).update(created_at='2026-11-16T00:00:05Z')
        response = self.as_guard('get', '/api/photo-moderation/', {'status': 'pending'})
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        ids = [row['id'] for row in response.data['results']]
        self.assertEqual(ids, [second, first])
        row = response.data['results'][0]
        self.assertEqual(row['kind'], 'png')
        self.assertEqual(row['borsch'], {
            'id': str(self.borsch.id), 'name': 'Червоний', 'place_name': 'Ватра', 'place_city': 'Львів',
        })
        self.assertIn('created_at', row)
        self.assertEqual(response.data['count'], 2)

    def test_status_filter(self):
        photo_id = self.upload().data['photo_id']
        self.upload()
        self.decide(photo_id, 'reject', reason='не Борщ')
        self.assertEqual(self.as_guard('get', '/api/photo-moderation/').data['count'], 1)  # за замовчуванням pending
        rejected = self.as_guard('get', '/api/photo-moderation/', {'status': 'rejected'}).data
        self.assertEqual([r['id'] for r in rejected['results']], [photo_id])
        self.assertEqual(self.as_guard('get', '/api/photo-moderation/', {'status': 'nope'}).status_code, 400)

    def test_permissions(self):
        photo_id = self.upload().data['photo_id']
        urls = ['/api/photo-moderation/', f'/api/photo-moderation/{photo_id}/file/']
        for url in urls:
            with self.subTest(url=url):
                self.client.force_authenticate(None)
                self.assertEqual(self.client.get(url).status_code, status.HTTP_401_UNAUTHORIZED)
                self.client.force_authenticate(self.user)
                self.assertEqual(self.client.get(url).status_code, status.HTTP_403_FORBIDDEN)
                self.client.force_authenticate(self.staff)
                self.assertEqual(self.client.get(url).status_code, status.HTTP_200_OK)
                self.client.force_authenticate(self.guard)
                self.assertEqual(self.client.get(url).status_code, status.HTTP_200_OK)
        self.client.force_authenticate(self.user)
        refused = self.client.post(f'/api/photo-moderation/{photo_id}/decide/', {'decision': 'approve'}, format='json')
        self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(BorschPhoto.objects.get().status, 'pending')

    def test_file_bytes_and_content_types(self):
        for content, name, ctype, kind in (
            (jpeg(), 'a.jpg', 'image/jpeg', 'jpeg'),
            (png(), 'b.png', 'image/png', 'png'),
            (HEIC, 'c.heic', 'image/heic', 'heic'),
        ):
            with self.subTest(kind=kind):
                photo_id = self.upload(content, name=name, content_type=ctype).data['photo_id']
                response = self.as_guard('get', f'/api/photo-moderation/{photo_id}/file/')
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(response['Content-Type'], ctype)
                self.assertEqual(b''.join(response.streaming_content), content)
                self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
                self.assertIn('no-store', response['Cache-Control'])


# =============================================================================
# Рішення
# =============================================================================

class DecideTests(PhotoGuardBase):
    def test_approve_moves_the_file_and_appends_the_url(self):
        content = jpeg()
        photo_id = self.upload(content).data['photo_id']
        photo = BorschPhoto.objects.get(pk=photo_id)
        verdict = {'is_borshch': True, 'confidence': 0.97, 'flags': []}
        response = self.decide(photo_id, 'approve', reason='Миска Борщу', verdict=verdict)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.content)
        url = f'/media/borsches/{self.borsch.id}/photos/{photo.file_name}'
        self.assertEqual(response.data['status'], 'approved')
        self.assertEqual(response.data['photo_url'], url)
        self.assertEqual(response.data['decided_by'], 'ai')

        public = self.media / 'borsches' / str(self.borsch.id) / 'photos' / photo.file_name
        self.assertEqual(public.read_bytes(), content)
        self.assertEqual(stat.S_IMODE(public.stat().st_mode), public_file_mode())
        self.assertFalse((self.pending / str(self.borsch.id) / photo.file_name).exists())

        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.photo_urls, [OLD_URL, url])
        photo.refresh_from_db()
        self.assertEqual((photo.status, photo.decided_by, photo.reason, photo.verdict),
                         ('approved', 'ai', 'Миска Борщу', verdict))
        self.assertIsNotNone(photo.decided_at)
        # схвалене фото модератор теж може відкрити
        self.assertEqual(self.as_guard('get', f'/api/photo-moderation/{photo_id}/file/').status_code, 200)

    def test_reject_keeps_it_private(self):
        photo_id = self.upload().data['photo_id']
        photo = BorschPhoto.objects.get(pk=photo_id)
        response = self.decide(photo_id, 'reject', reason='Це не Борщ, а кіт', verdict={'is_borshch': False})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], 'rejected')
        self.assertIsNone(response.data['photo_url'])
        self.assertTrue((self.pending / str(self.borsch.id) / photo.file_name).exists())
        self.assertFalse((self.media / 'borsches' / str(self.borsch.id)).exists())
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.photo_urls, [OLD_URL])
        self.assertEqual(self.as_guard('get', f'/api/photo-moderation/{photo_id}/file/').status_code, 200)

    def test_not_pending_is_409(self):
        photo_id = self.upload().data['photo_id']
        self.decide(photo_id, 'reject')
        for decision in ('approve', 'reject'):
            with self.subTest(decision=decision):
                response = self.decide(photo_id, decision)
                self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
                self.assertEqual(response.data['code'], 'not_pending')
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.photo_urls, [OLD_URL])

    def test_missing_file_is_409_and_stays_pending(self):
        photo_id = self.upload().data['photo_id']
        photo = BorschPhoto.objects.get(pk=photo_id)
        (self.pending / str(self.borsch.id) / photo.file_name).unlink()
        self.assertEqual(self.decide(photo_id).status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(BorschPhoto.objects.get(pk=photo_id).status, 'pending')

    def test_bad_decisions(self):
        photo_id = self.upload().data['photo_id']
        self.assertEqual(self.decide(photo_id, 'maybe').status_code, status.HTTP_400_BAD_REQUEST)
        huge = {'notes': 'я' * 30000}
        self.assertEqual(self.decide(photo_id, 'approve', verdict=huge).status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(BorschPhoto.objects.get().status, 'pending')

    def test_staff_decision_is_signed_with_the_name(self):
        photo_id = self.upload().data['photo_id']
        self.client.force_authenticate(self.staff)
        response = self.client.post(f'/api/photo-moderation/{photo_id}/decide/', {'decision': 'approve'}, format='json')
        self.assertEqual(response.data['decided_by'], 'staff:moder')

    def test_two_approvals_keep_both_urls(self):
        first = self.upload().data['photo_id']
        second = self.upload().data['photo_id']
        self.decide(first)
        self.decide(second)
        self.borsch.refresh_from_db()
        self.assertEqual(len(self.borsch.photo_urls), 3)

    def test_a_failed_write_puts_the_file_back(self):
        photo_id = self.upload().data['photo_id']
        photo = BorschPhoto.objects.get(pk=photo_id)
        with mock.patch.object(Borsch, 'save', side_effect=RuntimeError('db down')):
            with self.assertRaises(RuntimeError):
                from core.photo_moderation import decide
                decide(photo_id, 'approve', 'ai')
        pending_file = self.pending / str(self.borsch.id) / photo.file_name
        self.assertTrue(pending_file.exists())
        self.assertEqual(stat.S_IMODE(pending_file.stat().st_mode), 0o640)
        self.assertEqual(BorschPhoto.objects.get(pk=photo_id).status, 'pending')
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.photo_urls, [OLD_URL])


# =============================================================================
# Сервісний ключ
# =============================================================================

class ServiceTokenTests(PhotoGuardBase):
    def test_valid_key_works_and_updates_last_used(self):
        self.assertIsNone(self.guard_token.last_used_at)
        response = self.as_guard('get', '/api/photo-moderation/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.guard_token.refresh_from_db()
        self.assertIsNotNone(self.guard_token.last_used_at)
        self.assertNotIn(self.guard_key, ServiceToken.objects.values_list('key_hash', flat=True))

    def test_revoked_unknown_and_malformed_keys_are_401(self):
        ServiceToken.objects.filter(pk=self.guard_token.pk).update(revoked=True)
        for key in (self.guard_key, 'nbsvc_unknown', ''):
            with self.subTest(key=key):
                self.client.force_authenticate(None)
                response = self.client.get('/api/photo-moderation/', HTTP_AUTHORIZATION=f'Service {key}'.strip())
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        response = self.client.get('/api/photo-moderation/', HTTP_AUTHORIZATION='Service a b')
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_inactive_user_key_is_401(self):
        User.objects.filter(pk=self.guard.pk).update(is_active=False)
        self.assertEqual(self.as_guard('get', '/api/photo-moderation/').status_code, status.HTTP_401_UNAUTHORIZED)

    def test_a_key_of_a_user_without_the_permission_is_403(self):
        _, key = issue_token(self.user, 'test')
        self.assertEqual(self.as_guard('get', '/api/photo-moderation/', key=key).status_code, status.HTTP_403_FORBIDDEN)

    def test_the_key_does_nothing_outside_photo_moderation(self):
        url = reverse('borsch-detail', kwargs={'pk': self.borsch.id})
        for method, target, body in (
            ('patch', url, {'name': 'Зламано'}),
            ('delete', url, None),
            ('post', reverse('review-list'), {'borsch': str(self.borsch.id), 'overall_rating': 5}),
            ('get', reverse('profile-me'), None),
        ):
            with self.subTest(method=method, target=target):
                response = self.as_guard(method, target, body)
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)
        self.borsch.refresh_from_db()
        self.assertEqual(self.borsch.name, 'Червоний')


# =============================================================================
# Команда create_photo_guard_user
# =============================================================================

class GuardUserCommandTests(PhotoGuardBase):
    def run_command(self, username='guard-2'):
        out, err = StringIO(), StringIO()
        call_command('create_photo_guard_user', '--username', username, stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def test_creates_a_plain_user_with_the_permission_and_prints_only_the_key(self):
        out, err = self.run_command()
        lines = out.splitlines()
        self.assertEqual(len(lines), 1)
        key = lines[0]
        self.assertTrue(key.startswith('nbsvc_'))
        self.assertNotIn(key, err)
        self.assertIn('guard-2', err)
        user = User.objects.get(username='guard-2')
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertFalse(user.has_usable_password())
        self.assertTrue(user.has_perm('core.moderate_photos'))
        self.upload()
        self.assertEqual(self.as_guard('get', '/api/photo-moderation/', key=key).status_code, status.HTTP_200_OK)

    def test_rerun_revokes_the_old_key(self):
        old_key = self.run_command()[0].strip()
        new_key = self.run_command()[0].strip()
        self.assertNotEqual(old_key, new_key)
        self.assertEqual(self.as_guard('get', '/api/photo-moderation/', key=old_key).status_code, 401)
        self.assertEqual(self.as_guard('get', '/api/photo-moderation/', key=new_key).status_code, 200)
        self.assertEqual(ServiceToken.objects.filter(user__username='guard-2', revoked=False).count(), 1)

    def test_refuses_a_staff_user(self):
        with self.assertRaises(CommandError):
            self.run_command(username='moder')
        self.assertFalse(ServiceToken.objects.filter(user=self.staff).exists())


# =============================================================================
# Адмінка
# =============================================================================

class AdminTests(PhotoGuardBase):
    def setUp(self):
        super().setUp()
        self.admin_user = User.objects.create_superuser(username='root', password='pw-123456', email='r@x.ua')

    def test_protected_file_view_and_actions(self):
        photo_id = self.upload().data['photo_id']
        file_url = reverse('admin:core_borschphoto_file', args=[photo_id])
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(file_url).status_code, 302)  # не staff: на вхід в адмінку
        self.client.logout()
        self.client.force_login(self.admin_user)
        response = self.client.get(file_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'image/jpeg')

        # Мініатюра веде на захищений перегляд. Методом, а не рендером сторінки списку:
        # тестовий клієнт копіює контекст шаблону, і на Python 3.14 з Django 4.2 це падає
        # (у проді шаблони рендеряться без цієї обгортки).
        from django.contrib import admin as django_admin
        photo_admin = django_admin.site._registry[BorschPhoto]
        photo = BorschPhoto.objects.get(pk=photo_id)
        self.assertIn(file_url, str(photo_admin.thumbnail(photo)))
        self.assertIn(file_url, str(photo_admin.preview(photo)))

        self.client.post(reverse('admin:core_borschphoto_changelist'), {
            'action': 'approve_selected', '_selected_action': [photo_id],
        })
        photo = BorschPhoto.objects.get(pk=photo_id)
        self.assertEqual((photo.status, photo.decided_by), ('approved', 'staff:root'))
        self.borsch.refresh_from_db()
        self.assertEqual(len(self.borsch.photo_urls), 2)

        other = self.upload().data['photo_id']
        self.client.force_login(self.admin_user)
        self.client.post(reverse('admin:core_borschphoto_changelist'), {
            'action': 'reject_selected', '_selected_action': [other],
        })
        self.assertEqual(BorschPhoto.objects.get(pk=other).status, 'rejected')
