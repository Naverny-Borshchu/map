"""
Захист від накрутки для пінів без входу.

Що тут є, від простого до важкого:
  1. Пастка для ботів (поле `website`, людина його не бачить): заповнене поле
     означає бот. Відповідаємо так, ніби все добре, але нічого не пишемо.
  2. Квиток форми: GET /memory/start/ дає підписаний час. POST без квитка,
     з чужим квитком, швидший за MEMORY_MIN_FILL_SECONDS або старший за
     MEMORY_TOKEN_MAX_AGE не приймається. Бот, що шле POST напряму, спотикається тут.
  3. Ліміти з бази, а не з кешу процесу: у gunicorn кілька воркерів, кеш у
     кожного свій, а база одна й переживає рестарт. На IP за годину і за добу,
     на пристрій за добу.
  4. Дублікати: той самий текст з того самого IP або пристрою за тиждень.
  5. Запобіжник на сплеск: понад MEMORY_GLOBAL_PENDING_HOUR пінів за годину від
     усіх разом нові йдуть на перевірку, понад MEMORY_GLOBAL_MAX_HOUR не
     приймаються зовсім. Це рятує мапу, якщо хтось обійде ліміти на IP.
  6. Скарги: пін ховається сам після MEMORY_HIDE_AFTER_REPORTS скарг з різних IP.

IP. За nginx справжня адреса клієнта стоїть ОСТАННЬОЮ в X-Forwarded-For (її
дописує наш nginx через $proxy_add_x_forwarded_for); усе, що лівіше, міг
написати сам клієнт. Тому беремо останню. Адреса з локальної мережі (nginx не
передав заголовок) не годиться для ліміту на IP: тоді всі люди мали б одну
адресу і впирались би в один ліміт. Для неї ліміт на IP не рахується, лишаються
пристрій і запобіжник.

IP і пристрій зберігаються лише як HMAC із секретом сервера: порахувати можна,
повернути адресу не можна.
"""

import hashlib
import hmac
import ipaddress
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.utils import timezone

TOKEN_SALT = 'memory-form-v1'


def setting(name, default):
    return getattr(settings, name, default)


def client_ip(request):
    xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if xff:
        last = xff.split(',')[-1].strip()
        if last:
            return last
    return (request.META.get('HTTP_X_REAL_IP') or request.META.get('REMOTE_ADDR') or '').strip()


def is_public_ip(ip):
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return not (addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_unspecified)


def fingerprint(value):
    if not value:
        return ''
    key = settings.SECRET_KEY.encode()
    return hmac.new(key, f'memory:{value}'.encode(), hashlib.sha256).hexdigest()


def request_ip_hash(request):
    """Відбиток IP або '' для адреси, якою не можна рахувати ліміт."""
    ip = client_ip(request)
    return fingerprint(ip) if is_public_ip(ip) else ''


def request_device_hash(request):
    device = (request.headers.get('X-Device-ID') or '').strip()[:100]
    return fingerprint(device) if device else ''


# --- квиток форми

def make_token():
    return signing.TimestampSigner(salt=TOKEN_SALT).sign(signing.b64_encode(b'form').decode())


def token_error(token):
    """'' коли квиток годиться, інакше код причини."""
    if not token:
        return 'token_missing'
    signer = signing.TimestampSigner(salt=TOKEN_SALT)
    try:
        signer.unsign(token, max_age=setting('MEMORY_TOKEN_MAX_AGE', 6 * 3600))
    except signing.SignatureExpired:
        return 'token_old'
    except signing.BadSignature:
        return 'token_bad'
    # «значення:час:підпис»; час у base62, як його пише TimestampSigner
    parts = token.rsplit(signer.sep, 2)
    if len(parts) != 3:
        return 'token_bad'
    try:
        made = signing.b62_decode(parts[1])
    except (ValueError, TypeError):
        return 'token_bad'
    age = timezone.now().timestamp() - made
    if age < setting('MEMORY_MIN_FILL_SECONDS', 3):
        return 'too_fast'
    return ''


# --- ліміти

def _since(hours):
    return timezone.now() - timedelta(hours=hours)


def limit_error(model, ip_hash, device_hash):
    """Код причини, якщо людина вже поставила забагато пінів, або ''."""
    qs = model.objects
    if ip_hash:
        if qs.filter(ip_hash=ip_hash, created_at__gte=_since(1)).count() >= setting('MEMORY_LIMIT_IP_HOUR', 3):
            return 'limit_hour'
        if qs.filter(ip_hash=ip_hash, created_at__gte=_since(24)).count() >= setting('MEMORY_LIMIT_IP_DAY', 10):
            return 'limit_day'
    if device_hash:
        if qs.filter(device_hash=device_hash, created_at__gte=_since(24)).count() >= setting('MEMORY_LIMIT_DEVICE_DAY', 5):
            return 'limit_day'
    return ''


def global_state(model):
    """'ok', 'hold' (нові йдуть на перевірку) або 'stop' (не приймаємо)."""
    last_hour = model.objects.filter(created_at__gte=_since(1)).count()
    if last_hour >= setting('MEMORY_GLOBAL_MAX_HOUR', 2000):
        return 'stop'
    if last_hour >= setting('MEMORY_GLOBAL_PENDING_HOUR', 300):
        return 'hold'
    return 'ok'


def anonymous_surge(model, ip_hash):
    """Без публічної IP людей нема чим розрізнити (пристрій клієнт називає сам).
    Тоді понад MEMORY_NO_IP_VISIBLE_HOUR пінів за годину від таких «безадресних»
    разом іде на перевірку людині: атака з вигаданими пристроями не потрапить
    на мапу сама."""
    if ip_hash:
        return False
    recent = model.objects.filter(ip_hash='', created_at__gte=_since(1)).count()
    return recent >= setting('MEMORY_NO_IP_VISIBLE_HOUR', 60)


def is_duplicate(model, ip_hash, device_hash, text_key):
    if not text_key:
        return False
    recent = model.objects.filter(created_at__gte=_since(24 * 7))
    who = None
    if ip_hash:
        who = recent.filter(ip_hash=ip_hash)
    if device_hash:
        by_device = recent.filter(device_hash=device_hash)
        who = by_device if who is None else (who | by_device)
    if who is None:
        return False
    from .rules import norm_for_dupes
    return any(norm_for_dupes(t) == text_key for t in who.values_list('text', flat=True)[:200])
