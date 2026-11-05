from __future__ import annotations

import logging
from datetime import timedelta

import pytest
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.db import OperationalError
from django.urls import reverse
from django.utils import timezone

from rag_tcc_django.admin_site import ADMIN_MODE_SESSION_KEY
from rag_tcc_django.channels.models import Conversation, Message, OutboundDelivery, WebhookEvent
from rag_tcc_django.documents.models import Document, DocumentStatusEvent, DocumentVersion
from rag_tcc_django.evaluation.models import (
    EvaluationResult,
    EvaluationRun,
    GoldQuestion,
    HumanEvaluation,
)
from rag_tcc_django.logs.handlers import DatabaseLogHandler
from rag_tcc_django.logs.models import RuntimeLog
from rag_tcc_django.rag.models import EmbeddingIndex, QueryRun

pytestmark = pytest.mark.django_db


@pytest.fixture
def log_admin(client):
    user = get_user_model().objects.create_superuser("log-admin", password="secret")
    client.force_login(user)
    session = client.session
    session[ADMIN_MODE_SESSION_KEY] = "advanced"
    session.save()
    return user


def _action(user, obj, detail="Registro alterado."):
    return LogEntry.objects.create(
        user=user,
        content_type=ContentType.objects.get_for_model(obj),
        object_id=str(obj.pk),
        object_repr=str(obj),
        action_flag=CHANGE,
        change_message=detail,
    )


def test_unified_feed_contains_every_source_and_keeps_original_links(client, log_admin):
    document = Document.objects.create(title="Regulamento", slug="log-regulamento")
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        original_file="test.txt",
        original_filename="test.txt",
        file_size=1,
        checksum_sha256="a" * 64,
    )
    DocumentStatusEvent.objects.create(
        version=version,
        from_status="",
        to_status="received",
        actor_label="Curador",
    )
    EmbeddingIndex.objects.create(
        version="log-index", provider="fake", model="fake", config_fingerprint="f" * 64
    )
    query = QueryRun.objects.create(question="Como solicitar defesa?", status="answered")
    conversation = Conversation.objects.create(account_id="1", inbox_id="1", external_id="9")
    Message.objects.create(conversation=conversation, direction="inbound", content="Olá")
    WebhookEvent.objects.create(event_type="message_created", idempotency_key="log-event")
    OutboundDelivery.objects.create(
        conversation=conversation, content="Resposta", idempotency_key="log-delivery"
    )
    run = EvaluationRun.objects.create(triggered_by=log_admin)
    question = GoldQuestion.objects.create(code="log-question", question="Como funciona?")
    result = EvaluationResult.objects.create(run=run, question=question)
    HumanEvaluation.objects.create(
        result=result,
        evaluator=log_admin,
        faithfulness=5,
        relevance=5,
        clarity=5,
        completeness=5,
        utility=5,
        trust=5,
    )
    RuntimeLog.objects.create(message="provider_retry", level="WARNING", logger_name="rag")
    _action(log_admin, query, "Teste administrativo.")

    response = client.get(reverse("admin:logs_feed"))
    assert response.status_code == 200
    rows = list(response.context["page_obj"])
    assert {row["log_source"] for row in rows} == {
        "documents",
        "indexing",
        "rag",
        "conversations",
        "messages",
        "webhooks",
        "deliveries",
        "evaluations",
        "results",
        "technical",
        "actions",
    }
    assert [row["log_time"] for row in rows] == sorted(
        (row["log_time"] for row in rows),
        reverse=True,
    )
    rag_row = next(row for row in rows if row["log_source"] == "rag")
    assert rag_row["url"] == reverse("admin:rag_queryrun_change", args=[query.pk])
    assert "Teste administrativo." in response.content.decode()
    assert [
        area["app_label"] for area in response.context["advanced_areas"] if area["current"]
    ] == [
        "logs",
    ]


def test_filters_latest_status_dates_and_escaping(client, log_admin):
    run = QueryRun.objects.create(question="<script>alert(1)</script>")
    now = timezone.now()
    # O processamento atualiza estados com QuerySet.update, sem sinais de save.
    QueryRun.objects.filter(pk=run.pk).update(
        status="failed",
        error_detail="Erro controlado",
        finished_at=now,
    )
    QueryRun.objects.create(question="Resposta normal", status="answered")
    yesterday = timezone.localdate() - timedelta(days=1)
    response = client.get(
        reverse("admin:logs_feed"),
        {
            "area": "rag",
            "level": "error",
            "q": "controlado",
            "source": "rag",
            "start": yesterday.isoformat(),
            "end": timezone.localdate().isoformat(),
        },
    )
    assert response.status_code == 200
    rows = response.context["page_obj"]
    assert rows.paginator.count == 1
    assert rows[0]["log_pk"] == str(run.pk)
    assert rows[0]["log_time"] == now
    assert "&lt;script&gt;" in response.content.decode()
    assert "<script>alert(1)</script>" not in response.content.decode()
    response = client.get(reverse("admin:logs_feed"), {"end": yesterday.isoformat()})
    assert response.context["page_obj"].paginator.count == 0
    response = client.get(reverse("admin:logs_feed"), {"q": str(run.pk)})
    assert response.context["page_obj"].paginator.count == 1


def test_permissions_filter_records_and_administrative_history(client):
    user = get_user_model().objects.create_user("limited-logs", is_staff=True)
    user.user_permissions.add(Permission.objects.get(codename="view_queryrun"))
    run = QueryRun.objects.create(question="Permitida", status="answered")
    document = Document.objects.create(title="Documento restrito", slug="restricted")
    _action(user, run, "Ação permitida")
    _action(user, document, "Ação restrita")
    RuntimeLog.objects.create(message="Diagnóstico restrito", level="ERROR")
    client.force_login(user)
    response = client.get(reverse("admin:logs_feed"))
    assert response.status_code == 200
    content = response.content.decode()
    assert "Permitida" in content and "Ação permitida" in content
    assert "Documento restrito" not in content and "Ação restrita" not in content
    assert "Diagnóstico restrito" not in content
    assert {row["log_source"] for row in response.context["page_obj"]} == {"rag", "actions"}
    assert client.get(reverse("admin:logs_feed"), {"source": "technical"}).context["form"].errors
    assert client.get(reverse("admin:logs_runtimelog_changelist")).status_code == 403
    assert client.get(reverse("admin:admin_logentry_changelist")).status_code == 403
    response = client.get(reverse("admin:logs_feed"), {"q": "Ação permitida"})
    assert response.context["page_obj"].paginator.count == 1
    assert response.context["page_obj"][0]["log_source"] == "actions"


def test_empty_permissions_and_anonymous_cannot_read_logs(client):
    assert client.get(reverse("admin:logs_feed")).status_code == 302
    user = get_user_model().objects.create_user("no-logs", is_staff=True)
    client.force_login(user)
    assert client.get(reverse("admin:logs_feed")).status_code == 403


def test_pagination_and_invalid_filters(client, log_admin):
    QueryRun.objects.bulk_create([QueryRun(question=f"Pergunta {i}") for i in range(45)])
    first = client.get(reverse("admin:logs_feed"), {"source": "rag", "q": "Pergunta"})
    second = client.get(
        reverse("admin:logs_feed"),
        {
            "source": "rag",
            "q": "Pergunta",
            "page": 2,
        },
    )
    assert len(first.context["page_obj"]) == 40
    assert len(second.context["page_obj"]) == 5
    assert {row["log_pk"] for row in first.context["page_obj"]}.isdisjoint(
        {row["log_pk"] for row in second.context["page_obj"]},
    )
    assert "source=rag" in second.context["filter_query"]
    for filters in (
        {"start": "invalid"},
        {"start": "2026-02-02", "end": "2026-01-01"},
        {"source": "unknown"},
        {"end": "9999-12-31"},
    ):
        response = client.get(reverse("admin:logs_feed"), filters)
        assert response.status_code == 200
    assert client.post(reverse("admin:logs_feed"), {}).status_code == 405


def test_log_models_are_in_logs_area_and_read_only(client, log_admin):
    response = client.get(reverse("admin:index"))
    areas = response.context["advanced_areas"]
    log_models = next(area for area in areas if area["app_label"] == "logs")["models"]
    assert {model["object_name"] for model in log_models} >= {
        "LogFeed",
        "RuntimeLog",
        "LogEntry",
        "DocumentStatusEvent",
        "WebhookEvent",
        "OutboundDelivery",
    }
    assert not any(
        model["object_name"] == "DocumentStatusEvent"
        for area in areas
        if area["app_label"] == "documents"
        for model in area["models"]
    )
    log = RuntimeLog.objects.create(level="ERROR", message="Falha controlada")
    assert client.get(reverse("admin:logs_runtimelog_change", args=[log.pk])).status_code == 200
    assert (
        client.post(reverse("admin:logs_runtimelog_change", args=[log.pk]), {}).status_code == 403
    )
    assert (
        client.post(reverse("admin:logs_runtimelog_delete", args=[log.pk]), {}).status_code == 403
    )
    assert (
        Group.objects.get(name="Operadores")
        .permissions.filter(
            content_type__app_label="logs",
            codename="view_runtimelog",
        )
        .exists()
    )


def test_moved_log_navigation_links_stay_accessible(client, log_admin):
    assert client.get(reverse("admin:app_list", kwargs={"app_label": "admin"})).status_code == 200
    response = client.get(reverse("admin:documents_documentstatusevent_changelist"))
    assert [
        area["app_label"] for area in response.context["advanced_areas"] if area["current"]
    ] == [
        "logs",
    ]


def test_sanitized_runtime_diagnostics_persist_without_raw_exception(monkeypatch):
    handler = DatabaseLogHandler()
    record = logging.LogRecord(
        "rag_tcc_django.rag",
        logging.ERROR,
        "",
        0,
        "Falha controlada %s",
        ("test",),
        (ValueError, ValueError("secret"), None),
    )
    handler.emit(record)
    assert not RuntimeLog.objects.exists()
    record.persist = True
    record.correlation_id = "run-id"
    handler.emit(record)
    saved = RuntimeLog.objects.get()
    assert saved.message == "Falha controlada test"
    assert saved.correlation_id == "run-id"
    assert "secret" not in saved.message

    def unavailable(**kwargs):
        raise OperationalError("Banco indisponível")

    monkeypatch.setattr(RuntimeLog.objects, "create", unavailable)
    handler.emit(record)
    assert QueryRun.objects.count() == 0  # A transação externa continua utilizável.


def test_manual_conversation_actions_leave_actor_history(client, log_admin, monkeypatch):
    monkeypatch.setattr("rag_tcc_django.channels.admin.enqueue_chatwoot_sync", lambda pk: False)
    conversation = Conversation.objects.create(account_id="1", inbox_id="1", external_id="audit")
    response = client.post(
        reverse("admin:rag_channels_conversation_changelist"),
        {
            "action": "restart_triage",
            "_selected_action": str(conversation.pk),
        },
    )
    assert response.status_code == 302
    action = LogEntry.objects.get(object_id=str(conversation.pk))
    assert action.user == log_admin
    assert "Triagem reiniciada" in action.get_change_message()
