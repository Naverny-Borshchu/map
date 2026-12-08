"""
Налаштування Django адмін-панелі для моделей додатку Core.

Цей файл реєструє всі моделі в адмін-панелі та налаштовує:
- list_display: поля для відображення у списку
- search_fields: поля для пошуку
- list_filter: фільтри у правій панелі
- inlines: пов'язані моделі для редагування на одній сторінці

Адмін-панель доступна за адресою: /admin/
"""

from django.contrib import admin
from django.db import models
from django.utils.translation import gettext_lazy as _
from .models import PlaceType, Place, Borsch, UserProfile, Review, FavoriteBorsch, Table, TableBorsch, Tip, TipVote, DataFixBackup, BorschPhoto, ServiceToken, BorschCheck
from . import admin_extra  # noqa: F401  (додає кастомні сторінки в /admin/)


# =============================================================================
# PlaceType — адмін-панель
# =============================================================================

@admin.register(PlaceType)
class PlaceTypeAdmin(admin.ModelAdmin):
    """
    Налаштування адмін-панелі для типів закладів.
    
    Дозволяє швидко переглядати та редагувати довідник типів.
    """
    list_display = ['code', 'label']
    search_fields = ['label', 'code']
    ordering = ['label']


# =============================================================================
# Place — адмін-панель
# =============================================================================

class BorschInline(admin.TabularInline):
    """
    Вбудований список борщів для сторінки закладу.
    
    Дозволяє переглядати та редагувати борщі прямо на сторінці закладу.
    """
    model = Borsch
    extra = 0
    fields = ['name', 'type_meat', 'price_uah', 'overall_rating']
    readonly_fields = ['overall_rating']


@admin.register(Place)
class PlaceAdmin(admin.ModelAdmin):
    """
    Налаштування адмін-панелі для закладів.
    
    Основні інструменти для управління закладами.
    """
    list_display = ['name', 'city', 'type', 'address', 'created_at']
    list_filter = ['city', 'country', 'type']
    search_fields = ['name', 'address', 'city']
    readonly_fields = ['id', 'created_at', 'updated_at']
    inlines = [BorschInline]
    ordering = ['name']
    
    fieldsets = (
        (_('Основна інформація'), {
            'fields': ('id', 'name', 'address', 'type', 'google_place_id')
        }),
        (_('Географічне розташування'), {
            'fields': ('country', 'city', 'location_lat', 'location_lng')
        }),
        (_('Системна інформація'), {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )


# =============================================================================
# Borsch — адмін-панель
# =============================================================================

class ReviewInline(admin.TabularInline):
    """
    Вбудований список відгуків для сторінки борщу.
    
    Дозволяє переглядати відгуки про конкретний борщ.
    """
    model = Review
    extra = 0
    fields = ['user', 'message', 'overall_rating', 'created_at']
    readonly_fields = ['user', 'message', 'overall_rating', 'created_at']
    can_delete = True


@admin.register(Borsch)
class BorschAdmin(admin.ModelAdmin):
    """
    Налаштування адмін-панелі для борщів.
    
    Дозволяє управляти стравами та переглядати відгуки.
    """
    list_display = ['name', 'place', 'type_meat', 'price_uah', 'weight_grams', 'overall_rating']
    list_filter = ['type_meat', 'place']
    search_fields = ['name', 'place__name']
    readonly_fields = ['id', 'created_at', 'updated_at', 'price_confirmed_at', 'weight_confirmed_at', 'created_by', 'profile']
    inlines = [ReviewInline]
    ordering = ['-overall_rating', 'name']
    
    fieldsets = (
        (_('Основна інформація'), {
            'fields': ('id', 'name', 'place', 'type_meat', 'dish_features', 'created_by')
        }),
        (_('Характеристики'), {
            'fields': (
                'price_uah', 'price_confirmed_at',
                'weight_grams', 'weight_confirmed_at',
                'photo_urls',
            ),
            'description': _(
                '0 означає «невідомо». Нова ціна чи грамовка сама ставить '
                'дату підтвердження.'
            ),
        }),
        (_('Агреговані оцінки'), {
            'fields': (
                'rating_salt', 'rating_meat', 'rating_beet',
                'rating_density', 'rating_aftertaste', 'rating_serving',
                'overall_rating'
            ),
            'description': _('Ці оцінки обчислюються автоматично на основі відгуків')
        }),
        (_('Який він (Оцінювання 3.0)'), {
            'fields': ('profile',),
            'description': _('Рахується сам з оцінок схеми 3 і каталогу засновників'),
            'classes': ('collapse',)
        }),
        (_('Системна інформація'), {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

    def save_model(self, request, obj, form, change):
        """Борщ, доданий в адмінці, теж має автора (з 14.11.2026)."""
        if not change and obj.created_by_id is None:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


# =============================================================================
# UserProfile — адмін-панель
# =============================================================================

@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    """
    Налаштування адмін-панелі для профілів користувачів.
    
    Дозволяє переглядати та редагувати профілі користувачів.
    """
    list_display = ['get_full_name', 'user', 'email', 'country', 'created_at']
    list_filter = ['country']
    search_fields = ['given_name', 'surname', 'user__email', 'google_id']
    readonly_fields = ['user', 'google_id', 'created_at', 'updated_at']
    ordering = ['given_name']
    # Django 5.x попереджає, що схема за замовчуванням для URL без схеми
    # зміниться з http на https у 6.0; беремо https уже зараз.
    formfield_overrides = {models.URLField: {'assume_scheme': 'https'}}
    
    fieldsets = (
        (_('Основна інформація'), {
            'fields': ('user', 'google_id')
        }),
        (_('Персональні дані'), {
            'fields': ('given_name', 'surname', 'country', 'locale')
        }),
        (_('Аватар'), {
            'fields': ('avatar_url',),
            'description': _('URL фото профілю з Google або завантажене зображення')
        }),
        (_('Системна інформація'), {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
    
    @admin.display(description=_('Повне ім\'я'))
    def get_full_name(self, obj):
        """Повертає повне ім'я користувача."""
        full_name = f'{obj.given_name} {obj.surname}'.strip()
        return full_name or '—'
    
    @admin.display(description=_('Email'))
    def email(self, obj):
        """Повертає email користувача."""
        return obj.user.email


# =============================================================================
# Review — адмін-панель
# =============================================================================

@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    """
    Налаштування адмін-панелі для відгуків.
    
    Основний інструмент для модерації відгуків.
    """
    list_display = ['get_author', 'borsch', 'overall_rating', 'is_flagged', 'table', 'created_at']
    list_filter = ['is_flagged', 'borsch__place', 'created_at']
    search_fields = ['message', 'user__username', 'borsch__name', 'guest_name', 'table__code']
    # Стіл не міняємо руками: від нього залежить, чи входить оцінка в рейтинг.
    readonly_fields = ['id', 'created_at', 'updated_at', 'table']
    ordering = ['-created_at']
    date_hierarchy = 'created_at'
    
    fieldsets = (
        (_('Основна інформація'), {
            'fields': ('id', 'borsch', 'user', 'temp_user_id', 'table', 'guest_name')
        }),
        (_('Відгук'), {
            'fields': ('message', 'is_flagged', 'moderation_reason')
        }),
        (_('Оцінки'), {
            'fields': (
                'rating_salt', 'rating_meat', 'rating_beet',
                'rating_density', 'rating_aftertaste', 'rating_serving',
                'overall_rating'
            )
        }),
        (_('Оцінювання 3.0 (схема 3)'), {
            'fields': (
                'scheme', 'meat_amount', 'meat_taste', 'beet_amount', 'beet_flavor',
                'density', 'salt', 'sides', 'serving_taste', 'aftertaste',
            ),
            'description': _('Сирі відповіді схеми 3; rating_* з них рахує сервер'),
            'classes': ('collapse',)
        }),
        (_('Системна інформація'), {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
    
    @admin.display(description=_('Автор'))
    def get_author(self, obj):
        """Повертає ім'я автора відгуку."""
        if obj.user:
            return obj.user.username
        if obj.guest_name:
            return f'{obj.guest_name} (гість)'
        return obj.temp_user_id or _('Анонім')


# =============================================================================
# FavoriteBorsch — адмін-панель
# =============================================================================

@admin.register(FavoriteBorsch)
class FavoriteBorschAdmin(admin.ModelAdmin):
    """
    Налаштування адмін-панелі для обраних борщів.
    
    Дозволяє переглядати, які користувачі додали борщі до обраних.
    """
    list_display = ['user', 'borsch', 'added_at']
    list_filter = ['added_at', 'borsch__place']
    search_fields = ['user__username', 'borsch__name']
    readonly_fields = ['id', 'added_at']
    ordering = ['-added_at']
    date_hierarchy = 'added_at'


# =============================================================================
# Table: адмін-панель «Столу»
# =============================================================================

class TableBorschInline(admin.TabularInline):
    """Борщі на столі під своїми номерами."""
    model = TableBorsch
    extra = 0
    fields = ['position', 'borsch']
    raw_id_fields = ['borsch']


class TableReviewInline(admin.TabularInline):
    """Оцінки за столом (лише перегляд; видалити можна)."""
    model = Review
    fk_name = 'table'
    extra = 0
    fields = ['borsch', 'user', 'guest_name', 'overall_rating', 'created_at']
    readonly_fields = ['borsch', 'user', 'guest_name', 'overall_rating', 'created_at']
    can_delete = True
    show_change_link = True


@admin.register(Table)
class TableAdmin(admin.ModelAdmin):
    """
    Столи. Закрити стіл можна, змінивши «Стан» на «Закритий»: рейтинг
    борщів перерахується сам (сигнал Table.post_save). Видалення столу
    видаляє і всі оцінки за ним: так прибирають накрутку.
    """
    list_display = ['code', 'place', 'host', 'status', 'blind', 'title', 'created_at']
    list_filter = ['status', 'blind', 'created_at']
    search_fields = ['code', 'title', 'place__name', 'host__username']
    readonly_fields = ['id', 'code', 'created_at']
    raw_id_fields = ['place', 'host']
    inlines = [TableBorschInline, TableReviewInline]
    ordering = ['-created_at']

    def save_model(self, request, obj, form, change):
        from django.utils import timezone
        if obj.status == Table.STATUS_CLOSED and obj.closed_at is None:
            obj.closed_at = timezone.now()
        elif obj.status == Table.STATUS_OPEN:
            obj.closed_at = None
        super().save_model(request, obj, form, change)


# =============================================================================
# Tip: адмін-панель «Тут є Борщ»
# =============================================================================

class TipVoteInline(admin.TabularInline):
    """Голоси «так, є» / «вже нема» (лише перегляд; видалити можна)."""
    model = TipVote
    extra = 0
    fields = ['user', 'kind', 'created_at']
    readonly_fields = ['user', 'kind', 'created_at']
    can_delete = True


@admin.register(Tip)
class TipAdmin(admin.ModelAdmin):
    """
    Підказки «тут є Борщ». Стан рахується з голосів (core/tips.py); тут його
    можна виправити руками, а спам видалити.
    """
    list_display = ['place', 'status', 'note', 'author', 'created_at']
    list_filter = ['status', 'created_at']
    search_fields = ['place__name', 'place__city', 'note', 'author__username']
    readonly_fields = ['id', 'created_at', 'updated_at', 'status_changed_at']
    raw_id_fields = ['place', 'author']
    inlines = [TipVoteInline]
    ordering = ['-created_at']


# =============================================================================
# DataFixBackup: журнал міграцій даних (лише перегляд)
# =============================================================================

@admin.register(DataFixBackup)
class DataFixBackupAdmin(admin.ModelAdmin):
    """Що змінили міграції даних 0008 і 0009 і яким воно було."""
    list_display = ['migration', 'model', 'field', 'old_value', 'new_value', 'object_id', 'created_at']
    list_filter = ['migration', 'model', 'field']
    search_fields = ['object_id', 'old_value', 'new_value']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# =============================================================================
# BorschPhoto: перевірка нових фото (NAV-218)
# =============================================================================

@admin.register(BorschPhoto)
class BorschPhotoAdmin(admin.ModelAdmin):
    """
    Фото від людей: черга перевірки. Мініатюра йде через захищений перегляд
    файла (лише для staff, бо файл на перевірці поза MEDIA_ROOT). Дії
    «Схвалити» і «Відхилити» роблять те саме, що й POST /api/photo-moderation/{id}/decide/.
    """
    list_display = ['thumbnail', 'borsch', 'status', 'uploaded_by', 'created_at', 'decided_by', 'reason']
    list_filter = ['status', 'created_at']
    search_fields = ['borsch__name', 'borsch__place__name', 'uploaded_by__username', 'reason']
    readonly_fields = [
        'id', 'preview', 'borsch', 'file_name', 'kind', 'status', 'uploaded_by', 'created_at',
        'decided_at', 'decided_by', 'reason', 'verdict', 'photo_url',
    ]
    fields = readonly_fields
    ordering = ['created_at']
    actions = ['approve_selected', 'reject_selected']

    def has_add_permission(self, request):
        return False

    def get_urls(self):
        from django.urls import path
        custom = [
            path(
                '<uuid:photo_id>/file/',
                self.admin_site.admin_view(self.file_view),
                name='core_borschphoto_file',
            ),
        ]
        return custom + super().get_urls()

    def file_view(self, request, photo_id):
        from django.http import FileResponse, Http404
        from .photo_moderation import CONTENT_TYPES, file_path
        photo = BorschPhoto.objects.filter(pk=photo_id).first()
        if photo is None or not self.has_view_permission(request, photo):
            raise Http404('Фото не знайдено.')
        path = file_path(photo)
        if not path.exists():
            raise Http404('Файл фото не знайдено.')
        response = FileResponse(open(path, 'rb'), content_type=CONTENT_TYPES.get(photo.kind, 'application/octet-stream'))
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        return response

    def _file_url(self, obj):
        from django.urls import reverse
        return reverse('admin:core_borschphoto_file', args=[obj.pk])

    @admin.display(description='Фото')
    def thumbnail(self, obj):
        from django.utils.html import format_html
        if obj.kind in ('heic', 'heif'):
            return format_html('<a href="{}">HEIC</a>', self._file_url(obj))
        return format_html('<img src="{}" style="max-height:80px;max-width:120px" alt="">', self._file_url(obj))

    @admin.display(description='Перегляд')
    def preview(self, obj):
        from django.utils.html import format_html
        return format_html(
            '<a href="{0}"><img src="{0}" style="max-height:400px;max-width:600px" alt=""></a>',
            self._file_url(obj),
        )

    def _decide(self, request, queryset, decision):
        from .photo_moderation import PhotoNotPending, decide
        done = skipped = 0
        for photo in queryset:
            try:
                decide(photo.pk, decision, f'staff:{request.user.username}', reason='Рішення в адмінці')
                done += 1
            except PhotoNotPending:
                skipped += 1
        self.message_user(request, f'Готово: {done}, пропущено (вже вирішені чи без файла): {skipped}.')

    @admin.action(description='Схвалити (опублікувати)')
    def approve_selected(self, request, queryset):
        self._decide(request, queryset, 'approve')

    @admin.action(description='Відхилити')
    def reject_selected(self, request, queryset):
        self._decide(request, queryset, 'reject')


@admin.register(ServiceToken)
class ServiceTokenAdmin(admin.ModelAdmin):
    """Сервісні ключі. Сирий ключ не зберігається; новий дає create_photo_guard_user."""
    list_display = ['name', 'user', 'created_at', 'last_used_at', 'revoked']
    list_filter = ['revoked']
    readonly_fields = ['name', 'user', 'created_at', 'last_used_at', 'revoked']
    exclude = ['key_hash']
    actions = ['revoke_selected']

    def has_add_permission(self, request):
        return False

    @admin.action(description='Відкликати')
    def revoke_selected(self, request, queryset):
        count = queryset.update(revoked=True)
        self.message_user(request, f'Відкликано: {count}.')


# =============================================================================
# BorschCheck: двійники й нові назви (NAV-228)
# =============================================================================

@admin.register(BorschCheck)
class BorschCheckAdmin(admin.ModelAdmin):
    """
    Що AI вирішив про новий Борщ (двійник чи окремий) і про нові назви, і що
    лишив людині (unsure). Дії роблять те саме, що й POST /api/borsch-checks/{id}/decide/,
    плюс «Скасувати злиття» (core/borsch_merge.unmerge).
    """
    list_display = ['created_at', 'kind', 'status', 'place', 'subject_name', 'proposed_name', 'decided_by', 'reason']
    list_filter = ['status', 'kind', 'created_at']
    search_fields = ['subject_name', 'proposed_name', 'place__name', 'reason']
    readonly_fields = [
        'id', 'kind', 'status', 'borsch', 'subject_id', 'subject_name', 'place', 'proposed_name',
        'proposed_by', 'created_at', 'decided_at', 'decided_by', 'reason', 'verdict', 'merged_into_ref', 'undo',
    ]
    fields = readonly_fields
    ordering = ['-created_at']
    actions = ['merge_as_ai_suggested', 'mark_distinct', 'approve_name', 'reject_name', 'undo_merge']

    def has_add_permission(self, request):
        return False

    def _staff(self, request):
        return f'staff:{request.user.username}'

    def _close(self, check, final_status, request, reason):
        from django.utils import timezone
        check.status = final_status
        check.decided_at = timezone.now()
        check.decided_by = self._staff(request)
        check.reason = reason
        check.save(update_fields=['status', 'decided_at', 'decided_by', 'reason'])

    def _open(self, queryset, kind):
        return [c for c in queryset if c.kind == kind and c.status in (BorschCheck.STATUS_PENDING, BorschCheck.STATUS_UNSURE)]

    @admin.action(description='Злити з Борщем, який запропонував AI')
    def merge_as_ai_suggested(self, request, queryset):
        from .borsch_merge import MergeRefused, merge_borsch
        done, problems = 0, []
        for check in self._open(queryset, BorschCheck.KIND_NEW):
            into = (check.verdict or {}).get('same_as')
            if not into or check.borsch_id is None:
                problems.append(f'{check.subject_name}: AI не назвав Борщ для злиття')
                continue
            try:
                merge_borsch(
                    check.borsch_id, into, keep_name=(check.verdict or {}).get('keep_name', 'existing'),
                    decided_by=self._staff(request), reason='Злито в адмінці за пропозицією AI',
                    verdict=check.verdict, check=check,
                )
                done += 1
            except MergeRefused as refused:
                problems.append(f'{check.subject_name}: {refused}')
        self.message_user(request, f'Злито: {done}.' + (' Не вийшло: ' + '; '.join(problems) if problems else ''))

    @admin.action(description='Окремий Борщ (не двійник)')
    def mark_distinct(self, request, queryset):
        checks = self._open(queryset, BorschCheck.KIND_NEW)
        for check in checks:
            self._close(check, BorschCheck.STATUS_DISTINCT, request, 'Рішення в адмінці')
        self.message_user(request, f'Позначено окремими: {len(checks)}.')

    @admin.action(description='Застосувати нову назву')
    def approve_name(self, request, queryset):
        from .borsch_checks import rename_now
        done = 0
        for check in self._open(queryset, BorschCheck.KIND_RENAME):
            if check.borsch_id is None:
                continue
            rename_now(check.borsch, check.proposed_name)
            self._close(check, BorschCheck.STATUS_RENAMED, request, 'Рішення в адмінці')
            done += 1
        self.message_user(request, f'Назву змінено: {done}.')

    @admin.action(description='Відхилити нову назву')
    def reject_name(self, request, queryset):
        checks = self._open(queryset, BorschCheck.KIND_RENAME)
        for check in checks:
            self._close(check, BorschCheck.STATUS_REJECTED, request, 'Рішення в адмінці')
        self.message_user(request, f'Відхилено: {len(checks)}.')

    @admin.action(description='Скасувати злиття (повернути Борщ)')
    def undo_merge(self, request, queryset):
        from .borsch_merge import MergeRefused, unmerge
        done, problems = 0, []
        for check in queryset.filter(status=BorschCheck.STATUS_MERGED):
            try:
                unmerge(check.pk, decided_by=self._staff(request))
                done += 1
            except MergeRefused as refused:
                problems.append(f'{check.subject_name}: {refused}')
        self.message_user(request, f'Скасовано злиттів: {done}.' + (' Не вийшло: ' + '; '.join(problems) if problems else ''))
