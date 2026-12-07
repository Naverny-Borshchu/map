"""
Мапа пам'яті: піни без входу і все, що не дає їх накрутити.
"""

import time
from unittest import mock

from django.contrib import admin as django_admin
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import RequestFactory, SimpleTestCase, override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from memory import limits, rules
from memory.admin import MemoryPinAdmin
from memory.models import MemoryPin, MemoryReport


class RulesTests(SimpleTestCase):
    def test_text_length(self):
        self.assertEqual(rules.text_error('коротко'), 'text_short')
        self.assertEqual(rules.text_error('х' * 281), 'text_long')
        self.assertIsNone(rules.text_error('Бабуся кидала галушки лише в неділю.'))

    def test_links_mail_and_phones_are_not_allowed(self):
        self.assertEqual(rules.text_error('Наш Борщ найкращий, дивись borshch.com'), 'link')
        self.assertEqual(rules.text_error('Пишіть мені на oksana@example.org'), 'link')
        self.assertEqual(rules.text_error('Дзвоніть +380 67 123 45 67, розкажу'), 'link')
        self.assertEqual(rules.text_error('Мій канал t.me/borshch_kanal'), 'link')

    def test_years_are_not_phones(self):
        self.assertIsNone(rules.text_error('Так варили з 1932 - 1933 і до 1960-х'))
        self.assertIsNone(rules.text_error('Рецепт 1913 року, 4 фунти ребер'))

    def test_russian_letters_are_refused(self):
        self.assertEqual(rules.text_error('Бабушка варила борщ с салом'), None)  # lang-check: allow
        self.assertEqual(rules.text_error('Это был лучший борщ в мире'), 'language')  # lang-check: allow

    def test_hold_words_send_a_pin_to_a_person(self):
        self.assertTrue(rules.hold_reason('Тут був звичайний Борщ', 'днр'))
        self.assertIsNone(rules.hold_reason('Борщ з карасями на Святвечір', 'Чернігів'))

    def test_coords(self):
        self.assertIsNone(rules.coords_error(50.45, 30.52))
        self.assertEqual(rules.coords_error(0, 0), 'coords')
        self.assertEqual(rules.coords_error(91, 30), 'coords')
        self.assertEqual(rules.coords_error('x', 30), 'coords')
        self.assertEqual(rules.coords_error(float('nan'), 30), 'coords')


class IpTests(SimpleTestCase):
    def _req(self, xff=None, remote='127.0.0.1'):
        meta = {'REMOTE_ADDR': remote}
        if xff is not None:
            meta['HTTP_X_FORWARDED_FOR'] = xff
        return mock.Mock(META=meta, headers={})

    def test_last_forwarded_address_is_the_client(self):
        # усе лівіше міг дописати сам клієнт; останню дописав наш nginx
        self.assertEqual(limits.client_ip(self._req('6.6.6.6, 1.2.3.4')), '1.2.3.4')
        self.assertEqual(limits.client_ip(self._req('1.2.3.4')), '1.2.3.4')
        self.assertEqual(limits.client_ip(self._req(None, '8.8.8.8')), '8.8.8.8')

    def test_private_address_does_not_count_as_a_person(self):
        self.assertEqual(limits.request_ip_hash(self._req(None, '127.0.0.1')), '')
        self.assertEqual(limits.request_ip_hash(self._req('10.0.0.5')), '')
        self.assertTrue(limits.request_ip_hash(self._req('1.2.3.4')))

    def test_fingerprint_is_not_the_address(self):
        h = limits.fingerprint('1.2.3.4')
        self.assertEqual(len(h), 64)
        self.assertNotIn('1.2.3.4', h)


@override_settings(MEMORY_MIN_FILL_SECONDS=0, MEMORY_PREMODERATION=False)
class MemoryApiTests(APITestCase):
    def setUp(self):
        cache.clear()  # перша лінія тротлінгу живе в кеші; тести не мають ділити його

    def token(self):
        return self.client.get(reverse('memory-start')).json()['token']

    def body(self, **over):
        data = {
            'from_name': 'Решетилівка', 'from_lat': 49.5586, 'from_lng': 34.0792,
            'to_name': 'Торонто', 'to_lat': 43.6532, 'to_lng': -79.3832,
            'since': 1950, 'who': 'babusya',
            'text': 'Бабуся кидала галушки в Борщ лише в неділю.',
            'signature': 'Оксана', 'lang': 'uk', 'token': self.token(), 'website': '',
        }
        data.update(over)
        return data

    def post(self, ip='1.2.3.4', device='', **over):
        headers = {'HTTP_X_FORWARDED_FOR': ip} if ip else {}
        if device:
            headers['HTTP_X_DEVICE_ID'] = device
        return self.client.post(reverse('memory-pins'), self.body(**over), format='json', **headers)

    # --- створення

    def test_a_pin_goes_on_the_map_at_once(self):
        r = self.post()
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()['status'], 'visible')
        pin = MemoryPin.objects.get()
        self.assertEqual(str(pin.from_lat), '49.56')  # округлено до сотих
        self.assertEqual(str(pin.to_lng), '-79.38')
        public = r.json()['pin']
        self.assertNotIn('ip_hash', public)
        self.assertNotIn('status', public)
        listed = self.client.get(reverse('memory-pins')).json()
        self.assertEqual(listed['count'], 1)
        self.assertEqual(listed['results'][0]['from_name'], 'Решетилівка')

    def test_same_place_means_no_route(self):
        self.post(to_name='Решетилівка', to_lat=49.5586, to_lng=34.0792)
        pin = MemoryPin.objects.get()
        self.assertEqual(pin.to_name, '')
        self.assertIsNone(pin.to_lat)

    def test_bad_fields_answer_with_codes(self):
        r = self.post(text='Дивись borshch.com, там рецепт')
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()['errors']['text'], ['link'])
        r = self.post(text='Это был лучший борщ в моей жизни')  # lang-check: allow
        self.assertEqual(r.json()['errors']['text'], ['language'])
        r = self.post(from_name='', since=1200, who='kum')
        errs = r.json()['errors']
        self.assertEqual(errs['from_name'], ['name_missing'])
        self.assertEqual(errs['since'], ['since'])
        self.assertEqual(errs['who'], ['who'])
        self.assertEqual(MemoryPin.objects.count(), 0)

    def test_honeypot_looks_fine_but_writes_nothing(self):
        r = self.post(website='http://spam.example')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(MemoryPin.objects.count(), 0)

    def test_token_is_required_and_checked(self):
        r = self.post(token='')
        self.assertEqual(r.json()['errors']['token'], ['token_missing'])
        r = self.post(token='abc:def:ghi')
        self.assertEqual(r.json()['errors']['token'], ['token_bad'])
        with mock.patch('django.core.signing.time.time', return_value=time.time() - 7 * 3600):
            old = limits.make_token()
        r = self.post(token=old)
        self.assertEqual(r.json()['errors']['token'], ['token_old'])

    @override_settings(MEMORY_MIN_FILL_SECONDS=3)
    def test_a_form_filled_too_fast_is_a_bot(self):
        r = self.post()
        self.assertEqual(r.json()['errors']['token'], ['too_fast'])

    # --- ліміти

    def test_three_pins_an_hour_from_one_address(self):
        for i in range(3):
            self.assertEqual(self.post(text=f'Спогад номер {i}: Борщ з галушками').status_code, 201)
        r = self.post(text='Четвертий спогад за годину, вже забагато')
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.json()['errors']['non_field_errors'], ['limit_hour'])

    def test_a_spoofed_left_address_does_not_help(self):
        for i in range(3):
            self.post(ip=f'7.7.7.{i}, 1.2.3.4', text=f'Спогад {i}: Борщ на буряковому квасі')
        r = self.post(ip='7.7.7.99, 1.2.3.4', text='Ще один спогад з тієї ж адреси')
        self.assertEqual(r.status_code, 429)

    def test_device_limit_works_without_a_public_address(self):
        for i in range(5):
            r = self.post(ip='', device='dev-1', text=f'Спогад пристрою {i}: Борщ з квасолею')
            self.assertEqual(r.status_code, 201, r.content)
        r = self.post(ip='', device='dev-1', text='Шостий спогад з того самого пристрою')
        self.assertEqual(r.json()['errors']['non_field_errors'], ['limit_day'])

    @override_settings(MEMORY_NO_IP_VISIBLE_HOUR=2, MEMORY_LIMIT_DEVICE_DAY=100)
    def test_without_addresses_a_flood_goes_to_a_person(self):
        # nginx не передав адресу: вигадані пристрої не виведуть потоп на мапу
        for i in range(2):
            r = self.post(ip='', device=f'fake-{i}', text=f'Безадресний спогад {i}: Борщ з грибами')
            self.assertEqual(r.json()['status'], 'visible')
        r = self.post(ip='', device='fake-9', text='Третій безадресний спогад: Борщ з квасолею')
        self.assertEqual(r.json()['status'], 'pending')
        # людина з адресою цього не відчуває
        self.assertEqual(self.post(ip='5.5.5.5', text='Спогад з адресою: Борщ на квасі').json()['status'], 'visible')

    def test_the_same_text_twice_is_a_duplicate(self):
        self.post()
        r = self.post(text='  Бабуся кидала галушки в БОРЩ лише в неділю!! ')
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()['errors']['text'], ['duplicate'])

    @override_settings(MEMORY_GLOBAL_PENDING_HOUR=2, MEMORY_GLOBAL_MAX_HOUR=3)
    def test_a_surge_goes_to_a_person_then_stops(self):
        self.assertEqual(self.post(ip='1.1.1.1', text='Перший спогад: Борщ з грибами').json()['status'], 'visible')
        self.assertEqual(self.post(ip='1.1.1.2', text='Другий спогад: Борщ з рибою').json()['status'], 'visible')
        r = self.post(ip='1.1.1.3', text='Третій спогад: Борщ з вушками')
        self.assertEqual(r.json()['status'], 'pending')
        r = self.post(ip='1.1.1.4', text='Четвертий спогад: Борщ зелений')
        self.assertEqual(r.status_code, 503)

    # --- модерація

    @override_settings(MEMORY_PREMODERATION=True)
    def test_premoderation_holds_every_pin(self):
        r = self.post()
        self.assertEqual(r.json()['status'], 'pending')
        self.assertEqual(self.client.get(reverse('memory-pins')).json()['count'], 0)

    def test_a_suspicious_word_holds_the_pin(self):
        r = self.post(from_name='Донецьк, днр')
        self.assertEqual(r.json()['status'], 'pending')
        pin = MemoryPin.objects.get()
        self.assertIn('днр', pin.moderation_reason)

    def test_detail_shows_only_visible_pins(self):
        pin_id = self.post().json()['pin']['id']
        self.assertEqual(self.client.get(reverse('memory-pin', args=[pin_id])).status_code, 200)
        MemoryPin.objects.filter(pk=pin_id).update(status=MemoryPin.PENDING)
        self.assertEqual(self.client.get(reverse('memory-pin', args=[pin_id])).status_code, 404)

    # --- скарги

    def test_three_reports_from_different_people_hide_a_pin(self):
        pin_id = self.post().json()['pin']['id']
        url = reverse('memory-pin-report', args=[pin_id])
        for ip in ('2.2.2.1', '2.2.2.1', '2.2.2.2'):
            self.client.post(url, {'reason': 'spam'}, format='json', HTTP_X_FORWARDED_FOR=ip)
        pin = MemoryPin.objects.get(pk=pin_id)
        self.assertEqual(pin.report_count, 2)  # повтор з тієї ж адреси не рахується
        self.assertEqual(pin.status, MemoryPin.VISIBLE)
        self.client.post(url, {'reason': 'offensive'}, format='json', HTTP_X_FORWARDED_FOR='2.2.2.3')
        pin.refresh_from_db()
        self.assertEqual(pin.status, MemoryPin.HIDDEN)
        self.assertEqual(self.client.get(reverse('memory-pins')).json()['count'], 0)

    def report(self, pin_id, ip):
        return self.client.post(reverse('memory-pin-report', args=[pin_id]), {'reason': 'spam'},
                                format='json', HTTP_X_FORWARDED_FOR=ip)

    def moderate(self, pin_id, action):
        # дія в адмінці, як її натискає модератор
        user = get_user_model().objects.filter(is_superuser=True).first() or get_user_model().objects.create_superuser(
            username='moderator', email='moderator@example.com', password='x-test-only-x')
        self.client.force_login(user)
        r = self.client.post(reverse('admin:memory_memorypin_changelist'),
                             {'action': action, '_selected_action': [pin_id]})
        self.client.logout()
        self.assertEqual(r.status_code, 302)

    def test_a_moderators_decision_holds_against_the_reports_already_seen(self):
        pin_id = self.post().json()['pin']['id']
        for ip in ('3.3.3.1', '3.3.3.2', '3.3.3.3'):
            self.report(pin_id, ip)
        self.assertEqual(MemoryPin.objects.get(pk=pin_id).status, MemoryPin.HIDDEN)
        # модератор подивився і повернув пін на мапу
        self.moderate(pin_id, 'show_on_map')
        pin = MemoryPin.objects.get(pk=pin_id)
        self.assertEqual(pin.status, MemoryPin.VISIBLE)
        self.assertIsNotNone(pin.reviewed_at)
        # одна нова скарга його вже не ховає, і старі скаржники вдруге не рахуються
        self.report(pin_id, '3.3.3.4')
        self.report(pin_id, '3.3.3.1')
        pin.refresh_from_db()
        self.assertEqual(pin.status, MemoryPin.VISIBLE)
        self.assertEqual(pin.report_count, 4)
        # сховати знову можуть лише три нові людини
        self.report(pin_id, '3.3.3.5')
        self.assertEqual(MemoryPin.objects.get(pk=pin_id).status, MemoryPin.VISIBLE)
        self.report(pin_id, '3.3.3.6')
        pin.refresh_from_db()
        self.assertEqual(pin.status, MemoryPin.HIDDEN)
        self.assertEqual(pin.moderation_reason, 'скарги: 3 після рішення модератора')

    def test_reports_on_a_pin_nobody_sees_are_not_counted(self):
        pin_id = self.post().json()['pin']['id']
        MemoryPin.objects.filter(pk=pin_id).update(status=MemoryPin.PENDING)
        for ip in ('4.4.4.1', '4.4.4.2', '4.4.4.3'):
            self.assertEqual(self.report(pin_id, ip).status_code, 202)
        self.assertEqual(MemoryReport.objects.count(), 0)
        # модератор пропустив пін: одна скарга після цього його не ховає
        self.moderate(pin_id, 'show_on_map')
        self.assertEqual(self.report(pin_id, '4.4.4.4').status_code, 201)
        self.assertEqual(MemoryPin.objects.get(pk=pin_id).status, MemoryPin.VISIBLE)
        # пін, який модератор сховав, теж не збирає скарг
        self.moderate(pin_id, 'hide_from_map')
        self.assertEqual(self.report(pin_id, '4.4.4.5').status_code, 202)
        self.assertEqual(MemoryReport.objects.count(), 1)

    def test_a_status_changed_in_the_pin_form_is_a_moderators_decision_too(self):
        pin = MemoryPin.objects.get(pk=self.post().json()['pin']['id'])
        model_admin = MemoryPinAdmin(MemoryPin, django_admin.site)
        request = RequestFactory().post('/')
        pin.status = MemoryPin.HIDDEN
        model_admin.save_model(request, pin, mock.Mock(changed_data=['status']), change=True)
        self.assertIsNotNone(MemoryPin.objects.get(pk=pin.pk).reviewed_at)
        # правка тексту без зміни статусу рішенням не вважається
        other = MemoryPin.objects.get(pk=self.post(ip='5.5.5.5', text='Мама додавала квасолю, а тато сушені гриби.').json()['pin']['id'])
        model_admin.save_model(request, other, mock.Mock(changed_data=['signature']), change=True)
        self.assertIsNone(MemoryPin.objects.get(pk=other.pk).reviewed_at)

    def test_device_ids_alone_cannot_hide_a_pin(self):
        # без публічної адреси пристрій назве себе як завгодно: такі скарги не рахуються
        pin_id = self.post().json()['pin']['id']
        url = reverse('memory-pin-report', args=[pin_id])
        for device in ('a', 'b', 'c', 'd'):
            r = self.client.post(url, {'reason': 'spam'}, format='json', HTTP_X_DEVICE_ID=device)
            self.assertEqual(r.status_code, 202)
        pin = MemoryPin.objects.get(pk=pin_id)
        self.assertEqual(pin.status, MemoryPin.VISIBLE)
        self.assertEqual(MemoryReport.objects.count(), 0)

    def test_a_report_nobody_can_be_told_apart_is_not_counted(self):
        pin_id = self.post().json()['pin']['id']
        r = self.client.post(reverse('memory-pin-report', args=[pin_id]), {}, format='json')
        self.assertEqual(r.status_code, 202)
        self.assertEqual(MemoryReport.objects.count(), 0)

    def test_the_ticket_says_whether_the_server_sees_an_address(self):
        r = self.client.get(reverse('memory-start'), HTTP_X_FORWARDED_FOR='1.2.3.4')
        self.assertTrue(r.json()['ip_known'])
        self.assertFalse(self.client.get(reverse('memory-start')).json()['ip_known'])

    def test_list_is_public_and_cacheable(self):
        r = self.client.get(reverse('memory-pins'))
        self.assertEqual(r.status_code, 200)
        self.assertIn('max-age', r['Cache-Control'])
