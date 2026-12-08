"""
Сторож двійників Борщу (NAV-228) ходить тим самим сервісним ключем, що й
сторож фото (NAV-218): кожному, хто має core.moderate_photos, додаємо
core.moderate_borsches. Права Django створює після міграцій (post_migrate),
тож тут створюємо їх явно. Зворотна міграція знімає право лише з цих людей.
"""

from django.contrib.auth.management import create_permissions
from django.db import migrations


def _perms(apps):
    app_config = apps.get_app_config('core')
    app_config.models_module = True
    create_permissions(app_config, apps=apps, verbosity=0)
    app_config.models_module = None
    Permission = apps.get_model('auth', 'Permission')
    photos = Permission.objects.filter(content_type__app_label='core', codename='moderate_photos').first()
    borsches = Permission.objects.filter(content_type__app_label='core', codename='moderate_borsches').first()
    return photos, borsches


def grant(apps, schema_editor):
    photos, borsches = _perms(apps)
    if photos is None or borsches is None:
        return
    User = apps.get_model('auth', 'User')
    for user in User.objects.filter(user_permissions=photos):
        user.user_permissions.add(borsches)


def revoke(apps, schema_editor):
    photos, borsches = _perms(apps)
    if photos is None or borsches is None:
        return
    User = apps.get_model('auth', 'User')
    for user in User.objects.filter(user_permissions=photos):
        user.user_permissions.remove(borsches)


class Migration(migrations.Migration):

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
        ('contenttypes', '0002_remove_content_type_name'),
        ('core', '0016_borsch_check'),
    ]

    operations = [migrations.RunPython(grant, revoke)]
