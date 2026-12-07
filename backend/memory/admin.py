from django.contrib import admin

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
    readonly_fields = ['ip_hash', 'device_hash', 'report_count', 'created_at', 'updated_at']
    actions = ['show_on_map', 'hide_from_map']
    inlines = [MemoryReportInline]
    list_per_page = 50

    @admin.display(description='Звідки → куди')
    def route(self, obj):
        return f'{obj.from_name} → {obj.to_name}' if obj.to_name else obj.from_name

    @admin.display(description='Текст')
    def short_text(self, obj):
        return obj.text[:80]

    @admin.action(description='Показати на мапі')
    def show_on_map(self, request, queryset):
        n = queryset.update(status=MemoryPin.VISIBLE, moderation_reason='')
        self.message_user(request, f'Показано: {n}')

    @admin.action(description='Сховати з мапи')
    def hide_from_map(self, request, queryset):
        n = queryset.update(status=MemoryPin.HIDDEN, moderation_reason='модератор')
        self.message_user(request, f'Сховано: {n}')


@admin.register(MemoryReport)
class MemoryReportAdmin(admin.ModelAdmin):
    list_display = ['pin', 'reason', 'created_at']
    list_filter = ['reason']
    readonly_fields = ['pin', 'reason', 'ip_hash', 'device_hash', 'created_at']
