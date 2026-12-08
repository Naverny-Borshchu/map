"""
Дрібна логіка «Столу»: код для QR, токен гостя, чистка імен.

Модель і API описані в core/models.py (Table) і core/views_tables.py.
"""

import hashlib
import re
import secrets
import unicodedata

from .names import public_name
from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist

# Код столу: його диктують уголос, переписують з екрана й друкують на стіл,
# тож у ньому нема символів, які плутають між собою: 0/O, 1/I/L.
# 31 символ у 6 позиціях дає ~887 млн кодів; перебирати їх через публічний
# GET із лімітом 120 запитів на хвилину безглуздо.
CODE_ALPHABET = '23456789ABCDEFGHJKMNPQRSTUVWXYZ'
CODE_LENGTH = 6
CODE_MAX_LENGTH = 8
_CODE_RE = re.compile(r'^[%s]{%d,%d}$' % (CODE_ALPHABET, CODE_LENGTH, CODE_MAX_LENGTH))

# Скільки борщів може бути на одному столі (дегустація трьох, з запасом).
MAX_BORSCHES = 10

# Скільки гостей без акаунта може оцінити за одним столом. Застілля в
# концепті від 10 до 20 людей; 40 з запасом, але не дає одному телефону
# накрутити борщу сотню «гостей».
GUEST_LIMIT = 40

# Ім'я гостя: коротке, як на бейджику.
GUEST_NAME_MAX = 40

GUEST_KEY_PREFIX = 'table_guest:'
# Оцінки гостя, які він після входу забрав собі (POST /api/tables/{code}/claim/).
CLAIMED_KEY_PREFIX = 'table_claimed:'
GUEST_TOKEN_HEADER = 'X-Table-Guest-Token'
_TOKEN_RE = re.compile(r'^[A-Za-z0-9_-]{20,128}$')
_LINK_RE = re.compile(r'(https?://|www\.)', re.IGNORECASE)


def generate_table_code():
    """Новий унікальний код. Унікальність остаточно тримає індекс у базі."""
    from .models import Table

    length = CODE_LENGTH
    while length <= CODE_MAX_LENGTH:
        for _ in range(20):
            code = ''.join(secrets.choice(CODE_ALPHABET) for _ in range(length))
            if not Table.objects.filter(code=code).exists():
                return code
        # 20 збігів поспіль на 887 млн кодів означають, що простір майже
        # зайнятий; довший код дає ще в 31 раз більше місця.
        length += 1
    raise RuntimeError('Не вдалося підібрати вільний код столу')


def normalize_code(raw):
    """
    Код із посилання чи з клавіатури: без пробілів, великими літерами.
    Повертає None, якщо це взагалі не схоже на код (тоді одразу 404).
    """
    code = (raw or '').strip().upper()
    return code if _CODE_RE.match(code) else None


def share_url(code):
    base = getattr(settings, 'TABLE_SHARE_BASE_URL', 'https://map.navernyborshchu.com/t/')
    return f"{base.rstrip('/')}/{code}"


def new_guest_token():
    return secrets.token_urlsafe(24)


def is_valid_guest_token(token):
    return bool(token) and bool(_TOKEN_RE.match(token))


def guest_key(token):
    """
    Те, що лежить у Review.temp_user_id для гостя за столом.

    Сам токен не зберігаємо: temp_user_id публічний у /api/reviews/, і
    збережений токен дозволив би будь-кому видати себе за гостя. Токен
    випадковий (192 біти), тож простого sha256 досить.
    """
    return GUEST_KEY_PREFIX + hashlib.sha256(token.encode('utf-8')).hexdigest()


def claimed_key(token):
    """
    temp_user_id оцінки, яку гість забрав на свій акаунт: той самий хеш, що
    й у guest_key, з іншим префіксом. За ним повторний claim упізнається
    (200, нічого не переноситься), а інший акаунт той самий токен уже не
    забере. Хеш і раніше був публічним у /api/reviews/, нового він не
    відкриває.
    """
    return CLAIMED_KEY_PREFIX + guest_key(token)[len(GUEST_KEY_PREFIX):]


def clean_text(raw):
    """
    Однорядковий текст від людини: NFC, без керівних і невидимих символів,
    пробіли стиснуті до одного.
    """
    text = unicodedata.normalize('NFC', str(raw or ''))
    text = ''.join(ch for ch in text if unicodedata.category(ch)[0] != 'C' or ch in ' \t\n')
    return ' '.join(text.split())


def clean_guest_name(raw):
    """
    Ім'я гостя за столом. Повертає (ім'я, None) або (None, помилка).
    """
    name = clean_text(raw)
    if not name:
        return None, "Як тебе звати? Ім'я потрібне, щоб ведучий бачив, хто вже оцінив."
    if len(name) > GUEST_NAME_MAX:
        return None, f"Ім'я задовге: до {GUEST_NAME_MAX} символів."
    if _LINK_RE.search(name):
        return None, "Ім'я не може містити посилання."
    return name, None


def display_name(user):
    """
    Як показати учасника з акаунтом: «Ім'я П.» з профілю (core.names.public_name), інакше «Учасник».
    Нік і пошту не показуємо ніколи: username з Google дорівнює початку пошти (NAV-217).
    """
    return public_name(user) or 'Учасник'
