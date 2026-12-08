"""
Ціна й грамовка як факт про Борщ, а не про оцінку.

Концепт «Оцінка Борщу 2.0» (14.11.2026): ціну й грамовку питаємо одну
людину і лише тоді, коли їх нема або вони старші за пів року. Решта
підтверджує в один дотик або не бачить питання взагалі. Для цього при
кожному значенні лежить дата, коли його востаннє бачила людина:
`price_confirmed_at` і `weight_confirmed_at`.

Правила, однакові для всіх шляхів запису:
- 0 у `price_uah` чи `weight_grams` означає «невідомо». Так їх зберігав
  імпорт каталогу, і так їх уже читає застосунок. Поля в базі NOT NULL,
  тож None тут не буває.
- Нове ненульове значення ставить дату «зараз». Це робить сама модель
  (`Borsch.save`), тож працює і для API, і для адмінки, і для імпорту.
- Те саме значення, надіслане людиною явно (PATCH чи confirm_facts),
  теж оновлює дату: це підтвердження «ціна досі така».
- Значення, яке стало 0, скидає дату в None: «невідомо» не має віку.
- Через API значення не можна стерти: 0, від'ємне чи null дає 400.
"""

from datetime import timedelta

from django.utils import timezone

# Пів року: після цього застосунок перепитує «Ціна досі 185 грн?».
FACT_MAX_AGE = timedelta(days=183)

# (поле значення, поле дати, коротка назва для API)
FACTS = (
    ('price_uah', 'price_confirmed_at', 'price'),
    ('weight_grams', 'weight_confirmed_at', 'weight'),
)
FACT_NAMES = tuple(name for _, _, name in FACTS)
_BY_NAME = {name: (value_field, stamp_field) for value_field, stamp_field, name in FACTS}

_NOT_LOADED = object()


def is_missing(value):
    """0 або None означає, що значення ніхто не вписав."""
    return value is None or value <= 0


def needs_confirmation(value, confirmed_at, now=None):
    """
    Чи варто застосунку спитати людину про це значення.

    Так, якщо значення нема, якщо невідомо, коли його бачили (старі записи
    до 14.11.2026 мають None), або якщо бачили понад пів року тому.
    """
    if is_missing(value) or confirmed_at is None:
        return True
    return (now or timezone.now()) - confirmed_at > FACT_MAX_AGE


def remember_loaded_facts(borsch):
    """Запам'ятати значення, з якими запис прийшов з бази (див. Borsch.from_db)."""
    borsch._facts_as_loaded = {
        value_field: borsch.__dict__.get(value_field, _NOT_LOADED)
        for value_field, _, _ in FACTS
    }


def stamp_changed_facts(borsch, now=None):
    """
    Поставити дату тим фактам, значення яких змінилось від завантаження.

    Викликається з Borsch.save(). Повертає список полів дати, які змінились,
    щоб save(update_fields=...) їх теж записав.
    """
    loaded = getattr(borsch, '_facts_as_loaded', None) or {}
    is_new = borsch._state.adding
    now = now or timezone.now()
    stamped = []
    for value_field, stamp_field, _ in FACTS:
        current = borsch.__dict__.get(value_field, _NOT_LOADED)
        if current is _NOT_LOADED:
            continue
        if is_new:
            if getattr(borsch, stamp_field) is not None:
                # Дату вже поставив той, хто створює (наприклад, тест чи імпорт).
                continue
        else:
            before = loaded.get(value_field, _NOT_LOADED)
            if before is _NOT_LOADED or before == current:
                continue
        new_stamp = None if is_missing(current) else now
        if getattr(borsch, stamp_field) != new_stamp:
            setattr(borsch, stamp_field, new_stamp)
            stamped.append(stamp_field)
    return stamped


def write_facts(borsch, *, price=None, weight=None, confirm=(), now=None):
    """
    Записати факти, які людина щойно назвала чи підтвердила. Не зберігає.

    price / weight: нове значення (вже перевірене, > 0). Заповнює відсутнє
    або замінює старе, дата стає «зараз».
    confirm: назви фактів ('price', 'weight'), значення яких лишається, але
    людина підтвердила, що воно досі таке. Відсутнє значення підтвердити
    не можна: викликач перевіряє це заздалегідь.

    Повертає список змінених полів для save(update_fields=...).
    """
    now = now or timezone.now()
    changed = []
    for name, value in (('price', price), ('weight', weight)):
        if value is None:
            continue
        value_field, stamp_field = _BY_NAME[name]
        setattr(borsch, value_field, value)
        setattr(borsch, stamp_field, now)
        changed += [value_field, stamp_field]
    for name in confirm:
        value_field, stamp_field = _BY_NAME[name]
        if stamp_field in changed:
            continue
        setattr(borsch, stamp_field, now)
        changed.append(stamp_field)
    return changed
