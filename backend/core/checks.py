"""
Перевірки конфігурації при старті (manage.py check, runserver, gunicorn).

PENDING_PHOTOS_ROOT мусить лежати поза MEDIA_ROOT і STATIC_ROOT: nginx віддає
ці каталоги як є, і фото на перевірці стали б публічними до перевірки (NAV-218).
"""

from pathlib import Path

from django.conf import settings
from django.core.checks import Error, register


def _inside(child, parent):
    try:
        Path(child).resolve().relative_to(Path(parent).resolve())
        return True
    except ValueError:
        return False


@register()
def pending_photos_are_private(app_configs, **kwargs):
    pending = getattr(settings, 'PENDING_PHOTOS_ROOT', None)
    if not pending:
        return []
    errors = []
    for name in ('MEDIA_ROOT', 'STATIC_ROOT'):
        public = getattr(settings, name, None)
        if public and (_inside(pending, public) or _inside(public, pending)):
            errors.append(Error(
                f'PENDING_PHOTOS_ROOT ({pending}) перетинається з {name} ({public}): '
                'фото на перевірці стали б публічними.',
                id='core.E001',
            ))
    return errors
