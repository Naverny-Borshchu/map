"""
API мапи пам'яті. Без входу: ні JWT, ні сесії тут не читаються.

  GET  /api/memory/start/              квиток форми (memory/limits.py)
  GET  /api/memory/pins/               піни, які видно всім, і їх кількість
  POST /api/memory/pins/               новий пін
  GET  /api/memory/pins/<id>/          один пін (для посилання, яким поділились)
  POST /api/memory/pins/<id>/report/   скарга

Помилки повертаються кодами ({"errors": {"text": ["link"]}}), а не
реченнями: фронтенд показує пояснення мовою людини.
"""

from django.conf import settings
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import limits, rules
from .models import MemoryPin, MemoryReport
from .serializers import MemoryPinCreateSerializer, MemoryPinPublicSerializer, MemoryReportSerializer


def _setting(name, default):
    return getattr(settings, name, default)


def _errors(field, code, http=status.HTTP_400_BAD_REQUEST):
    return Response({'errors': {field: [code]}}, status=http)


class _Anonymous(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]


class MemoryStartView(_Anonymous):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'memory_start'

    def get(self, request):
        # ip_known: чи бачить сервер публічну адресу людини. false на проді означає,
        # що nginx не передає X-Forwarded-For і ліміти на IP не працюють (docs/memory-map.md).
        body = {'token': limits.make_token(), 'ip_known': bool(limits.request_ip_hash(request))}
        return Response(body, headers={'Cache-Control': 'no-store'})


class MemoryPinsView(_Anonymous):
    throttle_scope = 'memory_create'

    def get_throttles(self):
        if self.request.method == 'POST':
            return [ScopedRateThrottle()]
        return super().get_throttles()

    def get(self, request):
        visible = MemoryPin.objects.filter(status=MemoryPin.VISIBLE).order_by('-created_at')
        pins = visible[:_setting('MEMORY_LIST_MAX', 2000)]
        body = {'count': visible.count(), 'results': MemoryPinPublicSerializer(pins, many=True).data}
        return Response(body, headers={'Cache-Control': 'public, max-age=30'})

    def post(self, request):
        ser = MemoryPinCreateSerializer(data=request.data)
        if not ser.is_valid():
            return Response({'errors': ser.errors}, status=status.HTTP_400_BAD_REQUEST)
        data = dict(ser.validated_data)

        # 1. пастка: бот заповнив невидиме поле. Кажемо «прийнято», нічого не пишемо.
        if data.pop('website'):
            return Response({'pin': None, 'status': MemoryPin.PENDING}, status=status.HTTP_201_CREATED)

        # 2. квиток форми
        code = limits.token_error(data.pop('token'))
        if code:
            return _errors('token', code)

        ip_hash = limits.request_ip_hash(request)
        device_hash = limits.request_device_hash(request)

        # 3. сплеск від усіх разом
        state = limits.global_state(MemoryPin)
        if state == 'stop':
            return _errors('non_field_errors', 'busy', status.HTTP_503_SERVICE_UNAVAILABLE)

        # 4. ліміти людини і 5. дублікати
        code = limits.limit_error(MemoryPin, ip_hash, device_hash)
        if code:
            return _errors('non_field_errors', code, status.HTTP_429_TOO_MANY_REQUESTS)
        if limits.is_duplicate(MemoryPin, ip_hash, device_hash, rules.norm_for_dupes(data['text'])):
            return _errors('text', 'duplicate', status.HTTP_409_CONFLICT)

        # що робити з піном: показати одразу чи дати людині глянути
        reason = ''
        if _setting('MEMORY_PREMODERATION', False):
            reason = 'премодерація увімкнена'
        else:
            reason = rules.hold_reason(data['text'], data['from_name'], data['to_name'], data['signature']) or ''
            if not reason and state == 'hold':
                reason = 'сплеск: забагато пінів за годину'
            if not reason and limits.anonymous_surge(MemoryPin, ip_hash):
                reason = 'сплеск без IP-адрес: перевір nginx (X-Forwarded-For)'
        pin_status = MemoryPin.PENDING if reason else MemoryPin.VISIBLE

        pin = MemoryPin.objects.create(
            **data, status=pin_status, moderation_reason=reason,
            ip_hash=ip_hash, device_hash=device_hash,
        )
        return Response(
            {'pin': MemoryPinPublicSerializer(pin).data, 'status': pin_status},
            status=status.HTTP_201_CREATED,
        )


class MemoryPinDetailView(_Anonymous):
    def get(self, request, pk):
        pin = get_object_or_404(MemoryPin, pk=pk, status=MemoryPin.VISIBLE)
        return Response(MemoryPinPublicSerializer(pin).data)


class MemoryPinReportView(_Anonymous):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'memory_report'

    def post(self, request, pk):
        pin = get_object_or_404(MemoryPin, pk=pk)
        ser = MemoryReportSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        # Пін, якого не видно (на перевірці чи вже схований), людям не показують:
        # скаргу на нього дякуємо, але не рахуємо. Інакше скарги чекали б на нього
        # і сховали б його одразу після того, як модератор його показав.
        if pin.status != MemoryPin.VISIBLE:
            return Response({'ok': True}, status=status.HTTP_202_ACCEPTED)

        ip_hash = limits.request_ip_hash(request)
        device_hash = limits.request_device_hash(request)
        # Ховати чужий пін можна лише голосами різних людей, а людину тут
        # відрізняє тільки публічна IP-адреса: ідентифікатор пристрою клієнт
        # пише сам, і з трьома різними він сховав би будь-що (рев'ю перед PR).
        # Без IP (nginx не передав адресу) дякуємо, але не рахуємо.
        reporter = ip_hash
        if not reporter:
            return Response({'ok': True}, status=status.HTTP_202_ACCEPTED)
        day_reports = MemoryReport.objects.filter(ip_hash=reporter, created_at__gte=limits._since(24)).count()
        if day_reports >= _setting('MEMORY_REPORTS_PER_DAY', 20):
            return _errors('non_field_errors', 'limit_day', status.HTTP_429_TOO_MANY_REQUESTS)

        try:
            with transaction.atomic():
                MemoryReport.objects.create(pin=pin, reason=ser.validated_data['reason'],
                                            ip_hash=reporter, device_hash=device_hash)
        except IntegrityError:
            return Response({'ok': True}, status=status.HTTP_200_OK)  # ця людина вже скаржилась

        # Рішення модератора тримається: сховати пін, який він показав, можуть
        # лише нові скарги, від людей, які ще не скаржились (рев'ю перед PR).
        fresh = pin.reports.all()
        if pin.reviewed_at:
            fresh = fresh.filter(created_at__gt=pin.reviewed_at)
        count = fresh.count()
        updates = {'report_count': pin.reports.count()}
        if count >= _setting('MEMORY_HIDE_AFTER_REPORTS', 3) and pin.status == MemoryPin.VISIBLE:
            after = ' після рішення модератора' if pin.reviewed_at else ''
            updates.update(status=MemoryPin.HIDDEN, moderation_reason=f'скарги: {count}{after}')
        MemoryPin.objects.filter(pk=pin.pk).update(**updates)
        return Response({'ok': True}, status=status.HTTP_201_CREATED)
