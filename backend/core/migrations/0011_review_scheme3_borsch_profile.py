"""
«Оцінювання 3.0» (NAV-216), схема: сирі відповіді схеми 3 в Review і
денормалізований профіль Borsch.profile.

Усі нові колонки nullable, без перезапису таблиць. scheme має default 2:
наявні рядки отримують 2 (стара схема), а колонка лишається nullable, щоб
старий код, якщо його відкотять без схеми, міг створювати оцінки (null
читається як 2). Відкат: migrate core 0010.
"""


from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0010_type_meat_check_constraint'),
    ]

    operations = [
        migrations.AddField(
            model_name='borsch',
            name='profile',
            field=models.JSONField(blank=True, help_text='Рахується сам з оцінок; не редагувати', null=True, verbose_name='Профіль (Який він)'),
        ),
        migrations.AddField(
            model_name='review',
            name='aftertaste',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='Післясмак (1–5)'),
        ),
        migrations.AddField(
            model_name='review',
            name='beet_amount',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='Буряк: скільки (1–3)'),
        ),
        migrations.AddField(
            model_name='review',
            name='beet_flavor',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='Буряк: відчуття на смак (1–5)'),
        ),
        migrations.AddField(
            model_name='review',
            name='density',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='Густина (1–10)'),
        ),
        migrations.AddField(
            model_name='review',
            name='meat_amount',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name="М'ясо: скільки (0 нема … 3 у кожній ложці)"),
        ),
        migrations.AddField(
            model_name='review',
            name='meat_taste',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name="М'ясо: смак (1–5)"),
        ),
        migrations.AddField(
            model_name='review',
            name='salt',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='Сіль (1–9, 5 саме те)'),
        ),
        migrations.AddField(
            model_name='review',
            name='scheme',
            field=models.PositiveSmallIntegerField(blank=True, default=2, null=True, verbose_name='Схема оцінки'),
        ),
        migrations.AddField(
            model_name='review',
            name='serving_taste',
            field=models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='Як подали (1–5)'),
        ),
        migrations.AddField(
            model_name='review',
            name='sides',
            field=models.JSONField(blank=True, null=True, verbose_name='Що принесли (коди; [] = нічого)'),
        ),
    ]
