"""
Схема для уніфікації (14.11.2026): Borsch.created_by, Borsch.dish_features і
таблиця DataFixBackup для точного відкату міграцій даних 0008 і 0009.

Лише nullable колонки без значень за замовчуванням і нова порожня таблиця:
на Postgres без перезапису core_borsch. Обмеження на type_meat окремо, у
0010, після того як 0009 зведе дані до кодів (зміна даних і ALTER TABLE в
одній транзакції на Postgres сваряться через відкладені тригери FK).
Відкат: migrate core 0006.
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('core', '0006_tips_and_google_place_id'),
    ]

    operations = [
        migrations.CreateModel(
            name='DataFixBackup',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('migration', models.CharField(db_index=True, max_length=100, verbose_name='Міграція')),
                ('model', models.CharField(max_length=50, verbose_name='Модель')),
                ('object_id', models.CharField(max_length=64, verbose_name='ID запису')),
                ('field', models.CharField(max_length=50, verbose_name='Поле')),
                ('old_value', models.TextField(blank=True, null=True, verbose_name='Було')),
                ('new_value', models.TextField(blank=True, null=True, verbose_name='Стало')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Коли')),
            ],
            options={
                'verbose_name': 'Зміна з міграції даних',
                'verbose_name_plural': 'Зміни з міграцій даних',
            },
        ),
        migrations.AddField(
            model_name='borsch',
            name='created_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='created_borsches', to=settings.AUTH_USER_MODEL, verbose_name='Хто додав'),
        ),
        migrations.AddField(
            model_name='borsch',
            name='dish_features',
            field=models.TextField(blank=True, help_text='Вільний текст: ребро, копчене, квасоля тощо', null=True, verbose_name='Особливості страви'),
        ),
    ]
