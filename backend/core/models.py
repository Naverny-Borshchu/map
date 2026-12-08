"""
Моделі даних для додатку Core.

Тут визначені основні моделі предметної області:
- PlaceType (довідник типів закладів)
- Place (заклади харчування)
- Borsch (борщі як страви)
- UserProfile (профілі користувачів)
- Review (відгуки з оцінками)
- FavoriteBorsch (обрані борщі користувачів)
- Table, TableBorsch («Стіл»: спільна оцінка на застіллі чи дегустації)
- Tip, TipVote («Я знаю, тут є Борщ»: сіра миска на мапі)

Всі моделі нормалізовані та мають зв'язки ForeignKey/ManyToMany.
"""

import uuid
from django.db import models
from django.contrib.auth.models import User


# =============================================================================
# PlaceType — довідник типів закладів
# =============================================================================

class PlaceType(models.Model):
    """
    Довідковий класифікатор типів закладів.
    
    Використовується для валідації поля Place.type.
    Приклади: Ресторан, Кафе, Бістро, Паб.
    """
    
    code = models.CharField(
        max_length=50,
        unique=True,
        verbose_name='Код типу',
        help_text='Машинозчитуваний код (наприклад, RESTAURANT, CAFE)'
    )
    label = models.CharField(
        max_length=100,
        verbose_name='Назва типу',
        help_text='Відображувана назва українською (наприклад, "Ресторан")'
    )
    
    class Meta:
        """Мета-налаштування моделі PlaceType."""
        verbose_name = 'Тип закладу'
        verbose_name_plural = 'Типи закладів'
        # Унікальний хвіст сортування — див. коментар у Borsch.Meta.
        ordering = ['label', 'code']
        indexes = [
            models.Index(fields=['code']),
        ]
    
    def __str__(self):
        return self.label


# =============================================================================
# Place — заклади харчування (ресторани, кафе тощо)
# =============================================================================

class Place(models.Model):
    """
    Заклад харчування, де подають борщ.
    
    Містить основну інформацію: назва, адреса, координати,
    тип закладу. Має зв'язок один-до-багатьох з Borsch.
    """
    
    # Унікальний ідентифікатор (UUID для сумісності з фронтендом)
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        verbose_name='ID закладу'
    )
    
    # Основна інформація про заклад
    name = models.CharField(
        max_length=255,
        verbose_name='Назва закладу',
        help_text='Повна назва закладу (наприклад, "Пузата Хата")'
    )
    address = models.CharField(
        max_length=255,
        verbose_name='Адреса',
        help_text='Текстова адреса (наприклад, "Хрещатик, 25")'
    )
    
    # Координати для відображення на мапі
    # Зберігаємо як окремі поля для зручності фільтрації
    location_lat = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        verbose_name='Широта',
        help_text='Географічна широта (від -90 до 90)'
    )
    location_lng = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        verbose_name='Довгота',
        help_text='Географічна довгота (від -180 до 180)'
    )
    
    # Географічне розташування
    country = models.CharField(
        max_length=100,
        verbose_name='Країна',
        help_text='Назва країни (наприклад, "Україна")'
    )
    city = models.CharField(
        max_length=100,
        verbose_name='Місто',
        help_text='Назва міста (наприклад, "Київ")'
    )
    
    # Google Place ID (з Google Places): щоб той самий заклад не з'являвся
    # на мапі двічі (core/places.py). null у всіх закладах до 14.11.2026.
    google_place_id = models.CharField(
        max_length=255,
        unique=True,
        null=True,
        blank=True,
        verbose_name='Google Place ID',
        help_text='Ідентифікатор закладу в Google Places (необов\'язково)'
    )

    # Тип закладу (посилання на довідник)
    type = models.ForeignKey(
        PlaceType,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='places',
        verbose_name='Тип закладу',
        help_text='Категорія закладу з довідника'
    )
    
    # Системні поля для відстеження змін
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Дата створення'
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name='Дата оновлення'
    )
    
    class Meta:
        """Мета-налаштування моделі Place."""
        verbose_name = 'Заклад'
        verbose_name_plural = 'Заклади'
        # Унікальний хвіст сортування — див. коментар у Borsch.Meta:
        # заклади з однаковою назвою в базі є, і без нього сторінки
        # списку так само перекриваються.
        ordering = ['name', 'id']
        indexes = [
            models.Index(fields=['name']),
            models.Index(fields=['city']),
            models.Index(fields=['country']),
            models.Index(fields=['location_lat', 'location_lng']),
        ]
    
    def __str__(self):
        return f'{self.name} ({self.city})'


# =============================================================================
# Borsch — борщі як страви у закладах
# =============================================================================

class Borsch(models.Model):
    """
    Конкретний борщ (страва) у певному закладі.
    
    Містить інформацію про назву, тип м'яса, ціну, вагу,
    фото та агреговані оцінки. Кожен борщ належить одному
    закладу (Place) і може мати багато відгуків (Review).
    """
    
    # Унікальний ідентифікатор (UUID для сумісності)
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        verbose_name='ID борщу'
    )
    
    # Зв'язок із закладом (один заклад — багато борщів)
    place = models.ForeignKey(
        Place,
        on_delete=models.CASCADE,
        related_name='borsches',
        verbose_name='Заклад',
        help_text='Заклад, де подається цей борщ'
    )
    
    # Основна інформація про страву
    name = models.CharField(
        max_length=255,
        verbose_name='Назва борщу',
        help_text='Назва страви (наприклад, "Борщ з пампушками")'
    )
    
    # Тип м'яса (вибір з фіксованого переліку)
    TYPE_MEAT_CHOICES = [
        ('no_meat', "Без м'яса"),
        ('chicken', 'Курка'),
        ('pork', 'Свинина'),
        ('beef', 'Яловичина'),
        ('other', 'Інше'),
    ]
    type_meat = models.CharField(
        max_length=20,
        choices=TYPE_MEAT_CHOICES,
        default='other',
        verbose_name='Тип м\'яса',
        help_text='Категорія м\'яса у борщі'
    )
    
    # Ціна та вага (нормалізовані числові значення)
    price_uah = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        verbose_name='Ціна (грн)',
        help_text='Вартість порції у гривнях (без символів ₴, ≈)'
    )
    weight_grams = models.IntegerField(
        verbose_name='Вага (г)',
        help_text='Вага порції у грамах (ціле число)'
    )

    # Коли ціну й грамовку востаннє бачила людина (див. core/facts.py).
    # None означає «невідомо коли»: так у всіх записах до 14.11.2026 і в
    # кожного значення 0 («невідомо»). Застосунок перепитує, якщо значення
    # нема або дата старша за пів року.
    price_confirmed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Ціну підтверджено',
        help_text='Коли ціну востаннє вписали чи підтвердили'
    )
    weight_confirmed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Грамовку підтверджено',
        help_text='Коли грамовку востаннє вписали чи підтвердили'
    )
    
    # Особливості страви вільним текстом (ребро, копчене, квасоля). Сюди
    # міграція 0009 переклала описи, що лежали в type_meat. Через API поки
    # лише читається. null навмисно: якщо код відкотять, а схему лишать,
    # старий код створює борщ без цього поля, і NOT NULL його ламав би.
    dish_features = models.TextField(
        null=True,
        blank=True,
        verbose_name='Особливості страви',
        help_text='Вільний текст: ребро, копчене, квасоля тощо'
    )

    # Хто додав борщ (з 14.11.2026; у старих записів null). Автор може один
    # раз обрати тип м'яса, поки він «інше» (core/permissions.py).
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_borsches',
        verbose_name='Хто додав'
    )

    # Фотографії борщу
    # Тут буде збереження фото — поки що базовий ImageField
    photo_urls = models.JSONField(
        default=list,
        blank=True,
        verbose_name='URL фотографій',
        help_text='Список URL або шляхів до зображень борщу'
    )
    
    # Агреговані оцінки (середні значення по всіх відгуках)
    # Зберігаються для швидкого доступу без перерахунку
    rating_salt = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        default=0.0,
        verbose_name='Оцінка: солоність',
        help_text='Середня оцінка солоності (0-10)'
    )
    rating_meat = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        default=0.0,
        verbose_name='Оцінка: м\'ясо',
        help_text='Середня оцінка якості м\'яса (0-10)'
    )
    rating_beet = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        default=0.0,
        verbose_name='Оцінка: буряк',
        help_text='Середня оцінка якості буряка (0-10)'
    )
    rating_density = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        default=0.0,
        verbose_name='Оцінка: густота',
        help_text='Середня оцінка густоти (0-10)'
    )
    rating_aftertaste = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        default=0.0,
        verbose_name='Оцінка: післясмак',
        help_text='Середня оцінка післясмаку (0-10)'
    )
    rating_serving = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        default=0.0,
        verbose_name='Оцінка: подача',
        help_text='Середня оцінка подачі (0-10)'
    )
    overall_rating = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        default=0.0,
        verbose_name='Загальна оцінка',
        help_text='Середня загальна оцінка (0-10)'
    )

    # «Який він» з оцінок схеми 3 (і солоність / густина з каталогу
    # засновників): розподіл «скільки», середній смак, кількість. Рахується
    # разом із середніми (core/ratings.py), форма в core/scheme3.py.
    # null навмисно: старий код, якщо його відкотять без схеми, борщ без
    # цього поля створює.
    profile = models.JSONField(
        null=True,
        blank=True,
        verbose_name='Профіль (Який він)',
        help_text='Рахується сам з оцінок; не редагувати'
    )
    
    # Системні поля для відстеження змін
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Дата створення'
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name='Дата оновлення'
    )
    
    class Meta:
        """Мета-налаштування моделі Borsch."""
        verbose_name = 'Борщ'
        verbose_name_plural = 'Борщі'
        # Сортування мусить закінчуватись унікальним полем, інакше
        # посторінкова видача рветься: при рівних ключах Postgres не обіцяє
        # сталого порядку між запитами, а кожна сторінка — окремий запит із
        # власними LIMIT/OFFSET. Заміряно на проді 17.09.2026, до цієї правки:
        # /api/borsches/ віддавав 277 рядків на 14 сторінках, але лише 258
        # унікальних id — 15 записів приїжджали двічі (один аж на трьох
        # сторінках поспіль), тобто 19 борщів не показувались узагалі. Ключ
        # '-overall_rating, name' збігається у 172 записів із оцінкою 0.00,
        # тож рівних ключів тут більшість, а не виняток.
        ordering = ['-overall_rating', 'name', 'id']
        indexes = [
            models.Index(fields=['place', 'name']),
            models.Index(fields=['type_meat']),
            models.Index(fields=['price_uah']),
            models.Index(fields=['overall_rating']),
        ]
        # До 14.11.2026 тут лежав і вільний текст з імпорту («Невідомо»,
        # «телятина», «свиняче ребро»); міграція 0009 звела все до кодів, а
        # це обмеження не дає вільному тексту повернутись жодним шляхом.
        constraints = [
            models.CheckConstraint(
                condition=models.Q(type_meat__in=['no_meat', 'chicken', 'pork', 'beef', 'other']),
                name='borsch_type_meat_is_a_code',
            ),
        ]
    
    def __str__(self):
        return f'{self.name} ({self.place.name})'

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        from .facts import remember_loaded_facts
        remember_loaded_facts(instance)
        return instance

    def save(self, *args, **kwargs):
        """
        Нова ціна чи грамовка ставить дату «бачили зараз» на будь-якому шляху
        запису: API, адмінка, імпорт, shell (див. core/facts.py).
        """
        from .facts import FACTS, remember_loaded_facts, stamp_changed_facts
        if self.profile is None and self._state.adding:
            # Новий Борщ одразу з порожнім профілем тієї самої форми (core/scheme3.py).
            from .scheme3 import empty_profile
            self.profile = empty_profile()
        update_fields = kwargs.get('update_fields')
        stamped = stamp_changed_facts(self)
        if update_fields is not None and stamped:
            saved = set(update_fields)
            extra = {
                stamp for value_field, stamp, _ in FACTS
                if stamp in stamped and value_field in saved
            }
            kwargs['update_fields'] = list(saved | extra)
        super().save(*args, **kwargs)
        remember_loaded_facts(self)


# =============================================================================
# UserProfile — профілі користувачів
# =============================================================================

class UserProfile(models.Model):
    """
    Профіль користувача на основі Google OAuth.
    
    Розширює стандартну модель User додатковими полями:
    аватар, країна, локаль. Використовується для відгуків
    та персоналізації.
    """
    
    # Зв'язок зі стандартною моделлю користувача Django
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='profile',
        verbose_name='Користувач',
        help_text='Пов\'язаний обліковий запис Django User'
    )
    
    # Google OAuth ідентифікатор (sub з Google token)
    google_id = models.CharField(
        max_length=255,
        unique=True,
        null=True,
        blank=True,
        verbose_name='Google ID',
        help_text='Унікальний ідентифікатор з Google OAuth (sub)'
    )
    
    # Основна інформація з Google профілю
    given_name = models.CharField(
        max_length=100,
        verbose_name='Ім\'я',
        help_text='Ім\'я з Google профілю'
    )
    surname = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='Прізвище',
        help_text='Прізвище з Google профілю'
    )
    
    # Додаткові поля профілю
    country = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='Країна',
        help_text='Країна проживання (редагується користувачем)'
    )
    locale = models.CharField(
        max_length=20,
        blank=True,
        verbose_name='Локаль',
        help_text='Мова/регіон з Google профілю (наприклад, uk-UA)'
    )
    
    # Аватар (фото профілю)
    # Тут буде збереження фото — поки що базовий ImageField
    avatar_url = models.URLField(
        blank=True,
        verbose_name='URL аватара',
        help_text='Посилання на фото профілю (Google picture або завантажене)'
    )
    
    # Системні поля для відстеження змін
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Дата створення'
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name='Дата оновлення'
    )
    
    class Meta:
        """Мета-налаштування моделі UserProfile."""
        verbose_name = 'Профіль користувача'
        verbose_name_plural = 'Профілі користувачів'
        # Унікальний хвіст сортування — див. коментар у Borsch.Meta.
        ordering = ['given_name', 'surname', 'id']
        indexes = [
            models.Index(fields=['google_id']),
            models.Index(fields=['user']),
        ]
    
    def __str__(self):
        full_name = f'{self.given_name} {self.surname}'.strip()
        return full_name or self.user.email


# =============================================================================
# Review — відгуки з оцінками борщу
# =============================================================================

class Review(models.Model):
    """
    Відгук користувача про борщ з детальними оцінками.
    
    Містить текстовий коментар та оцінки по 6 критеріях
    плюс загальну оцінку. Кожен відгук належить одному
    борщу (Borsch) і одному користувачу (UserProfile).
    """
    
    # Унікальний ідентифікатор (UUID)
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        verbose_name='ID відгуку'
    )
    
    # Зв'язок з борщем (один борщ — багато відгуків)
    borsch = models.ForeignKey(
        Borsch,
        on_delete=models.CASCADE,
        related_name='reviews',
        verbose_name='Борщ',
        help_text='Борщ, до якого належить відгук'
    )
    
    # Зв'язок з користувачем (один користувач — багато відгуків)
    # Допускаємо null для тимчасових/анонімних користувачів
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='reviews',
        null=True,
        blank=True,
        verbose_name='Користувач',
        help_text='Автор відгуку (може бути null для тимчасових користувачів)'
    )
    
    # Тимчасовий ID для анонімних користувачів (якщо немає реального User)
    temp_user_id = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='Тимчасовий ID',
        help_text='ID для тимчасових користувачів (temp_user_...)'
    )

    # «Стіл»: оцінка, зроблена за спільним столом (див. Table). Для гостя без
    # акаунта temp_user_id тут містить 'table_guest:' + sha256 його токена
    # (сам токен ми не зберігаємо, бо temp_user_id публічний у /api/reviews/).
    table = models.ForeignKey(
        'Table',
        on_delete=models.CASCADE,
        related_name='reviews',
        null=True,
        blank=True,
        verbose_name='Стіл',
        help_text='Стіл, за яким зроблено оцінку (якщо є)'
    )
    # null=True навмисно: якщо код відкотять, а схему лишать, старий код
    # вставляє оцінки без цього поля, і NOT NULL без DB-default їх ламав би.
    guest_name = models.CharField(
        max_length=40,
        blank=True,
        null=True,
        verbose_name="Ім'я гостя",
        help_text="Ім'я, яке гість без акаунта назвав за столом"
    )

    # Автоматичний прапорець для ручної перевірки потенційних накруток.
    is_flagged = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name='Потребує модерації'
    )
    moderation_reason = models.CharField(
        max_length=255,
        blank=True,
        verbose_name='Причина модерації'
    )
    
    # Текст відгуку
    message = models.TextField(
        verbose_name='Текст відгуку',
        help_text='Коментар користувача про борщ'
    )
    
    # Оцінки по критеріях (діапазон 0-10). З «Оцінювання 3.0» (16.11.2026)
    # шість критеріїв nullable: в оцінці схеми 3 їх заповнює сервер із сирих
    # відповідей (core/scheme3.py), і пропущений складник лишається null.
    # overall_rating, як і раніше, обов'язковий.
    rating_salt = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        null=True,
        blank=True,
        verbose_name='Солоність',
        help_text='Оцінка солоності (0-10)'
    )
    rating_meat = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        null=True,
        blank=True,
        verbose_name='М\'ясо',
        help_text='Оцінка якості м\'яса (0-10)'
    )
    rating_beet = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        null=True,
        blank=True,
        verbose_name='Буряк',
        help_text='Оцінка якості буряка (0-10)'
    )
    rating_density = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        null=True,
        blank=True,
        verbose_name='Густота',
        help_text='Оцінка густоти (0-10)'
    )
    rating_aftertaste = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        null=True,
        blank=True,
        verbose_name='Післясмак',
        help_text='Оцінка післясмаку (0-10)'
    )
    rating_serving = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        null=True,
        blank=True,
        verbose_name='Подача',
        help_text='Оцінка подачі (0-10)'
    )
    overall_rating = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        verbose_name='Загальна оцінка',
        help_text='Загальна оцінка борщу (0-10)'
    )

    # «Оцінювання 3.0» (NAV-216): схема і сирі відповіді. scheme 2 = стара
    # (сім rating_* від клієнта), 3 = нова. null (рядок від старого коду)
    # читається як 2. Межі й перетворення в core/scheme3.py.
    scheme = models.PositiveSmallIntegerField(
        null=True, blank=True, default=2, verbose_name='Схема оцінки',
    )
    meat_amount = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="М'ясо: скільки (0 нема … 3 у кожній ложці)",
    )
    meat_taste = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="М'ясо: смак (1–5)",
    )
    beet_amount = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name='Буряк: скільки (1–3)',
    )
    beet_flavor = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name='Буряк: відчуття на смак (1–5)',
    )
    density = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name='Густина (1–10)',
    )
    salt = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name='Сіль (1–9, 5 саме те)',
    )
    sides = models.JSONField(
        null=True, blank=True, verbose_name='Що принесли (коди; [] = нічого)',
    )
    serving_taste = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name='Як подали (1–5)',
    )
    aftertaste = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name='Післясмак (1–5)',
    )
    
    # Системні поля для відстеження змін
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Дата створення'
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        null=True,
        verbose_name='Дата оновлення'
    )
    
    class Meta:
        """Мета-налаштування моделі Review."""
        verbose_name = 'Відгук'
        verbose_name_plural = 'Відгуки'
        # Унікальний хвіст сортування — див. коментар у Borsch.Meta.
        # Два відгуки, збережені в одну мілісекунду, це не гіпотеза:
        # оцінки прилітають пачкою з одного проходу майстра оцінювання.
        ordering = ['-created_at', 'id']
        indexes = [
            models.Index(fields=['borsch', '-created_at']),
            models.Index(fields=['user', '-created_at']),
        ]
        # За столом одна людина оцінює кожен борщ один раз (повторна оцінка
        # оновлює наявну). Поза столом обмежень, як і раніше, нема.
        constraints = [
            models.UniqueConstraint(
                fields=['table', 'borsch', 'user'],
                condition=models.Q(table__isnull=False, user__isnull=False),
                name='uniq_table_review_per_user',
            ),
            models.UniqueConstraint(
                fields=['table', 'borsch', 'temp_user_id'],
                condition=models.Q(table__isnull=False, user__isnull=True),
                name='uniq_table_review_per_guest',
            ),
        ]
    
    def __str__(self):
        author = self.user.username if self.user else (self.guest_name or self.temp_user_id)
        return f'Відгук від {author} на {self.borsch.name}'

    def save(self, *args, **kwargs):
        """
        Оцінка схеми 3: rating_* завжди з сирих відповідей (core/scheme3.py),
        на будь-якому шляху запису (API, Стіл, адмінка), а не лише в API.
        """
        if self.scheme == 3:
            from .scheme3 import CRITERIA, V3_FIELDS, to_legacy_ratings
            update_fields = kwargs.get('update_fields')
            if update_fields is None or set(update_fields) & set(V3_FIELDS + ('scheme',)):
                for field, value in to_legacy_ratings(
                    {f: getattr(self, f) for f in V3_FIELDS}
                ).items():
                    setattr(self, field, value)
                if update_fields is not None:
                    kwargs['update_fields'] = list(set(update_fields) | set(CRITERIA))
        super().save(*args, **kwargs)

    @property
    def counts_publicly(self):
        """
        Чи входить оцінка в публічний рейтинг борщу і в /api/reviews/.

        Той самий критерій, що core.ratings.public_reviews_q(), для одного
        запису. Правило й причини описані там.
        """
        if self.is_flagged:
            return False
        table = self.table
        if table is None or table.status == Table.STATUS_CLOSED:
            return True
        return not table.blind and self.user_id is not None


# =============================================================================
# FavoriteBorsch — обрані борщі користувачів
# =============================================================================

class FavoriteBorsch(models.Model):
    """
    Список обраних борщів користувача.
    
    Зв'язок many-to-many між UserProfile та Borsch.
    Дозволяє користувачам зберігати улюблені борщі.
    """
    
    # Унікальний ідентифікатор запису
    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        verbose_name='ID запису'
    )
    
    # Зв'язок з користувачем
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='favorite_borsches',
        verbose_name='Користувач',
        help_text='Користувач, який додав борщ до обраних'
    )
    
    # Зв'язок з борщем
    borsch = models.ForeignKey(
        Borsch,
        on_delete=models.CASCADE,
        related_name='favorited_by',
        verbose_name='Борщ',
        help_text='Борщ, доданий до обраних'
    )
    
    # Дата додавання до обраних
    added_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Дата додавання'
    )
    
    class Meta:
        """Мета-налаштування моделі FavoriteBorsch."""
        verbose_name = 'Обраний борщ'
        verbose_name_plural = 'Обрані борщі'
        unique_together = [['user', 'borsch']]  # Унікальна пара користувач-борщ
        # Унікальний хвіст сортування — див. коментар у Borsch.Meta.
        ordering = ['-added_at', 'id']
        indexes = [
            models.Index(fields=['user', '-added_at']),
            models.Index(fields=['borsch']),
        ]
    
    def __str__(self):
        return f'{self.user.username} — {self.borsch.name}'


# =============================================================================
# Table, TableBorsch: «Стіл», спільна оцінка на застіллі чи дегустації
# =============================================================================

class Table(models.Model):
    """
    «Стіл» з концепту «Оцінка Борщу 2.0» (14.11.2026).

    Ведучий один раз обирає заклад і борщі (з ціною й грамовкою) і отримує
    короткий код для QR і посилання. Гості за кодом одразу бачать питання
    про смак: ні закладу, ні ціни, ні фото обирати не треба. Ведучий бачить,
    скільки людей уже оцінило, і закриває стіл; після цього є підсумок.

    blind: дегустація наосліп. Поки стіл відкритий, борщі видно лише під
    номерами 1, 2, 3, без назв і фото; назви відкриваються після закриття.
    """

    STATUS_OPEN = 'open'
    STATUS_CLOSED = 'closed'
    STATUS_CHOICES = [
        (STATUS_OPEN, 'Відкритий'),
        (STATUS_CLOSED, 'Закритий'),
    ]

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        verbose_name='ID столу'
    )
    # Короткий код для QR і посилання (core/tables.py: 6 символів без 0/O/1/I/L).
    code = models.CharField(
        max_length=8,
        unique=True,
        editable=False,
        verbose_name='Код',
        help_text='Код для QR і посилання map.navernyborshchu.com/t/<код>'
    )
    # Акаунт ведучого. Якщо акаунт видалять, стіл і оцінки гостей лишаються.
    host = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='hosted_tables',
        verbose_name='Ведучий'
    )
    place = models.ForeignKey(
        Place,
        on_delete=models.CASCADE,
        related_name='tables',
        verbose_name='Заклад'
    )
    borsches = models.ManyToManyField(
        Borsch,
        through='TableBorsch',
        related_name='tables',
        verbose_name='Борщі'
    )
    title = models.CharField(
        max_length=120,
        blank=True,
        verbose_name='Назва',
        help_text='Необов\'язково, наприклад «День борщу у Львові»'
    )
    blind = models.BooleanField(
        default=False,
        verbose_name='Наосліп',
        help_text='Поки стіл відкритий, борщі видно лише під номерами'
    )
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default=STATUS_OPEN,
        db_index=True,
        verbose_name='Стан'
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Дата створення'
    )
    closed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Коли закрито'
    )

    class Meta:
        verbose_name = 'Стіл'
        verbose_name_plural = 'Столи'
        # Унікальний хвіст сортування, див. коментар у Borsch.Meta.
        ordering = ['-created_at', 'id']
        indexes = [
            models.Index(fields=['host', '-created_at']),
        ]

    def __str__(self):
        return f'Стіл {self.code} ({self.place.name})'

    @property
    def is_open(self):
        return self.status == self.STATUS_OPEN

    def save(self, *args, **kwargs):
        if not self.code:
            from .tables import generate_table_code
            self.code = generate_table_code()
        super().save(*args, **kwargs)


class TableBorsch(models.Model):
    """
    Борщ на столі під своїм номером (1, 2, 3...).

    Номер потрібен для дегустації наосліп: гості оцінюють «Борщ №2», не
    знаючи, який це. Тому й API столу працює з номерами, а не з id борщу.
    """

    table = models.ForeignKey(
        Table,
        on_delete=models.CASCADE,
        related_name='entries',
        verbose_name='Стіл'
    )
    borsch = models.ForeignKey(
        Borsch,
        on_delete=models.CASCADE,
        related_name='table_entries',
        verbose_name='Борщ'
    )
    position = models.PositiveSmallIntegerField(
        verbose_name='Номер',
        help_text='Номер борщу на столі, з 1'
    )

    class Meta:
        verbose_name = 'Борщ на столі'
        verbose_name_plural = 'Борщі на столі'
        constraints = [
            models.UniqueConstraint(fields=['table', 'position'], name='uniq_table_position'),
            models.UniqueConstraint(fields=['table', 'borsch'], name='uniq_table_borsch'),
        ]

    def __str__(self):
        return f'{self.table.code} №{self.position}: {self.borsch.name}'


# =============================================================================
# Tip, TipVote: «Я знаю, тут є Борщ»
# =============================================================================

class Tip(models.Model):
    """
    Підказка «тут є Борщ» (концепт «Оцінка Борщу 2.0», етап 3).

    Найкоротший внесок: заклад і «Тут є Борщ», опційно коротка примітка (назва
    борщу, ціна з меню). Ні оцінки, ні ціни. На мапі це сіра миска «Кажуть,
    тут є Борщ. Будь першим, хто оцінить».

    Стан (core/tips.py):
    - open: щойно додана;
    - confirmed: ще одна людина (не автор) підтвердила «так, є»;
    - gone: двоє сказали «вже нема», або staff;
    - converted: борщ у цьому закладі отримав першу публічну оцінку, і
      підказка стала звичайною міткою (ставиться сама, core/signals.py).
    """

    STATUS_OPEN = 'open'
    STATUS_CONFIRMED = 'confirmed'
    STATUS_GONE = 'gone'
    STATUS_CONVERTED = 'converted'
    STATUS_CHOICES = [
        (STATUS_OPEN, 'Нова'),
        (STATUS_CONFIRMED, 'Підтверджена'),
        (STATUS_GONE, 'Вже нема'),
        (STATUS_CONVERTED, 'Оцінено'),
    ]
    ACTIVE_STATUSES = (STATUS_OPEN, STATUS_CONFIRMED)

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        verbose_name='ID підказки'
    )
    place = models.ForeignKey(
        Place,
        on_delete=models.CASCADE,
        related_name='tips',
        verbose_name='Заклад'
    )
    note = models.CharField(
        max_length=140,
        blank=True,
        default='',
        verbose_name='Примітка',
        help_text='Необов\'язково: назва борщу, ціна з меню'
    )
    # Якщо акаунт видалять, підказка лишається.
    author = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='tips',
        verbose_name='Автор'
    )
    status = models.CharField(
        max_length=12,
        choices=STATUS_CHOICES,
        default=STATUS_OPEN,
        db_index=True,
        verbose_name='Стан'
    )
    status_changed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Коли змінився стан'
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Дата створення'
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name='Дата оновлення'
    )

    class Meta:
        verbose_name = 'Підказка «тут є Борщ»'
        verbose_name_plural = 'Підказки «тут є Борщ»'
        # Унікальний хвіст сортування, див. коментар у Borsch.Meta.
        ordering = ['-created_at', 'id']
        indexes = [
            models.Index(fields=['place', 'status']),
        ]

    def __str__(self):
        return f'Тут є Борщ: {self.place.name} ({self.get_status_display()})'

    @property
    def is_active(self):
        return self.status in self.ACTIVE_STATUSES


class TipVote(models.Model):
    """«Так, є» чи «вже нема» від однієї людини; один голос на підказку."""

    KIND_CONFIRM = 'confirm'
    KIND_GONE = 'gone'
    KIND_CHOICES = [
        (KIND_CONFIRM, 'Так, є'),
        (KIND_GONE, 'Вже нема'),
    ]

    tip = models.ForeignKey(
        Tip,
        on_delete=models.CASCADE,
        related_name='votes',
        verbose_name='Підказка'
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='tip_votes',
        verbose_name='Хто'
    )
    kind = models.CharField(
        max_length=10,
        choices=KIND_CHOICES,
        verbose_name='Голос'
    )
    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name='Дата'
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name='Дата зміни'
    )

    class Meta:
        verbose_name = 'Голос за підказку'
        verbose_name_plural = 'Голоси за підказки'
        constraints = [
            models.UniqueConstraint(fields=['tip', 'user'], name='uniq_tip_vote_per_user'),
        ]

    def __str__(self):
        return f'{self.get_kind_display()}: {self.tip_id}'


# =============================================================================
# DataFixBackup: старі значення для зворотних міграцій даних
# =============================================================================

class DataFixBackup(models.Model):
    """
    Що міграція даних змінила і яким воно було, рядок за рядком.

    Зворотна міграція бере звідси старі значення й відновлює їх точно, навіть
    для рядків, яких не було в знімку на день написання міграції. Відновлює
    лише там, де значення досі те, яке поставила міграція: пізнішу ручну
    правку не перетирає. Заодно це журнал «що саме змінилось» (адмінка).
    """

    migration = models.CharField(max_length=100, db_index=True, verbose_name='Міграція')
    model = models.CharField(max_length=50, verbose_name='Модель')
    object_id = models.CharField(max_length=64, verbose_name='ID запису')
    field = models.CharField(max_length=50, verbose_name='Поле')
    old_value = models.TextField(null=True, blank=True, verbose_name='Було')
    new_value = models.TextField(null=True, blank=True, verbose_name='Стало')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Коли')

    class Meta:
        verbose_name = 'Зміна з міграції даних'
        verbose_name_plural = 'Зміни з міграцій даних'

    def __str__(self):
        return f'{self.migration}: {self.model}.{self.field} {self.object_id}'


# =============================================================================
# BorschPhoto: нові фото проходять перевірку (NAV-218)
# =============================================================================

class BorschPhoto(models.Model):
    """
    Фото Борщу від людини, яке ще треба перевірити (Андрій 16.11.2026: «щоб
    там точно не було чогось що не борщ»).

    pending: файл лежить у settings.PENDING_PHOTOS_ROOT (поза MEDIA_ROOT, nginx
    його не віддає) і в photo_urls не потрапляє. approved: файл переїхав у
    MEDIA_ROOT/borsches/<id>/photos/ і його URL дописано в Borsch.photo_urls.
    rejected: файл лишається закритим, для перегляду staff.
    Логіка в core/photo_moderation.py.
    """

    STATUS_PENDING = 'pending'
    STATUS_APPROVED = 'approved'
    STATUS_REJECTED = 'rejected'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'На перевірці'),
        (STATUS_APPROVED, 'Схвалено'),
        (STATUS_REJECTED, 'Відхилено'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    borsch = models.ForeignKey(
        Borsch, on_delete=models.CASCADE, related_name='uploaded_photos', verbose_name='Борщ',
    )
    file_name = models.CharField(max_length=64, verbose_name='Файл', help_text='<uuid>.<розширення>')
    kind = models.CharField(max_length=8, verbose_name='Тип', help_text='jpeg, png, heic, heif')
    status = models.CharField(
        max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True, verbose_name='Стан',
    )
    uploaded_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='uploaded_borsch_photos',
        verbose_name='Хто завантажив',
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Завантажено')
    decided_at = models.DateTimeField(null=True, blank=True, verbose_name='Вирішено')
    decided_by = models.CharField(
        max_length=160, blank=True, verbose_name='Хто вирішив', help_text='ai або staff:<username>',
    )
    reason = models.TextField(blank=True, verbose_name='Причина')
    verdict = models.JSONField(null=True, blank=True, verbose_name='Висновок AI')
    photo_url = models.CharField(max_length=255, blank=True, verbose_name='URL після схвалення')

    class Meta:
        verbose_name = 'Фото на перевірці'
        verbose_name_plural = 'Фото на перевірці'
        # Найстаріші першими (черга перевірки); унікальний хвіст, див. Borsch.Meta.
        ordering = ['created_at', 'id']
        permissions = [
            ('moderate_photos', 'Може перевіряти нові фото Борщу'),
        ]

    def __str__(self):
        return f'Фото {self.file_name} ({self.get_status_display()})'


class ServiceToken(models.Model):
    """
    Ключ для служби без людини (сторож фото): `Authorization: Service <ключ>`.

    Входу за паролем в API нема (лише Google), тож сторож ходить із цим ключем
    від імені свого звичайного (не staff) користувача. Зберігається лише sha256
    ключа; сам ключ друкує один раз команда create_photo_guard_user. Діє лише
    на ендпоінтах модерації фото (core/views_photos.py), тож навіть
    злитий ключ нічого, крім перевірки фото, не дає.
    """

    name = models.CharField(max_length=100, verbose_name='Назва')
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='service_tokens', verbose_name='Користувач',
    )
    key_hash = models.CharField(max_length=64, unique=True, editable=False, verbose_name='sha256 ключа')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Створено')
    last_used_at = models.DateTimeField(null=True, blank=True, verbose_name='Востаннє використано')
    revoked = models.BooleanField(default=False, db_index=True, verbose_name='Відкликано')

    class Meta:
        verbose_name = 'Сервісний ключ'
        verbose_name_plural = 'Сервісні ключі'

    def __str__(self):
        return f'{self.name} ({self.user.username}){" відкликано" if self.revoked else ""}'


# =============================================================================
# BorschCheck: AI дивиться на новий Борщ і на нову назву (NAV-228)
# =============================================================================

class BorschCheck(models.Model):
    """
    Черга того, що після людини перевіряє AI (сторож двійників).

    Андрій 24.11.2026 після дегустації в «Глеку»: «додали інший борщ, тому що
    назва відрізнялася ... треба якась постмодерація, що аїшка може подивитися»
    і «не було функціоналу зміни назви».

    kind=new: новий Борщ у закладі, де вже є інші. AI вирішує, чи це той самий
    Борщ під іншою назвою (тоді новий зливається в старий, core/borsch_merge.py),
    чи окрема страва. kind=rename: людина пропонує нову назву наявного Борщу;
    AI пропускає лише назву того самого Борщу (не іншої страви, не сміття).

    borsch: про який Борщ. Після злиття сам Борщ видалено, тож FK стає null, а
    subject_id лишається: за ним старі посилання /borsch/<id> ведуть на
    merged_into. undo: усе, щоб скасувати злиття (core/borsch_merge.unmerge).
    """

    KIND_NEW = 'new'
    KIND_RENAME = 'rename'
    KIND_CHOICES = [
        (KIND_NEW, 'Новий Борщ: чи не двійник'),
        (KIND_RENAME, 'Нова назва'),
    ]

    STATUS_PENDING = 'pending'
    STATUS_DISTINCT = 'distinct'
    STATUS_MERGED = 'merged'
    STATUS_RENAMED = 'renamed'
    STATUS_REJECTED = 'rejected'
    STATUS_UNSURE = 'unsure'
    STATUS_GONE = 'gone'
    STATUS_UNDONE = 'undone'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Чекає на AI'),
        (STATUS_DISTINCT, 'Окремий Борщ'),
        (STATUS_MERGED, 'Злито з наявним'),
        (STATUS_RENAMED, 'Назву змінено'),
        (STATUS_REJECTED, 'Назву відхилено'),
        (STATUS_UNSURE, 'AI не впевнений: подивитись людині'),
        (STATUS_GONE, 'Борщу вже нема'),
        (STATUS_UNDONE, 'Злиття скасовано'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, verbose_name='Що перевіряємо')
    borsch = models.ForeignKey(
        Borsch, on_delete=models.SET_NULL, null=True, blank=True, related_name='checks', verbose_name='Борщ',
    )
    subject_id = models.UUIDField(db_index=True, verbose_name='ID Борщу', help_text='лишається й після злиття')
    subject_name = models.CharField(max_length=255, blank=True, verbose_name='Назва Борщу на час перевірки')
    place = models.ForeignKey(
        Place, on_delete=models.CASCADE, related_name='borsch_checks', verbose_name='Заклад',
    )
    proposed_name = models.CharField(max_length=255, blank=True, verbose_name='Запропонована назва')
    proposed_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='borsch_checks',
        verbose_name='Хто запропонував',
    )
    status = models.CharField(
        max_length=10, choices=STATUS_CHOICES, default=STATUS_PENDING, db_index=True, verbose_name='Стан',
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Створено')
    decided_at = models.DateTimeField(null=True, blank=True, verbose_name='Вирішено')
    decided_by = models.CharField(
        max_length=160, blank=True, verbose_name='Хто вирішив', help_text='ai або staff:<username>',
    )
    reason = models.TextField(blank=True, verbose_name='Причина')
    verdict = models.JSONField(null=True, blank=True, verbose_name='Висновок AI')
    # Не FK: якщо Борщ, у який злили, пізніше теж зіллють, посилання має лишитись
    # (ланцюжок core/borsch_merge.merged_target_id).
    merged_into_ref = models.UUIDField(null=True, blank=True, db_index=True, verbose_name='Злито в (ID Борщу)')
    undo = models.JSONField(null=True, blank=True, verbose_name='Як скасувати злиття')

    class Meta:
        verbose_name = 'Перевірка Борщу'
        verbose_name_plural = 'Перевірки Борщів (двійники й назви)'
        # Найстаріші першими (черга); унікальний хвіст, див. Borsch.Meta.
        ordering = ['created_at', 'id']
        indexes = [models.Index(fields=['status', 'created_at'])]
        permissions = [
            ('moderate_borsches', 'Може вирішувати перевірки Борщів (двійники й назви)'),
        ]

    def __str__(self):
        what = self.proposed_name if self.kind == self.KIND_RENAME else self.subject_name
        return f'{self.get_kind_display()}: {what} ({self.get_status_display()})'
