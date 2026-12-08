"""
Одна назва міста й країни для наявних закладів (дані з проду, 14.11.2026).

- Tel Aviv-Yafo (країна «Україна») стає «Тель-Авів», «Ізраїль»;
- Berlin (один з «Німеччина», один з «Україна») стає «Берлін», «Німеччина»;
- Lisboa («Україна») стає «Лісабон», «Португалія»;
- апостроф у місті й країні (’ ʼ ‘ ` ′ ʹ) стає ASCII ', пробіли стиснуті.

Таблиця тут навмисно своя, заморожена, а не core.geo: міграція має робити
те саме і через рік, коли словник у core.geo зміниться. Нові заклади
нормалізує core.geo при створенні.

Кожна зміна пишеться в DataFixBackup (було, стало), і зворотна міграція
відновлює старі значення точно, там де значення досі таке, яке поставила
ця міграція.
"""

from django.db import migrations

NAME = '0008_unify_place_cities'

# місто як у базі -> (місто, країна)
CITY_FIXES = {
    'Tel Aviv-Yafo': ('Тель-Авів', 'Ізраїль'),
    'Berlin': ('Берлін', 'Німеччина'),
    'Lisboa': ('Лісабон', 'Португалія'),
}
APOSTROPHES = str.maketrans({'’': "'", 'ʼ': "'", '‘': "'", '`': "'", 'ʹ': "'", '′': "'"})


def clean(value):
    return ' '.join(str(value or '').translate(APOSTROPHES).split())


def forward(apps, schema_editor):
    Place = apps.get_model('core', 'Place')
    Backup = apps.get_model('core', 'DataFixBackup')
    backups = []
    for place in Place.objects.all().only('id', 'city', 'country'):
        city, country = clean(place.city), clean(place.country)
        if city in CITY_FIXES:
            city, country = CITY_FIXES[city]
        changed = {}
        if city != place.city:
            changed['city'] = (place.city, city)
        if country != place.country:
            changed['country'] = (place.country, country)
        if not changed:
            continue
        for field, (old, new) in changed.items():
            backups.append(Backup(
                migration=NAME, model='place', object_id=str(place.pk),
                field=field, old_value=old, new_value=new,
            ))
        Place.objects.filter(pk=place.pk).update(
            **{field: new for field, (old, new) in changed.items()}
        )
    Backup.objects.bulk_create(backups)


def backward(apps, schema_editor):
    Place = apps.get_model('core', 'Place')
    Backup = apps.get_model('core', 'DataFixBackup')
    entries = Backup.objects.filter(migration=NAME, model='place')
    for entry in entries:
        # Лише якщо значення досі те, яке поставила міграція: пізнішу правку не перетираємо.
        Place.objects.filter(pk=entry.object_id, **{entry.field: entry.new_value}).update(
            **{entry.field: entry.old_value}
        )
    entries.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0007_borsch_creator_dish_features'),
    ]

    operations = [
        migrations.RunPython(forward, backward),
    ]
