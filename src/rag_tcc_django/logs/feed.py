"""Consulta unificada e paginada dos registros, preservando suas permissões."""

from dataclasses import dataclass
from datetime import datetime, time

from django import forms
from django.contrib.admin.models import LogEntry
from django.contrib.contenttypes.models import ContentType
from django.db.models import Case, CharField, F, Model, Q, TextField, Value, When
from django.db.models.functions import Cast, Coalesce, Greatest
from django.urls import reverse
from django.utils import timezone

from rag_tcc_django.channels.models import Conversation, Message, OutboundDelivery, WebhookEvent
from rag_tcc_django.documents.models import DocumentStatusEvent
from rag_tcc_django.evaluation.models import EvaluationResult, EvaluationRun
from rag_tcc_django.logs.models import RuntimeLog
from rag_tcc_django.rag.models import EmbeddingIndex, QueryRun

AREAS = {
    "documents": "Documentos",
    "rag": "RAG",
    "rag_channels": "Atendimento",
    "evaluation": "Avaliação",
    "auth": "Autenticação e Autorização",
    "admin": "Administração",
}
LEVELS = {"info": "Informação", "warning": "Atenção", "error": "Erro"}


@dataclass(frozen=True)
class LogSource:
    key: str
    label: str
    model: type[Model]
    area: str
    summary: str
    status: str = "status"
    actor: str = ""
    detail: str = ""
    dates: tuple[str, ...] = ("updated_at", "created_at")

    @property
    def permission(self):
        opts = self.model._meta
        return f"{opts.app_label}.view_{opts.model_name}"


SOURCES = (
    LogSource(
        "documents",
        "Eventos documentais",
        DocumentStatusEvent,
        "documents",
        "version__document__title",
        "to_status",
        "actor_label",
        dates=("created_at",),
    ),
    LogSource(
        "indexing",
        "Indexação",
        EmbeddingIndex,
        "rag",
        "version",
        actor="requested_by_label",
        detail="error_detail",
        dates=("finished_at", "updated_at", "created_at"),
    ),
    LogSource(
        "rag",
        "Execuções RAG",
        QueryRun,
        "rag",
        "question",
        detail="error_detail",
        dates=("finished_at", "updated_at", "created_at"),
    ),
    LogSource(
        "conversations",
        "Conversas",
        Conversation,
        "rag_channels",
        "external_id",
        detail="chatwoot_sync_error",
    ),
    LogSource("messages", "Mensagens", Message, "rag_channels", "content", "direction"),
    LogSource(
        "webhooks",
        "Eventos de webhook",
        WebhookEvent,
        "rag_channels",
        "event_type",
        detail="error_detail",
        dates=("processed_at", "updated_at", "created_at"),
    ),
    LogSource(
        "deliveries",
        "Entregas de saída",
        OutboundDelivery,
        "rag_channels",
        "content",
        detail="last_error_detail",
        dates=("sent_at", "updated_at", "created_at"),
    ),
    LogSource(
        "evaluations",
        "Execuções de avaliação",
        EvaluationRun,
        "evaluation",
        "id",
        actor="triggered_by__username",
        detail="error_detail",
        dates=("finished_at", "updated_at", "created_at"),
    ),
    LogSource(
        "results",
        "Resultados de avaliação",
        EvaluationResult,
        "evaluation",
        "question__question",
        detail="error_detail",
        dates=("finished_at", "updated_at", "created_at"),
    ),
    LogSource(
        "technical", "Logs técnicos", RuntimeLog, "rag", "message", "level", dates=("created_at",)
    ),
    LogSource(
        "actions",
        "Ações administrativas",
        LogEntry,
        "admin",
        "object_repr",
        "action_flag",
        "user__username",
        dates=("action_time",),
    ),
)


def visible_content_types(user):
    if user.has_perm("admin.view_logentry"):
        return ContentType.objects.all()
    # O histórico de uma área não permite descobrir registros de outra área.
    allowed = Q(pk__in=[])
    for permission in user.get_all_permissions():
        app, codename = permission.split(".", 1)
        if codename.startswith(("view_", "change_")):
            allowed |= Q(app_label=app, model=codename.split("_", 1)[1])
    return ContentType.objects.filter(allowed)


def available_sources(user):
    sources = [
        source for source in SOURCES if source.key != "actions" and user.has_perm(source.permission)
    ]
    if (
        sources
        or user.has_perm("admin.view_logentry")
        or any(
            permission.split(".", 1)[1].startswith(("view_", "change_"))
            for permission in user.get_all_permissions()
        )
    ):
        sources.append(SOURCES[-1])
    return sources


class LogFilterForm(forms.Form):
    q = forms.CharField(
        label="Buscar",
        required=False,
        max_length=200,
        widget=forms.TextInput(attrs={"placeholder": "Mensagem, erro ou ID"}),
    )
    area = forms.ChoiceField(label="Área", required=False)
    source = forms.ChoiceField(label="Tipo de registro", required=False)
    level = forms.ChoiceField(
        label="Nível", required=False, choices=[("", "Todos os níveis"), *LEVELS.items()]
    )
    start = forms.DateField(
        label="De",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    end = forms.DateField(
        label="Até",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )

    def __init__(self, *args, sources, **kwargs):
        super().__init__(*args, **kwargs)
        # As ações administrativas podem pertencer a qualquer área autorizada.
        self.fields["area"].choices = [("", "Todas as áreas"), *AREAS.items()]
        self.fields["source"].choices = [
            ("", "Todos os tipos"),
            *((source.key, source.label) for source in sources),
        ]

    def clean(self):
        data = super().clean()
        if data.get("start") and data.get("end") and data["start"] > data["end"]:
            raise forms.ValidationError("A data inicial deve ser anterior à data final.")
        return data


def source_queryset(source, user):
    queryset = source.model.objects.order_by()
    if source.key == "actions":
        queryset = queryset.filter(content_type__in=visible_content_types(user))
    timestamp = F(source.dates[0]) if len(source.dates) == 1 else Greatest(*source.dates)
    status = Cast(F(source.status), TextField()) if source.status else Value("recorded")
    detail = (
        Coalesce(Cast(source.detail, TextField()), Value(""), output_field=TextField())
        if source.detail
        else Value("")
    )
    area = Value(source.area)
    if source.key == "actions":
        area = Coalesce("content_type__app_label", Value("admin"))
    elif source.key == "technical":
        area = F("area")
    queryset = queryset.annotate(
        log_pk=Cast("pk", TextField()),
        log_time=timestamp,
        log_area=area,
        log_source=Value(source.key),
        log_status=status,
        log_summary=Coalesce(
            Cast(source.summary, TextField()), Value(""), output_field=TextField()
        ),
        log_detail=detail,
        log_actor=(
            Coalesce(Cast(source.actor, TextField()), Value("Sistema"), output_field=TextField())
            if source.actor
            else Value("Sistema")
        ),
    ).annotate(
        log_level=Case(
            When(
                Q(log_status__in=("failed", "ERROR", "CRITICAL")) | ~Q(log_detail=""),
                then=Value("error"),
            ),
            When(
                log_status__in=("handoff", "clarification", "retry", "WARNING"),
                then=Value("warning"),
            ),
            default=Value("info"),
            output_field=CharField(),
        ),
    )
    return queryset


def log_feed(user, sources, filters):
    queries = []
    for source in sources:
        if filters.get("source") and filters["source"] != source.key:
            continue
        queryset = source_queryset(source, user)
        for key in ("area", "level"):
            if filters.get(key):
                queryset = queryset.filter(**{f"log_{key}": filters[key]})
        if filters.get("q"):
            query = filters["q"]
            search = (
                Q(log_summary__icontains=query)
                | Q(log_detail__icontains=query)
                | Q(log_pk__icontains=query)
                | Q(log_actor__icontains=query)
            )
            if source.key == "actions":
                search |= Q(change_message__icontains=query) | Q(object_id__icontains=query)
            elif source.key == "technical":
                search |= Q(correlation_id__icontains=query) | Q(logger_name__icontains=query)
            queryset = queryset.filter(search)
        if filters.get("start"):
            start = timezone.make_aware(datetime.combine(filters["start"], time.min))
            queryset = queryset.filter(log_time__gte=start)
        if filters.get("end"):
            end = timezone.make_aware(datetime.combine(filters["end"], time.max))
            queryset = queryset.filter(log_time__lte=end)
        queries.append(
            queryset.values(
                "log_pk",
                "log_time",
                "log_area",
                "log_source",
                "log_status",
                "log_level",
                "log_summary",
                "log_detail",
                "log_actor",
            )
        )
    if not queries:
        return []
    return queries[0].union(*queries[1:], all=True).order_by("-log_time", "log_source", "-log_pk")


def present_rows(rows, sources, user, admin_name):
    by_key = {source.key: source for source in sources}
    action_ids = [row["log_pk"] for row in rows if row["log_source"] == "actions"]
    action_details = {
        str(entry.pk): entry.get_change_message()
        for entry in LogEntry.objects.filter(pk__in=action_ids)
    }
    for row in rows:
        source = by_key[row["log_source"]]
        row["area_label"] = AREAS.get(row["log_area"], "Administração")
        row["source_label"] = source.label
        row["level_label"] = LEVELS[row["log_level"]]
        choices = (
            dict(source.model._meta.get_field(source.status).flatchoices or [])
            if source.status
            else {}
        )
        choices = {str(key): value for key, value in choices.items()}
        row["status_label"] = choices.get(row["log_status"], row["log_status"])
        if source.key == "technical":
            row["status_label"] = row["level_label"]
        elif source.key == "actions":
            row["log_detail"] = action_details.get(row["log_pk"], "")
        opts = source.model._meta
        row["url"] = (
            reverse(f"{admin_name}:{opts.app_label}_{opts.model_name}_change", args=[row["log_pk"]])
            if user.has_perm(source.permission)
            else ""
        )
    return rows
