"""Conversas, eventos, mensagens e intenções de entrega persistentes do Chatwoot."""

from __future__ import annotations

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from rag_tcc_django.documents.models import UUIDTimestampModel
from rag_tcc_django.taxonomy import (
    CENTER_CHOICES,
    center_for_program,
    normalize_center,
    normalize_program,
    programs_for_center,
)


class ConversationStatus(models.TextChoices):
    BOT = "bot", "Bot"
    INVESTIGATING = "investigating", "Investigando"
    HANDOFF = "handoff", "Aguardando humano"
    HUMAN = "human", "Atendimento humano"
    SNOOZED = "snoozed", "Aguardando retorno"
    CLOSED = "closed", "Encerrado"


class ChatwootConversationStatus(models.TextChoices):
    OPEN = "open", "Aberta"
    PENDING = "pending", "Pendente"
    SNOOZED = "snoozed", "Suspensa"
    RESOLVED = "resolved", "Resolvida"


class CourseLevel(models.TextChoices):
    MASTERS = "masters", "Mestrado"
    DOCTORATE = "doctorate", "Doutorado"


class AudienceType(models.TextChoices):
    CURRENT_STUDENT = "current_student", "Aluno atual"
    FORMER_STUDENT = "former_student", "Ex-aluno"
    PROSPECTIVE_STUDENT = "prospective", "Interessado em ingressar"
    EXTERNAL = "external", "Público externo"


class Conversation(UUIDTimestampModel):
    provider = models.CharField("provedor", max_length=30, default="chatwoot")
    account_id = models.CharField("identificador da conta", max_length=80)
    inbox_id = models.CharField("identificador da caixa de entrada", max_length=80)
    external_id = models.CharField("identificador externo da conversa", max_length=120)
    contact_id = models.CharField("identificador do contato", max_length=120, blank=True)
    status = models.CharField(
        "situação",
        max_length=20,
        choices=ConversationStatus.choices,
        default=ConversationStatus.BOT,
    )
    audience_type = models.CharField(
        "público",
        max_length=20,
        choices=AudienceType.choices,
        blank=True,
    )
    is_uem_student = models.BooleanField(
        "estudante atual da UEM",
        blank=True,
        null=True,
    )
    center = models.CharField(
        "centro de ensino",
        max_length=20,
        choices=CENTER_CHOICES,
        blank=True,
    )
    program = models.CharField("programa", max_length=100, blank=True)
    course = models.CharField(
        "curso",
        max_length=20,
        choices=CourseLevel.choices,
        blank=True,
    )
    entry_year = models.PositiveSmallIntegerField(
        "ano de ingresso",
        blank=True,
        null=True,
        validators=(MinValueValidator(1950), MaxValueValidator(2200)),
    )
    triage_completed_at = models.DateTimeField("triagem concluída em", blank=True, null=True)
    triage_initial_question = models.TextField(
        "pergunta inicial preservada",
        blank=True,
    )
    context = models.JSONField("contexto", default=dict, blank=True)
    handoff_reason = models.CharField("motivo do encaminhamento", max_length=200, blank=True)
    pending_question = models.TextField("pergunta pendente", blank=True)
    clarification_attempts = models.PositiveSmallIntegerField(
        "tentativas de esclarecimento",
        default=0,
    )
    last_message_at = models.DateTimeField("última mensagem em", blank=True, null=True)
    chatwoot_status = models.CharField(
        "último estado no Chatwoot",
        max_length=20,
        choices=ChatwootConversationStatus.choices,
        blank=True,
    )
    chatwoot_synced_at = models.DateTimeField(
        "sincronizado com o Chatwoot em",
        blank=True,
        null=True,
    )
    chatwoot_sync_attempts = models.PositiveIntegerField(
        "tentativas de sincronização com o Chatwoot",
        default=0,
    )
    chatwoot_sync_error = models.CharField(
        "erro da sincronização com o Chatwoot",
        max_length=300,
        blank=True,
    )

    class Meta:
        ordering = ("-updated_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("provider", "account_id", "external_id"),
                name="channels_unique_external_conversation",
            ),
            models.CheckConstraint(
                condition=(
                    Q(entry_year__isnull=True) | Q(entry_year__gte=1950, entry_year__lte=2200)
                ),
                name="channels_valid_entry_year",
            ),
            models.CheckConstraint(
                condition=Q(audience_type="") | Q(audience_type__in=AudienceType.values),
                name="channels_valid_audience_type",
            ),
            models.CheckConstraint(
                condition=(
                    Q(pending_question="", clarification_attempts=0)
                    | (
                        ~Q(pending_question="")
                        & Q(clarification_attempts__gte=1)
                        & Q(clarification_attempts__lte=2)
                    )
                ),
                name="channels_bounded_pending_clarification",
            ),
        ]
        permissions = (("manage_handoff", "Pode gerenciar encaminhamentos humanos"),)
        verbose_name = "conversa"
        verbose_name_plural = "conversas"

    def __str__(self) -> str:
        return f"{self.provider}:{self.external_id}"

    @property
    def triage_is_complete(self) -> bool:
        audience_type = self.audience_type
        if not audience_type and self.is_uem_student is not None:
            audience_type = (
                AudienceType.CURRENT_STUDENT if self.is_uem_student else AudienceType.EXTERNAL
            )
        program = normalize_program(self.program)
        center = normalize_center(self.center) or center_for_program(program)
        program_complete = bool(
            program and center_for_program(program) == center
        ) or not programs_for_center(center)
        if audience_type == AudienceType.EXTERNAL:
            return bool(center)
        if audience_type == AudienceType.PROSPECTIVE_STUDENT:
            return bool(center and program_complete and self.course)
        if audience_type in {
            AudienceType.CURRENT_STUDENT,
            AudienceType.FORMER_STUDENT,
        }:
            return bool(center and program_complete and self.course and self.entry_year is not None)
        return False


class MessageDirection(models.TextChoices):
    INBOUND = "inbound", "Entrada"
    OUTBOUND = "outbound", "Saída"
    SYSTEM = "system", "Sistema"


class Message(UUIDTimestampModel):
    conversation = models.ForeignKey(
        Conversation,
        verbose_name="conversa",
        on_delete=models.PROTECT,
        related_name="messages",
    )
    direction = models.CharField("direção", max_length=20, choices=MessageDirection.choices)
    external_id = models.CharField("identificador externo", max_length=160, blank=True)
    content = models.TextField("conteúdo")
    content_checksum = models.CharField("hash do conteúdo", max_length=64)
    metadata = models.JSONField("metadados", default=dict, blank=True)

    class Meta:
        ordering = ("created_at",)
        verbose_name = "mensagem"
        verbose_name_plural = "mensagens"
        constraints = [
            models.UniqueConstraint(
                fields=("conversation", "external_id"),
                condition=~Q(external_id=""),
                name="channels_unique_external_message",
            )
        ]

    def __str__(self) -> str:
        return f"{self.conversation} — {self.get_direction_display()}"


class WebhookStatus(models.TextChoices):
    PENDING = "pending", "Pendente"
    PROCESSING = "processing", "Processando"
    COMPLETED = "completed", "Concluído"
    IGNORED = "ignored", "Ignorado"
    FAILED = "failed", "Falhou"


class WebhookEvent(UUIDTimestampModel):
    idempotency_key = models.CharField("chave de idempotência", max_length=256, unique=True)
    delivery_id = models.CharField("identificador da entrega", max_length=256, blank=True)
    raw_checksum = models.CharField("hash do conteúdo bruto", max_length=64)
    event_type = models.CharField("tipo de evento", max_length=80)
    external_event_id = models.CharField(
        "identificador externo do evento",
        max_length=160,
        blank=True,
    )
    status = models.CharField(
        "situação",
        max_length=20,
        choices=WebhookStatus.choices,
        default=WebhookStatus.PENDING,
    )
    payload = models.JSONField("dados recebidos", default=dict)
    attempt_count = models.PositiveIntegerField("quantidade de tentativas", default=0)
    error_code = models.CharField("código do erro", max_length=80, blank=True)
    error_detail = models.CharField("detalhe do erro", max_length=300, blank=True)
    processed_at = models.DateTimeField("processado em", blank=True, null=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "evento de webhook"
        verbose_name_plural = "eventos de webhook"

    def __str__(self) -> str:
        return f"{self.event_type} — {self.idempotency_key}"


class DeliveryStatus(models.TextChoices):
    PENDING = "pending", "Pendente"
    SENDING = "sending", "Enviando"
    RETRY = "retry", "Nova tentativa"
    SENT = "sent", "Enviado"
    FAILED = "failed", "Falhou"


class OutboundDelivery(UUIDTimestampModel):
    conversation = models.ForeignKey(
        Conversation,
        verbose_name="conversa",
        on_delete=models.PROTECT,
        related_name="deliveries",
    )
    message = models.OneToOneField(
        Message,
        verbose_name="mensagem",
        blank=True,
        null=True,
        on_delete=models.PROTECT,
        related_name="delivery",
    )
    idempotency_key = models.CharField("chave de idempotência", max_length=256, unique=True)
    content = models.TextField("conteúdo")
    private = models.BooleanField("mensagem privada", default=False)
    status = models.CharField(
        "situação",
        max_length=20,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.PENDING,
    )
    attempt_count = models.PositiveIntegerField("quantidade de tentativas", default=0)
    external_message_id = models.CharField(
        "identificador externo da mensagem",
        max_length=160,
        blank=True,
    )
    last_error_code = models.CharField("último código de erro", max_length=80, blank=True)
    last_error_detail = models.CharField(
        "detalhe do último erro",
        max_length=300,
        blank=True,
    )
    sent_at = models.DateTimeField("enviado em", blank=True, null=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = "entrega ao Chatwoot"
        verbose_name_plural = "entregas ao Chatwoot"

    def __str__(self) -> str:
        return f"{self.idempotency_key} — {self.get_status_display()}"
