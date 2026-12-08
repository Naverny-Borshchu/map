"""
Перевірка нових фото (NAV-218): BorschPhoto (черга фото з правом
core.moderate_photos) і ServiceToken (ключ сторожа фото).

Лише дві нові порожні таблиці й одне право; наявні таблиці не змінюються.
Відкат: migrate core 0013 (таблиці зникають; файли в PENDING_PHOTOS_ROOT
лишаються на диску, схвалені фото вже в MEDIA_ROOT і photo_urls).
"""

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('core', '0013_fill_borsch_profile'),
    ]

    operations = [
        migrations.CreateModel(
            name='ServiceToken',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=100, verbose_name='Назва')),
                ('key_hash', models.CharField(editable=False, max_length=64, unique=True, verbose_name='sha256 ключа')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Створено')),
                ('last_used_at', models.DateTimeField(blank=True, null=True, verbose_name='Востаннє використано')),
                ('revoked', models.BooleanField(db_index=True, default=False, verbose_name='Відкликано')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='service_tokens', to=settings.AUTH_USER_MODEL, verbose_name='Користувач')),
            ],
            options={
                'verbose_name': 'Сервісний ключ',
                'verbose_name_plural': 'Сервісні ключі',
            },
        ),
        migrations.CreateModel(
            name='BorschPhoto',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('file_name', models.CharField(help_text='<uuid>.<розширення>', max_length=64, verbose_name='Файл')),
                ('kind', models.CharField(help_text='jpeg, png, heic, heif', max_length=8, verbose_name='Тип')),
                ('status', models.CharField(choices=[('pending', 'На перевірці'), ('approved', 'Схвалено'), ('rejected', 'Відхилено')], db_index=True, default='pending', max_length=10, verbose_name='Стан')),
                ('created_at', models.DateTimeField(auto_now_add=True, verbose_name='Завантажено')),
                ('decided_at', models.DateTimeField(blank=True, null=True, verbose_name='Вирішено')),
                ('decided_by', models.CharField(blank=True, help_text='ai або staff:<username>', max_length=160, verbose_name='Хто вирішив')),
                ('reason', models.TextField(blank=True, verbose_name='Причина')),
                ('verdict', models.JSONField(blank=True, null=True, verbose_name='Висновок AI')),
                ('photo_url', models.CharField(blank=True, max_length=255, verbose_name='URL після схвалення')),
                ('borsch', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='uploaded_photos', to='core.borsch', verbose_name='Борщ')),
                ('uploaded_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='uploaded_borsch_photos', to=settings.AUTH_USER_MODEL, verbose_name='Хто завантажив')),
            ],
            options={
                'verbose_name': 'Фото на перевірці',
                'verbose_name_plural': 'Фото на перевірці',
                'ordering': ['created_at', 'id'],
                'permissions': [('moderate_photos', 'Може перевіряти нові фото Борщу')],
            },
        ),
    ]
