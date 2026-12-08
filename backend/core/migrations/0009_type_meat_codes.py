"""
type_meat лише кодами: no_meat, chicken, pork, beef, other.

До 14.11.2026 імпорт каталогу клав сюди і вільний текст (поле CharField(20),
тож дещо обрізане): «Невідомо» 53, «телятина» 13, «свинина» 4, «свиняче
ребро»… Застосунок і фільтр за м'ясом розуміють лише коди, тож такі борщі
випадали з фільтра.

Правило (таблиця нижче, заморожена тут, бо міграція має робити те саме і
через рік):
- код за змістом: свинина й свинячі частини -> pork, яловичина й телятина
  -> beef, курка -> chicken, без м'яса й квасоля -> no_meat, решта (Невідомо,
  качка, «немає у меню», змішане) -> other;
- якщо старе значення було описом, а не голим кодом, назвою з переліку чи
  «Невідомо» / «телятина» / «немає у меню», текст дописується в dish_features (без повторів),
  щоб інформація не загубилась.

Кожна зміна (type_meat і dish_features) пишеться в DataFixBackup, і зворотна
міграція відновлює старі значення точно (там, де значення досі те, яке
поставила міграція). Обмеження на коди окремо, у 0010.
"""

from django.db import migrations

NAME = '0009_type_meat_codes'
CODES = ('no_meat', 'chicken', 'pork', 'beef', 'other')

APOSTROPHES = str.maketrans({'’': "'", 'ʼ': "'", '‘': "'", '`': "'", 'ʹ': "'", '′': "'"})

# нормалізований текст -> код
MEAT = {
    'pork': 'pork', 'свинина': 'pork', 'свиняче ребро': 'pork', 'свинячі ребра': 'pork',
    'свинняче ребро': 'pork', 'свиняча лопатка': 'pork', 'ребро копчене': 'pork',
    'з копчени реберцем': 'pork',
    'beef': 'beef', 'яловичина': 'beef', 'на яловичому бульйон': 'beef', 'телятина': 'beef',
    'з телятиною': 'beef', 'з телячими щоками': 'beef', 'телячі реберцями та': 'beef',
    'chicken': 'chicken', 'курка': 'chicken',
    'no_meat': 'no_meat', "без м'яса": 'no_meat', 'квасоля': 'no_meat',
    'other': 'other', 'інше': 'other', 'невідомо': 'other', 'немає у меню': 'other',
    'качка': 'other', 'ребро та квасоля': 'other',
}
# Обрізані на 20 символах варіанти тих самих описів.
PREFIXES = (
    ('на яловичому бульйон', 'beef'),
    ('телячі реберцями', 'beef'),
)
# Ці значення код передає повністю: у dish_features нічого не дописуємо.
# «немає у меню» каже про меню, а не про страву: в особливості не йде.
PLAIN = set(CODES) | {"без м'яса", 'курка', 'свинина', 'яловичина', 'інше', 'телятина', 'невідомо', 'немає у меню'}


def key(value):
    return ' '.join(str(value or '').translate(APOSTROPHES).casefold().split())


def to_code(value):
    """(код, текст для dish_features або None)."""
    normalized = key(value)
    code = MEAT.get(normalized)
    if code is None:
        code = next((c for prefix, c in PREFIXES if normalized.startswith(prefix)), 'other')
    if normalized in PLAIN or not normalized:
        return code, None
    return code, ' '.join(str(value).split())


def append_feature(current, text):
    parts = [p.strip() for p in (current or '').split(';') if p.strip()]
    if any(p.casefold() == text.casefold() for p in parts):
        return current
    return '; '.join(parts + [text])


def forward(apps, schema_editor):
    Borsch = apps.get_model('core', 'Borsch')
    Backup = apps.get_model('core', 'DataFixBackup')
    backups = []
    for borsch in Borsch.objects.exclude(type_meat__in=CODES).only('id', 'type_meat', 'dish_features'):
        code, feature = to_code(borsch.type_meat)
        updates = {'type_meat': code}
        backups.append(Backup(
            migration=NAME, model='borsch', object_id=str(borsch.pk),
            field='type_meat', old_value=borsch.type_meat, new_value=code,
        ))
        if feature:
            features = append_feature(borsch.dish_features, feature)
            if features != borsch.dish_features:
                updates['dish_features'] = features
                backups.append(Backup(
                    migration=NAME, model='borsch', object_id=str(borsch.pk),
                    field='dish_features', old_value=borsch.dish_features, new_value=features,
                ))
        Borsch.objects.filter(pk=borsch.pk).update(**updates)
    Backup.objects.bulk_create(backups)


def backward(apps, schema_editor):
    Borsch = apps.get_model('core', 'Borsch')
    Backup = apps.get_model('core', 'DataFixBackup')
    entries = Backup.objects.filter(migration=NAME, model='borsch')
    for entry in entries:
        # Лише якщо значення досі те, яке поставила міграція: пізнішу правку не перетираємо.
        Borsch.objects.filter(pk=entry.object_id, **{entry.field: entry.new_value}).update(
            **{entry.field: entry.old_value}
        )
    entries.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0008_unify_place_cities'),
    ]

    operations = [
        migrations.RunPython(forward, backward),
    ]
