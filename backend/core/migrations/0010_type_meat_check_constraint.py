"""
type_meat може бути лише одним із п'яти кодів (після 0009 інших у базі нема).

Окрема міграція, бо зміна даних (0009) і ALTER TABLE в одній транзакції на
Postgres сваряться через відкладені тригери FK. Перевірка 283 рядків миттєва.
Відкат: migrate core 0009 (обмеження знімається, дані не чіпає).
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0009_type_meat_codes'),
    ]

    operations = [
        migrations.AddConstraint(
            model_name='borsch',
            constraint=models.CheckConstraint(
                condition=models.Q(('type_meat__in', ['no_meat', 'chicken', 'pork', 'beef', 'other'])),
                name='borsch_type_meat_is_a_code',
            ),
        ),
    ]
