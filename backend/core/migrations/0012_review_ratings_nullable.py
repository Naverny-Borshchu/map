"""
Шість критеріїв оцінки (rating_*, крім overall_rating) стають nullable: в
оцінці схеми 3 пропущений складник лишається null (core/scheme3.py).

Окремою міграцією від даних: на Postgres ALTER TABLE і зміна рядків в одній
транзакції сваряться через відкладені тригери FK. Зворотний SET NOT NULL
можливий, бо зворотна 0013 перед ним заповнює null значенням overall_rating.
"""


from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0011_review_scheme3_borsch_profile'),
    ]

    operations = [
        migrations.AlterField(
            model_name='review',
            name='rating_aftertaste',
            field=models.DecimalField(blank=True, decimal_places=1, help_text='Оцінка післясмаку (0-10)', max_digits=3, null=True, verbose_name='Післясмак'),
        ),
        migrations.AlterField(
            model_name='review',
            name='rating_beet',
            field=models.DecimalField(blank=True, decimal_places=1, help_text='Оцінка якості буряка (0-10)', max_digits=3, null=True, verbose_name='Буряк'),
        ),
        migrations.AlterField(
            model_name='review',
            name='rating_density',
            field=models.DecimalField(blank=True, decimal_places=1, help_text='Оцінка густоти (0-10)', max_digits=3, null=True, verbose_name='Густота'),
        ),
        migrations.AlterField(
            model_name='review',
            name='rating_meat',
            field=models.DecimalField(blank=True, decimal_places=1, help_text="Оцінка якості м'яса (0-10)", max_digits=3, null=True, verbose_name="М'ясо"),
        ),
        migrations.AlterField(
            model_name='review',
            name='rating_salt',
            field=models.DecimalField(blank=True, decimal_places=1, help_text='Оцінка солоності (0-10)', max_digits=3, null=True, verbose_name='Солоність'),
        ),
        migrations.AlterField(
            model_name='review',
            name='rating_serving',
            field=models.DecimalField(blank=True, decimal_places=1, help_text='Оцінка подачі (0-10)', max_digits=3, null=True, verbose_name='Подача'),
        ),
    ]
