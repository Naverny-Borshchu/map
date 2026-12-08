"""
Публічне ім'я людини з акаунтом: під відгуком, у «Столі», біля підказки «тут є Борщ».

Ніколи не username і не пошта. Вхід через Google робить username з частини пошти до «@»
(oauth_google._unique_username), тож на проді 16.11.2026 у 20 з 30 людей нік дорівнював
початку пошти, і публічний список відгуків показував його кожному (NAV-217).
Показуємо ім'я з профілю (Google given_name) і першу літеру прізвища: «Олена К.».
Нема імені, то порожньо: фронтенд підставляє своє «Користувач N», «Стіл» своє «Учасник».
"""
from django.core.exceptions import ObjectDoesNotExist


def _initial(surname):
    surname = (surname or '').strip()
    return f' {surname[0].upper()}.' if surname else ''


def public_name(user):
    """«Ім'я П.» з профілю, інакше з first_name/last_name акаунта, інакше ''. Пошту й нік не віддає ніколи."""
    if user is None:
        return ''
    given, surname = '', ''
    try:
        given = (user.profile.given_name or '').strip()
        surname = user.profile.surname or ''
    except (ObjectDoesNotExist, AttributeError):
        pass
    if not given:
        given = (getattr(user, 'first_name', '') or '').strip()
        surname = surname or getattr(user, 'last_name', '') or ''
    if '@' in given:                       # ім'я, яке людина ввела як пошту, теж не показуємо
        given = given.split('@', 1)[0] if given.find('@') > 0 else ''
        surname = ''
    return (given + _initial(surname)).strip() if given else ''
