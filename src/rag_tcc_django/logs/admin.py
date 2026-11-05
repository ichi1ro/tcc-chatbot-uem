from django.contrib import admin
from django.contrib.admin.models import LogEntry

from rag_tcc_django.logs.models import RuntimeLog


class ReadOnlyLogAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RuntimeLog)
class RuntimeLogAdmin(ReadOnlyLogAdmin):
    list_display = ("created_at", "level", "logger_name", "message", "correlation_id")
    list_filter = ("level", "area")
    search_fields = ("message", "logger_name", "correlation_id")
    readonly_fields = tuple(field.name for field in RuntimeLog._meta.fields)


@admin.register(LogEntry)
class AdminActionLogAdmin(ReadOnlyLogAdmin):
    list_display = ("action_time", "user", "content_type", "object_repr", "action_flag")
    list_filter = ("action_flag", "content_type")
    search_fields = ("object_repr", "user__username", "change_message")
    readonly_fields = tuple(field.name for field in LogEntry._meta.fields)
