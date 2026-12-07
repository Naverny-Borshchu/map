"""
Що можна написати на піні. Чисті функції без бази, тому їх легко тестувати.

reject(...) повертає код причини, якщо пін не приймаємо взагалі (людина бачить
пояснення й може виправити), або None. hold(...) повертає причину, з якої пін
приймаємо, але тримаємо на перевірці в людини, або None.
"""

import re

TEXT_MIN = 10
TEXT_MAX = 280
NAME_MIN = 2
NAME_MAX = 80
SIGNATURE_MAX = 40

# Посилання, пошта й телефони: пін не місце для реклами і для чужих контактів.
LINK_RE = re.compile(
    r'(https?://|www\.|\b[a-z0-9-]+\.(com|net|org|ua|io|me|ru|su|info|biz|link|ly|shop|xyz|top)\b|t\.me/|@[a-z0-9_]{4,})',
    re.IGNORECASE,
)
EMAIL_RE = re.compile(r'[\w.+-]+@[\w-]+\.[\w.]+')
PHONE_RE = re.compile(r'(\+?\d[\d\s()\-]{8,}\d)')

# Літери, яких немає в українській абетці. Мапа українська й англійська.
RUSSIAN_LETTERS = set('ыэъёЫЭЪЁ')  # lang-check: allow

# Слова, з якими пін іде на перевірку людині, а не одразу на мапу. Це не
# заборона: модератор може пін показати. Корені, нижній регістр.
HOLD_WORDS = (
    'днр', 'лнр', 'новорос', 'путін', 'zov', 'рашист', 'кацап',
    'путин', 'русск', 'россі', 'росси',  # lang-check: allow
    'хуй', 'пизд', 'бля', 'єба', 'ебат', 'сука',  # lang-check: allow
    'fuck', 'shit',
)

WHO_CODES = {'babusya', 'prababusya', 'mama', 'tato', 'didus', 'rodyna', 'sam'}
SINCE_MIN = 1500
SINCE_MAX = 2030


def squash(value):
    """Пробіли й переноси в один пробіл, без пробілів по краях."""
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def norm_for_dupes(value):
    """Текст для порівняння дублікатів: без регістру, пунктуації й пробілів."""
    return re.sub(r'[\W_]+', '', squash(value).lower())


def has_phone(value):
    """Телефон: 10 і більше цифр поспіль (з пробілами, дужками, дефісами).
    Роки на кшталт «1932 - 1933» мають 8 цифр і телефоном не вважаються."""
    for m in PHONE_RE.finditer(str(value or '')):
        if sum(ch.isdigit() for ch in m.group(0)) >= 10:
            return True
    return False


def has_contact_or_link(value):
    s = str(value or '')
    return bool(LINK_RE.search(s) or EMAIL_RE.search(s) or has_phone(s))


def has_russian_letters(value):
    return bool(set(str(value or '')) & RUSSIAN_LETTERS)


def text_error(text):
    s = squash(text)
    if len(s) < TEXT_MIN:
        return 'text_short'
    if len(s) > TEXT_MAX:
        return 'text_long'
    if has_contact_or_link(s):
        return 'link'
    if has_russian_letters(s):
        return 'language'
    return None


def name_error(name, required=True):
    s = squash(name)
    if not s:
        return 'name_missing' if required else None
    if len(s) < NAME_MIN or len(s) > NAME_MAX:
        return 'name_length'
    if has_contact_or_link(s):
        return 'link'
    if has_russian_letters(s):
        return 'language'
    return None


def coords_error(lat, lng):
    try:
        la = float(lat)
        ln = float(lng)
    except (TypeError, ValueError):
        return 'coords'
    if la != la or ln != ln:  # NaN
        return 'coords'
    if not (-85 <= la <= 85 and -180 <= ln <= 180):
        return 'coords'
    if la == 0 and ln == 0:
        return 'coords'
    return None


def hold_reason(*values):
    """Підозріле слово в будь-якому з полів: пін іде на перевірку."""
    joined = ' '.join(squash(v).lower() for v in values if v)
    for root in HOLD_WORDS:
        if root in joined:
            return f'слово «{root}»'
    return None
