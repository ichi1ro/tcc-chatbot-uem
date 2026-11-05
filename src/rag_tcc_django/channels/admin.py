"""Visões operacionais de leitura para conversas e tarefas persistentes."""

from __future__ import annotations

from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html

from rag_tcc_django.admin_layout import TechnicalDetailsMixin
from rag_tcc_django.admin_readonly import ReadOnlyChangeFormMixin
from rag_tcc_django.channels.client import ChatwootError
from rag_tcc_django.channels.models import (
    Conversation,
    ConversationStatus,
    DeliveryStatus,
    Message,
    OutboundDelivery,
    WebhookEvent,
    WebhookStatus,
)
from rag_tcc_django.channels.services import transition_conversation
from rag_tcc_django.channels.synchronization import (
    delete_conversations,
    enqueue_chatwoot_sync,
    find_orphan_conversations,
)
from rag_tcc_django.channels.tasks import process_chatwoot_event, send_chatwoot_delivery


class NoDeleteAdmin(ReadOnlyChangeFormMixin, admin.ModelAdmin):
    def has_add_permission(self, request):  # type: ignore[no-untyped-def]
        return False

    def has_delete_permission(self, request, obj=None):  # type: ignore[no-untyped-def]
        return False


@admin.register(Conversation)
class ConversationAdmin(TechnicalDetailsMixin, NoDeleteAdmin):
    change_list_template = "admin/rag_channels/conversation/change_list.html"
    overview_fields = (
        "external_id",
        "chatwoot_link",
        "status",
        "audience_type",
        "center",
        "program",
        "course",
        "entry_year",
        "triage_initial_question",
        "pending_question",
        "handoff_reason",
        "last_message_at",
    )

    list_display = (
        "external_id",
        "chatwoot_link",
        "status",
        "triage_complete",
        "audience_type",
        "center",
        "program",
        "course",
        "initial_question_pending",
        "clarification_pending",
        "entry_year",
        "chatwoot_status",
        "chatwoot_synced_at",
        "chatwoot_sync_attempts",
        "contact_id",
        "last_message_at",
    )
    list_filter = (
        "status",
        "audience_type",
        "center",
        "program",
        "course",
        "clarification_attempts",
        "triage_completed_at",
        "inbox_id",
        "chatwoot_status",
    )
    search_fields = (
        "external_id",
        "contact_id",
        "triage_initial_question",
        "handoff_reason",
    )
    readonly_fields = (
        "chatwoot_link",
        *(field.name for field in Conversation._meta.fields),
    )
    # Assumir, devolver ao bot e encerrar são feitos no próprio Chatwoot (etiqueta
    # human_handoff e Resolver); o painel só leva até a conversa.
    actions = ("restart_triage",)

    def get_urls(self):  # type: ignore[no-untyped-def]
        return [
            path(
                "sync-chatwoot/",
                self.admin_site.admin_view(self.sync_chatwoot_view),
                name="rag_channels_conversation_sync_chatwoot",
            ),
            *super().get_urls(),
        ]

    def sync_chatwoot_view(self, request: HttpRequest) -> HttpResponse:
        """Confere as conversas no Chatwoot e exclui, após confirmação, as que não existem mais."""
        self._require_handoff(request)
        changelist = reverse("admin:rag_channels_conversation_changelist")
        selected = None
        if request.method == "POST":
            # Confere de novo só as escolhidas: alguma pode ter mudado desde a primeira tela.
            selected = Conversation.objects.filter(pk__in=request.POST.getlist("conversation"))
        try:
            scan = find_orphan_conversations(selected)
        except ChatwootError:
            self.message_user(
                request,
                "Não foi possível consultar o Chatwoot. Verifique se ele está no ar e "
                "tente de novo.",
                messages.ERROR,
            )
            return redirect(changelist)
        if selected is None and scan.all_missing:
            self.message_user(
                request,
                "Nenhuma conversa foi encontrada no Chatwoot. Isso indica um problema de "
                "configuração (conta, caixa de entrada ou token do bot), e nada foi excluído.",
                messages.ERROR,
            )
            return redirect(changelist)
        if request.method == "POST":
            self.log_deletions(
                request,
                Conversation.objects.filter(pk__in=[item.pk for item in scan.orphans]),
            )
            deleted = delete_conversations(conversation.pk for conversation in scan.orphans)
            self.message_user(
                request,
                f"{deleted} conversa(s) excluída(s) do painel.",
                messages.SUCCESS,
            )
            return redirect(changelist)
        if not scan.orphans and not scan.unchecked:
            self.message_user(
                request,
                f"Painel sincronizado: as {scan.checked} conversa(s) existem no Chatwoot.",
                messages.SUCCESS,
            )
            return redirect(changelist)
        return TemplateResponse(
            request,
            "admin/rag_channels/conversation/sync_chatwoot.html",
            {
                **self.admin_site.each_context(request),
                "opts": self.model._meta,
                "title": "Sincronizar conversas com o Chatwoot",
                "scan": scan,
            },
        )

    @admin.display(description="Chatwoot")
    def chatwoot_link(self, obj: Conversation) -> str:
        base = settings.CHATWOOT_PUBLIC_URL.rstrip("/")
        if not base or not obj.external_id:
            return "—"
        url = f"{base}/app/accounts/{obj.account_id}/conversations/{obj.external_id}"
        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer">Abrir no Chatwoot</a>', url
        )

    @admin.display(boolean=True, description="Triagem concluída")
    def triage_complete(self, obj: Conversation) -> bool:
        return obj.triage_is_complete

    @admin.display(boolean=True, description="Aguardando esclarecimento")
    def clarification_pending(self, obj: Conversation) -> bool:
        return bool(obj.pending_question)

    @admin.display(boolean=True, description="Pergunta inicial aguardando")
    def initial_question_pending(self, obj: Conversation) -> bool:
        return bool(obj.triage_initial_question)

    def _require_handoff(self, request):  # type: ignore[no-untyped-def]
        if not request.user.has_perm("rag_channels.manage_handoff"):
            raise PermissionDenied

    @admin.action(description="Reiniciar triagem das conversas")
    def restart_triage(self, request, queryset):  # type: ignore[no-untyped-def]
        self._require_handoff(request)
        count = 0
        with transaction.atomic():
            for conversation in queryset.select_for_update():
                transition_conversation(conversation, ConversationStatus.BOT, reset_triage=True)
                enqueue_chatwoot_sync(conversation.pk)
                self.log_change(request, conversation, "Triagem reiniciada.")
                count += 1
        self.message_user(
            request,
            f"Triagem reiniciada em {count} conversa(s).",
            messages.SUCCESS,
        )


@admin.register(Message)
class MessageAdmin(NoDeleteAdmin):
    list_display = ("conversation", "direction", "external_id", "created_at")
    list_filter = ("direction",)
    search_fields = ("conversation__external_id", "content", "external_id")
    readonly_fields = tuple(field.name for field in Message._meta.fields)


@admin.register(WebhookEvent)
class WebhookEventAdmin(NoDeleteAdmin):
    list_display = ("event_type", "status", "attempt_count", "error_code", "created_at")
    list_filter = ("status", "event_type")
    search_fields = ("id", "idempotency_key", "delivery_id", "external_event_id")
    readonly_fields = tuple(field.name for field in WebhookEvent._meta.fields)
    actions = ("retry_failed",)

    @admin.action(description="Tentar novamente webhooks com falha")
    def retry_failed(self, request, queryset):  # type: ignore[no-untyped-def]
        ids = list(queryset.filter(status=WebhookStatus.FAILED).values_list("pk", flat=True))
        with transaction.atomic():
            queryset.filter(pk__in=ids).update(status=WebhookStatus.PENDING)
            for event in queryset.filter(pk__in=ids):
                self.log_change(request, event, "Webhook recolocado na fila.")
            transaction.on_commit(
                lambda: [process_chatwoot_event.delay(str(event_id)) for event_id in ids]
            )
        self.message_user(
            request,
            f"{len(ids)} webhook(s) recolocado(s) na fila.",
            messages.SUCCESS,
        )


@admin.register(OutboundDelivery)
class OutboundDeliveryAdmin(NoDeleteAdmin):
    list_display = ("idempotency_key", "status", "attempt_count", "created_at", "sent_at")
    list_filter = ("status", "private")
    search_fields = ("id", "idempotency_key", "external_message_id", "last_error_code")
    readonly_fields = tuple(field.name for field in OutboundDelivery._meta.fields)
    actions = ("retry_failed",)

    @admin.action(description="Tentar novamente entregas com falha")
    def retry_failed(self, request, queryset):  # type: ignore[no-untyped-def]
        ids = list(queryset.filter(status=DeliveryStatus.FAILED).values_list("pk", flat=True))
        with transaction.atomic():
            queryset.filter(pk__in=ids).update(status=DeliveryStatus.RETRY)
            for delivery in queryset.filter(pk__in=ids):
                self.log_change(request, delivery, "Entrega recolocada na fila.")
            transaction.on_commit(
                lambda: [send_chatwoot_delivery.delay(str(delivery_id)) for delivery_id in ids]
            )
        self.message_user(
            request,
            f"{len(ids)} entrega(s) recolocada(s) na fila.",
            messages.SUCCESS,
        )
