from django.contrib import admin
from django.utils import timezone

from .models import MemoryPin, MemoryReport


class MemoryReportInline(admin.TabularInline):
    model = MemoryReport
    extra = 0
    fields = ['reason', 'created_at']
    readonly_fields = ['reason', 'created_at']
    can_delete = False


@admin.register(MemoryPin)
class MemoryPinAdmin(admin.ModelAdmin):
    list_display = ['route', 'short_text', 'status', 'moderation_reason', 'report_count', 'created_at']
    list_filter = ['status', 'who', 'lang', 'created_at']
    search_fields = ['text', 'from_name', 'to_name', 'signature']
    readonly_fields = ['ip_hash', 'device_hash', 'report_count', 'reviewed_at', 'created_at', 'updated_at']
    actions = ['show_on_map', 'hide_from_map']
    inlines = [MemoryReportInline]
    list_per_page = 50

    @admin.display(description='Звідки → куди')
    def route(self, obj):
        return f'{obj.from_name} → {obj.to_name}' if obj.to_name else obj.from_name

    @admin.display(description='Текст')
    def short_text(self, obj):
        return obj.text[:80]

    # Рішення модератора тримається: скарги, які він уже бачив, пін знову не
    # ховають (views.MemoryPinReportView рахує лише скарги після reviewed_at).

    @admin.action(description='Показати на мапі')
    def show_on_map(self, request, queryset):
        n = queryset.update(status=MemoryPin.VISIBLE, moderation_reason='', reviewed_at=timezone.now())
        self.message_user(request, f'Показано: {n}')

    @admin.action(description='Сховати з мапи')
    def hide_from_map(self, request, queryset):
        n = queryset.update(status=MemoryPin.HIDDEN, moderation_reason='модератор', reviewed_at=timezone.now())
        self.message_user(request, f'Сховано: {n}')

    def save_model(self, request, obj, form, change):
        # статус, змінений у формі піна, теж рішення модератора
        if change and 'status' in form.changed_data:
            obj.reviewed_at = timezone.now()
        super().save_model(request, obj, form, change)


@admin.register(MemoryReport)
class MemoryReportAdmin(admin.ModelAdmin):
    list_display = ['pin', 'reason', 'created_at']
    list_filter = ['reason']
    readonly_fields = ['pin', 'reason', 'ip_hash', 'device_hash', 'created_at']
