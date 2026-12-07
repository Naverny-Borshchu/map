"""
Мапа пам'яті Борщу: звідки родом Борщ родини і куди він переїхав.

Пін ставить будь-хто, без входу. Тому тут немає ні імені користувача, ні
адреси: лише назва села чи міста, координати, округлені до сотих (близько
кілометра, щоб не вийшло точки чийогось дому), і кілька слів. IP і пристрій
зберігаються тільки як HMAC-відбиток (memory/limits.py): ними рахуються ліміти
й скарги, але назад в адресу їх не перетворити.

Статуси:
  visible  видно всім на мапі
  pending  чекає людину-модератора (премодерація, підозрілі слова, сплеск)
  hidden   приховано модератором або скаргами
"""

import uuid

from django.db import models


class MemoryPin(models.Model):
    VISIBLE = 'visible'
    PENDING = 'pending'
    HIDDEN = 'hidden'
    STATUSES = [
        (VISIBLE, 'Видно всім'),
        (PENDING, 'На перевірці'),
        (HIDDEN, 'Приховано'),
    ]

    WHO = [
        ('babusya', 'Бабуся'),
        ('prababusya', 'Прабабуся'),
        ('mama', 'Мама'),
        ('tato', 'Тато'),
        ('didus', 'Дідусь'),
        ('rodyna', 'Уся родина'),
        ('sam', 'Я сам(а)'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    from_name = models.CharField('Звідки родом', max_length=80)
    from_lat = models.DecimalField(max_digits=7, decimal_places=2)
    from_lng = models.DecimalField(max_digits=7, decimal_places=2)

    to_name = models.CharField('Де варять тепер', max_length=80, blank=True)
    to_lat = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    to_lng = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)

    since = models.PositiveSmallIntegerField('Відколи (рік, десятиліття)', null=True, blank=True)
    who = models.CharField('Від кого рецепт', max_length=16, choices=WHO, default='babusya')
    text = models.CharField('Що в ньому особливого', max_length=280)
    signature = models.CharField('Підпис', max_length=40, blank=True)
    lang = models.CharField(max_length=2, default='uk')

    status = models.CharField(max_length=10, choices=STATUSES, default=VISIBLE, db_index=True)
    moderation_reason = models.CharField('Чому на перевірці або прихований', max_length=255, blank=True)
    report_count = models.PositiveIntegerField(default=0)
    # коли модератор востаннє вирішив долю піна (показав чи сховав). Скарги до
    # цього моменту він уже бачив, тож сховати пін знову можуть лише нові.
    reviewed_at = models.DateTimeField('Коли вирішив модератор', null=True, blank=True)

    ip_hash = models.CharField(max_length=64, blank=True, db_index=True)
    device_hash = models.CharField(max_length=64, blank=True, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = "Пін мапи пам'яті"
        verbose_name_plural = "Піни мапи пам'яті"

    def __str__(self):
        route = f'{self.from_name} → {self.to_name}' if self.to_name else self.from_name
        return f'{route}: {self.text[:40]}'


class MemoryReport(models.Model):
    """Скарга на пін. Одна з одного IP-відбитка: інакше один браузер сховав би будь-що."""

    pin = models.ForeignKey(MemoryPin, on_delete=models.CASCADE, related_name='reports')
    reason = models.CharField(max_length=40, blank=True)
    ip_hash = models.CharField(max_length=64, blank=True, db_index=True)
    device_hash = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Скарга на пін'
        verbose_name_plural = 'Скарги на піни'
        constraints = [
            models.UniqueConstraint(fields=['pin', 'ip_hash'], name='memory_one_report_per_ip'),
        ]

    def __str__(self):
        return f'{self.pin_id}: {self.reason}'
