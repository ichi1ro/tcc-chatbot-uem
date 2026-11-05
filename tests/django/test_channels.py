from __future__ import annotations

import hashlib
import hmac
import importlib
import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from django.apps import apps as django_apps
from django.urls import reverse
from django.utils import timezone

from rag_tcc_django.channels.client import ChatwootClient
from rag_tcc_django.channels.models import (
    AudienceType,
    Conversation,
    ConversationStatus,
    CourseLevel,
    DeliveryStatus,
    Message,
    MessageDirection,
    OutboundDelivery,
    WebhookEvent,
    WebhookStatus,
)
from rag_tcc_django.channels.services import (
    deliver,
    format_outcome,
    process_event,
    recent_public_history,
    register_event,
    reset_conversation_triage,
)
from rag_tcc_django.channels.triage import (
    AUTOMATION_NOTICE,
    TriageProfile,
    advance_triage,
    is_substantive_initial_question,
)
from rag_tcc_django.channels.webhooks import (
    WebhookAuthenticationError,
    idempotency_key,
    parse_and_minimize,
    verify_webhook,
)
from rag_tcc_django.rag.contracts import RagOutcome

pytestmark = pytest.mark.django_db
FIXTURE = Path("tests/fixtures/chatwoot/v4.16.0/message_created.json")


def signed(raw: bytes, secret: str, timestamp: str) -> str:
    digest = hmac.new(secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256)
    return "sha256=" + digest.hexdigest()


def inbound_event(message_id: str, content: str) -> WebhookEvent:
    payload = parse_and_minimize(FIXTURE.read_bytes())
    payload["message_id"] = message_id
    payload["content"] = content
    return WebhookEvent.objects.create(
        idempotency_key=f"delivery:{message_id}",
        delivery_id=message_id,
        raw_checksum=hashlib.sha256(message_id.encode()).hexdigest(),
        event_type="message_created",
        external_event_id=message_id,
        payload=payload,
    )


def completed_conversation() -> Conversation:
    return Conversation.objects.create(
        account_id="1",
        inbox_id="2",
        external_id="42",
        contact_id="501",
        audience_type=AudienceType.CURRENT_STUDENT,
        is_uem_student=True,
        center="CTC",
        program="PCC",
        course=CourseLevel.MASTERS,
        entry_year=2024,
        triage_completed_at=timezone.now(),
        context={
            "triage": {
                "audience_type": AudienceType.CURRENT_STUDENT,
                "is_uem_student": True,
                "center": "CTC",
                "program": "PCC",
                "course": CourseLevel.MASTERS,
                "entry_year": 2024,
                "complete": True,
            }
        },
    )


def test_signature_replay_window_and_fixture_minimization() -> None:
    raw = FIXTURE.read_bytes()
    timestamp = str(int(datetime.now(UTC).timestamp()))
    verified = verify_webhook(
        raw_body=raw,
        secret="webhook-secret",
        signature=signed(raw, "webhook-secret", timestamp),
        timestamp=timestamp,
        delivery_id="fixture-701",
        replay_window_seconds=300,
        max_body_bytes=1_048_576,
    )
    payload = parse_and_minimize(raw)
    assert payload["sender_type"] == "contact"
    assert payload["account_id"] == "1"
    assert payload["inbox_id"] == "2"
    assert idempotency_key(verified, payload) == "delivery:fixture-701"
    with pytest.raises(WebhookAuthenticationError):
        verify_webhook(
            raw_body=raw,
            secret="webhook-secret",
            signature="sha256=" + "0" * 64,
            timestamp=timestamp,
            delivery_id="fixture-701",
            replay_window_seconds=300,
            max_body_bytes=1_048_576,
        )


def test_register_event_is_idempotent(django_capture_on_commit_callbacks) -> None:
    dispatched: list[str] = []
    payload = {"event": "message_created", "message_id": "701"}
    with django_capture_on_commit_callbacks(execute=True):
        first, created = register_event(
            idempotency_key="delivery:701",
            delivery_id="701",
            raw_checksum="a" * 64,
            payload=payload,
            dispatch=dispatched.append,
        )
    second, duplicate_created = register_event(
        idempotency_key="delivery:701",
        delivery_id="701",
        raw_checksum="a" * 64,
        payload=payload,
        dispatch=dispatched.append,
    )
    assert created
    assert not duplicate_created
    assert first.pk == second.pk
    assert dispatched == [str(first.pk)]


def test_webhook_api_acknowledges_duplicate(
    client,
    settings,
    django_capture_on_commit_callbacks,
) -> None:
    raw = FIXTURE.read_bytes()
    secret = "webhook-secret"
    timestamp = str(int(datetime.now(UTC).timestamp()))
    settings.CHATWOOT_WEBHOOK_SECRET = secret
    settings.CHATWOOT_REPLAY_WINDOW_SECONDS = 300
    settings.CHATWOOT_WEBHOOK_MAX_BYTES = 1_048_576
    headers = {
        "HTTP_X_CHATWOOT_SIGNATURE": signed(raw, secret, timestamp),
        "HTTP_X_CHATWOOT_TIMESTAMP": timestamp,
        "HTTP_X_CHATWOOT_DELIVERY": "fixture-701",
    }
    with patch("rag_tcc_django.channels.tasks.process_chatwoot_event.delay") as delay:
        with django_capture_on_commit_callbacks(execute=True):
            first = client.post(
                "/webhooks/chatwoot",
                data=raw,
                content_type="application/json",
                **headers,
            )
            second = client.post(
                "/webhooks/chatwoot",
                data=raw,
                content_type="application/json",
                **headers,
            )
    assert first.status_code == 202
    assert first.json()["status"] == "accepted"
    assert second.json()["status"] == "duplicate"
    delay.assert_called_once()


def test_deterministic_triage_validates_each_field_without_llm() -> None:
    started = advance_triage(TriageProfile(), "Olá!", current_year=2026)
    assert not started.accepted
    assert started.reason == "triage_started_from_message"
    assert started.response.startswith("Para começar:")

    ambiguous = advance_triage(started.profile, "não", current_year=2026)
    assert not ambiguous.accepted
    assert "Aluno atual" in ambiguous.response
    assert "Público externo" in ambiguous.response

    uem = advance_triage(started.profile, "1", current_year=2026)
    assert uem.profile.audience_type == AudienceType.CURRENT_STUDENT
    assert uem.profile.is_uem_student is True
    assert uem.reason == "triage_missing_center"

    center = advance_triage(uem.profile, "CTC", current_year=2026)
    assert center.profile.center == "CTC"
    assert center.reason == "triage_missing_program"

    invalid_program = advance_triage(center.profile, "não sei", current_year=2026)
    assert not invalid_program.accepted
    assert invalid_program.profile == center.profile
    assert invalid_program.response.startswith("Não consegui identificar")

    program = advance_triage(center.profile, "Meu programa é o PPGCC", current_year=2026)
    course = advance_triage(program.profile, "Mestrado", current_year=2026)
    completed = advance_triage(course.profile, "Entrei em 2025", current_year=2026)
    assert completed.completed
    assert completed.profile == TriageProfile(
        audience_type=AudienceType.CURRENT_STUDENT,
        center="CTC",
        program="PCC",
        course=CourseLevel.MASTERS,
        entry_year=2025,
    )
    assert completed.response.startswith("Triagem concluída.")


def test_triage_lists_and_accepts_only_programs_from_selected_center() -> None:
    prospective = advance_triage(TriageProfile(), "3", current_year=2026)
    center = advance_triage(prospective.profile, "CCE", current_year=2026)

    assert center.profile.center == "CCE"
    assert center.reason == "triage_missing_program"
    assert "PBE, PCM, PFI, PMA, PQU, MNPEF, PROFCIAMB, PROFMAT" in center.response
    assert "PCC" not in center.response

    wrong_center = advance_triage(center.profile, "PCC", current_year=2026)
    assert not wrong_center.accepted
    assert wrong_center.profile == center.profile
    assert "Para o CCE" in wrong_center.response

    program = advance_triage(center.profile, "PFI", current_year=2026)
    assert program.profile.program == "PFI"
    assert program.reason == "triage_missing_course"
    completed = advance_triage(program.profile, "Doutorado", current_year=2026)

    assert completed.completed
    assert completed.profile.program == "PFI"
    assert completed.profile.entry_year is None
    assert completed.profile.as_context()["center"] == "CCE"


def test_triage_rejects_a_persisted_program_from_another_center() -> None:
    profile = TriageProfile(
        audience_type=AudienceType.PROSPECTIVE_STUDENT,
        center="CCE",
        program="PCC",
        course=CourseLevel.MASTERS,
    )
    conversation = Conversation.objects.create(
        account_id="1",
        inbox_id="2",
        external_id="inconsistent-program-center",
        audience_type=AudienceType.PROSPECTIVE_STUDENT,
        center="CCE",
        program="PCC",
        course=CourseLevel.MASTERS,
    )

    assert profile.missing_fields == ("program",)
    assert profile.as_context()["program"] is None
    assert not conversation.triage_is_complete


def test_known_legacy_program_implies_center_without_restarting_triage() -> None:
    conversation = Conversation.objects.create(
        account_id="1",
        inbox_id="2",
        external_id="legacy-profile",
        is_uem_student=True,
        program="PCC",
        course=CourseLevel.MASTERS,
        entry_year=2025,
    )
    profile = TriageProfile.from_conversation(conversation)

    assert profile.is_complete
    assert profile.audience_type == AudienceType.CURRENT_STUDENT
    assert profile.as_context()["center"] == "CTC"


def test_audience_data_migration_classifies_legacy_profiles_and_context() -> None:
    current = Conversation.objects.create(
        account_id="1",
        inbox_id="2",
        external_id="legacy-current",
        is_uem_student=True,
        context={"triage": {"is_uem_student": True}},
    )
    external = Conversation.objects.create(
        account_id="1",
        inbox_id="2",
        external_id="legacy-external",
        is_uem_student=False,
        context={"triage": {"is_uem_student": False}},
    )
    untouched = Conversation.objects.create(
        account_id="1",
        inbox_id="2",
        external_id="legacy-unstarted",
    )
    migration = importlib.import_module(
        "rag_tcc_django.channels.migrations.0008_conversation_audience_type_and_initial_question"
    )

    migration.classify_legacy_audiences(django_apps, None)

    current.refresh_from_db()
    external.refresh_from_db()
    untouched.refresh_from_db()
    assert current.audience_type == AudienceType.CURRENT_STUDENT
    assert current.context["triage"]["audience_type"] == AudienceType.CURRENT_STUDENT
    assert external.audience_type == AudienceType.EXTERNAL
    assert external.context["triage"]["audience_type"] == AudienceType.EXTERNAL
    assert untouched.audience_type == ""


def test_triage_has_distinct_minimum_profile_for_each_non_current_audience() -> None:
    former = advance_triage(TriageProfile(), "2", current_year=2026)
    former = advance_triage(former.profile, "CTC", current_year=2026)
    former = advance_triage(former.profile, "PCC", current_year=2026)
    former = advance_triage(former.profile, "Doutorado", current_year=2026)
    assert not former.completed
    assert former.reason == "triage_missing_entry_year"
    former = advance_triage(former.profile, "2020", current_year=2026)
    assert former.completed
    assert former.profile.audience_type == AudienceType.FORMER_STUDENT
    assert former.profile.is_uem_student is False

    prospective = advance_triage(TriageProfile(), "interessado", current_year=2026)
    prospective = advance_triage(prospective.profile, "CTC", current_year=2026)
    prospective = advance_triage(prospective.profile, "PCC", current_year=2026)
    prospective = advance_triage(prospective.profile, "Mestrado", current_year=2026)
    assert prospective.completed
    assert prospective.profile.entry_year is None

    external = advance_triage(TriageProfile(), "público externo", current_year=2026)
    external = advance_triage(external.profile, "CTC", current_year=2026)
    assert external.completed
    assert external.profile.program is None
    assert external.profile.course is None
    assert external.profile.entry_year is None


def test_only_substantive_initial_questions_are_preserved() -> None:
    assert is_substantive_initial_question("Como funciona o estágio de docência?")
    assert is_substantive_initial_question("Gostaria de saber o prazo da qualificação")
    assert not is_substantive_initial_question("Olá, tudo bem?")
    assert not is_substantive_initial_question("Quero ingressar")


def test_chatwoot_triage_precedes_rag_and_persists_profile(
    settings,
    django_capture_on_commit_callbacks,
) -> None:
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_BOT_ENABLED = True
    settings.CHATWOOT_HUMAN_HANDOFF_ENABLED = True

    class RecordingOrchestrator:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def run(self, question, **kwargs):  # type: ignore[no-untyped-def]
            self.calls.append({"question": question, **kwargs})
            return RagOutcome(
                run_id="00000000-0000-0000-0000-000000000001",
                answer="Resposta fundamentada.",
                citations=[],
                sources=[],
                handoff=False,
                duration_ms=5,
            )

    orchestrator = RecordingOrchestrator()
    dispatched: list[str] = []
    messages = (
        ("801", "Olá!"),
        ("802", "Sim, sou aluno da UEM"),
        ("803", "CTC"),
        ("804", "PCC"),
        ("805", "Mestrado"),
        ("806", "2024"),
        ("807", "Como funciona a qualificação?"),
    )
    with django_capture_on_commit_callbacks(execute=True):
        for message_id, content in messages:
            process_event(
                str(inbound_event(message_id, content).pk),
                orchestrator=orchestrator,  # type: ignore[arg-type]
                dispatch_delivery=dispatched.append,
                dispatch_sync=lambda _: None,
            )

    conversation = Conversation.objects.get(external_id="42")
    deliveries = list(
        OutboundDelivery.objects.filter(conversation=conversation)
        .order_by("created_at")
        .values_list("content", flat=True)
    )
    assert conversation.triage_is_complete
    assert conversation.audience_type == AudienceType.CURRENT_STUDENT
    assert conversation.is_uem_student is True
    assert conversation.center == "CTC"
    assert conversation.program == "PCC"
    assert conversation.course == CourseLevel.MASTERS
    assert conversation.entry_year == 2024
    assert conversation.triage_completed_at is not None
    assert conversation.context["triage"]["complete"] is True
    assert conversation.context["triage"]["audience_type"] == (AudienceType.CURRENT_STUDENT)
    assert conversation.triage_initial_question == ""
    assert Message.objects.filter(
        conversation=conversation,
        direction=MessageDirection.INBOUND,
    ).count() == len(messages)
    assert len(deliveries) == len(messages)
    assert deliveries[0].startswith(f"{AUTOMATION_NOTICE}\n\nPara começar:")
    assert sum(AUTOMATION_NOTICE in delivery for delivery in deliveries) == 1
    assert deliveries[-2].startswith("Triagem concluída.")
    assert deliveries[-1] == "Resposta fundamentada."
    assert len(dispatched) == len(messages)
    assert len(orchestrator.calls) == 1
    assert orchestrator.calls[0] == {
        "question": "Como funciona a qualificação?",
        "current_message": "Como funciona a qualificação?",
        "history": [{"role": "user", "content": content} for _, content in messages[:-1]],
        "context": conversation.context,
        "conversation_id": str(conversation.pk),
        "clarifications_remaining": 2,
        "reraise_timeout": False,
    }


def test_initial_question_is_resumed_when_external_profile_becomes_complete(
    settings,
    django_capture_on_commit_callbacks,
) -> None:
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_BOT_ENABLED = True

    class RecordingOrchestrator:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def run(self, question, **kwargs):  # type: ignore[no-untyped-def]
            self.calls.append({"question": question, **kwargs})
            return RagOutcome(
                run_id="00000000-0000-0000-0000-000000000031",
                answer="Resposta automática para o público externo.",
                citations=[],
                sources=[],
                handoff=False,
                duration_ms=5,
            )

    orchestrator = RecordingOrchestrator()
    dispatched: list[str] = []
    messages = (
        ("external-1", "Como funciona o estágio de docência do PCC?"),
        ("external-2", "4"),
        ("external-3", "CTC"),
    )
    with django_capture_on_commit_callbacks(execute=True):
        for index, (message_id, content) in enumerate(messages):
            process_event(
                str(inbound_event(message_id, content).pk),
                orchestrator=orchestrator,  # type: ignore[arg-type]
                dispatch_delivery=dispatched.append,
                dispatch_sync=lambda _: None,
            )
            if index == 0:
                pending = Conversation.objects.get(external_id="42")
                assert pending.triage_initial_question == messages[0][1]
                assert orchestrator.calls == []

    conversation = Conversation.objects.get(external_id="42")
    deliveries = list(
        OutboundDelivery.objects.filter(conversation=conversation)
        .order_by("created_at")
        .values_list("content", flat=True)
    )
    assert conversation.audience_type == AudienceType.EXTERNAL
    assert conversation.is_uem_student is False
    assert conversation.center == "CTC"
    assert conversation.program == ""
    assert conversation.course == ""
    assert conversation.entry_year is None
    assert conversation.triage_is_complete
    assert conversation.triage_initial_question == ""
    assert deliveries == [
        (
            f"{AUTOMATION_NOTICE}\n\n"
            "Para começar: qual é sua relação com a UEM? Responda com uma opção: "
            "1 — Aluno atual; 2 — Ex-aluno; 3 — Interessado em ingressar; "
            "4 — Público externo."
        ),
        (
            "Qual centro da UEM está relacionado à sua dúvida ou ao seu vínculo? "
            "Informe uma das siglas: CCA, CCB, CCE, CCH, CCS, CSA, CTC."
        ),
        "Resposta automática para o público externo.",
    ]
    assert len(dispatched) == 3
    assert orchestrator.calls == [
        {
            "question": "Como funciona o estágio de docência do PCC?",
            "current_message": "Como funciona o estágio de docência do PCC?",
            "history": [
                {
                    "role": "user",
                    "content": "Como funciona o estágio de docência do PCC?",
                },
                {"role": "user", "content": "4"},
            ],
            "context": conversation.context,
            "conversation_id": str(conversation.pk),
            "clarifications_remaining": 2,
            "reraise_timeout": False,
        }
    ]


def test_duplicate_external_message_does_not_advance_triage(settings) -> None:
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_BOT_ENABLED = True
    conversation = Conversation.objects.create(
        account_id="1",
        inbox_id="2",
        external_id="42",
    )
    Message.objects.create(
        conversation=conversation,
        direction=MessageDirection.INBOUND,
        external_id="901",
        content="Sim",
        content_checksum=hashlib.sha256(b"Sim").hexdigest(),
    )
    event = inbound_event("901", "Sim")

    processed = process_event(str(event.pk), dispatch_delivery=lambda _: None)

    conversation.refresh_from_db()
    assert processed.status == WebhookStatus.IGNORED
    assert processed.error_code == "duplicate_message"
    assert conversation.is_uem_student is None
    assert conversation.audience_type == ""
    assert not OutboundDelivery.objects.exists()


def test_recent_public_history_keeps_newest_messages_with_both_limits(settings) -> None:
    settings.RAG_HISTORY_MAX_MESSAGES = 3
    settings.RAG_HISTORY_MAX_CHARS = 14
    conversation = completed_conversation()
    rows = [
        (MessageDirection.INBOUND, "primeira"),
        (MessageDirection.OUTBOUND, "segunda"),
        (MessageDirection.INBOUND, "terceira"),
        (MessageDirection.OUTBOUND, "quarta"),
    ]
    for index, (direction, content) in enumerate(rows):
        Message.objects.create(
            conversation=conversation,
            direction=direction,
            external_id=f"history-{index}",
            content=content,
            content_checksum=hashlib.sha256(content.encode()).hexdigest(),
        )

    assert recent_public_history(conversation) == [
        {"role": "user", "content": "terceira"},
        {"role": "assistant", "content": "quarta"},
    ]


def test_returning_closed_conversation_to_bot_resets_triage(settings) -> None:
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    conversation = completed_conversation()
    conversation.status = ConversationStatus.CLOSED
    conversation.triage_initial_question = "Dúvida guardada"
    conversation.pending_question = "Pergunta anterior"
    conversation.clarification_attempts = 1
    conversation.save(
        update_fields=(
            "status",
            "triage_initial_question",
            "pending_question",
            "clarification_attempts",
            "updated_at",
        )
    )
    event = WebhookEvent.objects.create(
        idempotency_key="delivery:reopened",
        delivery_id="reopened",
        raw_checksum="c" * 64,
        event_type="conversation_status_changed",
        payload={
            "event": "conversation_status_changed",
            "account_id": "1",
            "inbox_id": "2",
            "conversation_id": "42",
            "conversation_status": "pending",
        },
    )

    processed = process_event(str(event.pk))

    conversation.refresh_from_db()
    assert processed.status == WebhookStatus.COMPLETED
    assert conversation.status == ConversationStatus.BOT
    assert not conversation.triage_is_complete
    assert conversation.audience_type == ""
    assert conversation.is_uem_student is None
    assert conversation.program == ""
    assert conversation.course == ""
    assert conversation.entry_year is None
    assert conversation.triage_completed_at is None
    assert conversation.triage_initial_question == ""
    assert conversation.pending_question == ""
    assert conversation.clarification_attempts == 0
    assert "triage" not in conversation.context
    assert not OutboundDelivery.objects.exists()


def test_first_message_reopens_and_restarts_triage_if_status_event_is_late(settings) -> None:
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_BOT_ENABLED = True
    conversation = completed_conversation()
    conversation.status = ConversationStatus.CLOSED
    conversation.save(update_fields=("status", "updated_at"))

    process_event(str(inbound_event("902", "Olá novamente").pk), dispatch_delivery=lambda _: None)

    conversation.refresh_from_db()
    delivery = OutboundDelivery.objects.get(conversation=conversation)
    assert conversation.status == ConversationStatus.BOT
    assert not conversation.triage_is_complete
    assert conversation.context["triage"]["complete"] is False
    assert delivery.content.startswith(f"{AUTOMATION_NOTICE}\n\nPara começar:")


def test_inbound_processing_creates_one_delivery_and_handoff(
    settings,
    django_capture_on_commit_callbacks,
) -> None:
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_BOT_ENABLED = True
    settings.CHATWOOT_HUMAN_HANDOFF_ENABLED = True
    completed_conversation()
    event = WebhookEvent.objects.create(
        idempotency_key="delivery:handoff",
        delivery_id="handoff",
        raw_checksum="b" * 64,
        event_type="message_created",
        external_event_id="701",
        payload=parse_and_minimize(FIXTURE.read_bytes()),
    )

    class HandoffOrchestrator:
        def run(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            return RagOutcome(
                run_id="00000000-0000-0000-0000-000000000001",
                answer="Não há evidência suficiente.",
                citations=[],
                sources=[],
                handoff=True,
                handoff_reason="insufficient_evidence",
                duration_ms=5,
            )

    dispatched: list[str] = []
    synchronized: list[str] = []
    with django_capture_on_commit_callbacks(execute=True):
        process_event(
            str(event.pk),
            orchestrator=HandoffOrchestrator(),  # type: ignore[arg-type]
            dispatch_delivery=dispatched.append,
            dispatch_sync=synchronized.append,
        )
    process_event(
        str(event.pk),
        orchestrator=HandoffOrchestrator(),  # type: ignore[arg-type]
        dispatch_delivery=dispatched.append,
        dispatch_sync=synchronized.append,
    )
    event.refresh_from_db()
    conversation = Conversation.objects.get()
    assert event.status == WebhookStatus.COMPLETED
    assert conversation.status == ConversationStatus.HANDOFF
    deliveries = list(OutboundDelivery.objects.order_by("created_at"))
    assert len(deliveries) == 2
    assert deliveries[0].private is False
    assert deliveries[1].private is True
    assert "Perfil validado na triagem" in deliveries[1].content
    assert "- Público: Aluno atual" in deliveries[1].content
    assert "Como funciona" not in deliveries[1].content
    assert dispatched == [str(delivery.pk) for delivery in deliveries]
    assert synchronized == [str(conversation.pk)]


def test_chatwoot_clarification_resumes_original_question_on_next_message(settings) -> None:
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_BOT_ENABLED = True
    conversation = completed_conversation()

    class ClarifyingOrchestrator:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        def run(self, question, **kwargs):  # type: ignore[no-untyped-def]
            self.calls.append({"question": question, **kwargs})
            if len(self.calls) == 1:
                return RagOutcome(
                    run_id="00000000-0000-0000-0000-000000000011",
                    answer="A migração será com ou sem defesa da dissertação?",
                    citations=[],
                    sources=[],
                    related_sources=[
                        {
                            "document_title": "Regulamento de migração",
                            "official_url": "https://example.edu/migracao.pdf",
                        }
                    ],
                    handoff=False,
                    needs_clarification=True,
                    clarification_question=("A migração será com ou sem defesa da dissertação?"),
                    duration_ms=5,
                )
            return RagOutcome(
                run_id="00000000-0000-0000-0000-000000000012",
                answer="Sem defesa, aplicam-se os requisitos indicados na norma.",
                citations=[],
                sources=[],
                handoff=False,
                duration_ms=5,
            )

    orchestrator = ClarifyingOrchestrator()
    process_event(
        str(inbound_event("clarify-1", "Como migro do mestrado para o doutorado?").pk),
        orchestrator=orchestrator,  # type: ignore[arg-type]
        dispatch_delivery=lambda _: None,
    )
    conversation.refresh_from_db()
    assert conversation.pending_question == "Como migro do mestrado para o doutorado?"
    assert conversation.clarification_attempts == 1
    assert conversation.status == ConversationStatus.INVESTIGATING
    clarification_delivery = OutboundDelivery.objects.get(conversation=conversation)
    assert not clarification_delivery.private
    assert "Documentos relacionados (não confirmam a resposta):" in clarification_delivery.content
    assert "https://example.edu/migracao.pdf" in clarification_delivery.content

    process_event(
        str(inbound_event("clarify-2", "Sem defesa da dissertação").pk),
        orchestrator=orchestrator,  # type: ignore[arg-type]
        dispatch_delivery=lambda _: None,
    )
    conversation.refresh_from_db()
    assert conversation.pending_question == ""
    assert conversation.clarification_attempts == 0
    assert conversation.status == ConversationStatus.BOT
    assert orchestrator.calls[1]["question"] == ("Como migro do mestrado para o doutorado?")
    assert orchestrator.calls[1]["current_message"] == "Sem defesa da dissertação"
    assert orchestrator.calls[1]["clarifications_remaining"] == 1
    assert orchestrator.calls[1]["history"] == [
        {
            "role": "user",
            "content": "Como migro do mestrado para o doutorado?",
        }
    ]
    investigation_context = orchestrator.calls[1]["context"]["investigation"]  # type: ignore[index]
    assert investigation_context == {
        "original_question": "Como migro do mestrado para o doutorado?",
        "current_response": "Sem defesa da dissertação",
        "attempts_used": 1,
        "attempts_remaining": 1,
    }
    assert list(
        OutboundDelivery.objects.filter(conversation=conversation)
        .order_by("created_at")
        .values_list("content", flat=True)
    ) == [
        clarification_delivery.content,
        "Sem defesa, aplicam-se os requisitos indicados na norma.",
    ]


def test_chatwoot_allows_two_clarifications_then_clears_on_limit_handoff(settings) -> None:
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_BOT_ENABLED = True
    settings.CHATWOOT_HUMAN_HANDOFF_ENABLED = True
    conversation = completed_conversation()

    class LimitedOrchestrator:
        calls = 0

        def run(self, question, **kwargs):  # type: ignore[no-untyped-def]
            self.calls += 1
            if self.calls <= 2:
                return RagOutcome(
                    run_id=f"00000000-0000-0000-0000-00000000002{self.calls}",
                    answer=(
                        "Você fará a migração com defesa?"
                        if self.calls == 1
                        else "A mudança ocorrerá antes ou depois da qualificação?"
                    ),
                    citations=[],
                    sources=[],
                    handoff=False,
                    needs_clarification=True,
                    clarification_question=(
                        "Você fará a migração com defesa?"
                        if self.calls == 1
                        else "A mudança ocorrerá antes ou depois da qualificação?"
                    ),
                    duration_ms=5,
                )
            assert kwargs["clarifications_remaining"] == 0
            return RagOutcome(
                run_id="00000000-0000-0000-0000-000000000023",
                answer="Vou encaminhar a dúvida para atendimento humano.",
                citations=[],
                sources=[],
                handoff=True,
                handoff_reason="clarification_limit",
                duration_ms=5,
            )

    orchestrator = LimitedOrchestrator()
    process_event(
        str(inbound_event("limit-1", "Como funciona a migração?").pk),
        orchestrator=orchestrator,  # type: ignore[arg-type]
        dispatch_delivery=lambda _: None,
    )
    process_event(
        str(inbound_event("limit-2", "Não sei responder").pk),
        orchestrator=orchestrator,  # type: ignore[arg-type]
        dispatch_delivery=lambda _: None,
    )
    conversation.refresh_from_db()
    assert conversation.status == ConversationStatus.INVESTIGATING
    assert conversation.clarification_attempts == 2

    process_event(
        str(inbound_event("limit-3", "Ainda não sei").pk),
        orchestrator=orchestrator,  # type: ignore[arg-type]
        dispatch_delivery=lambda _: None,
        dispatch_sync=lambda _: None,
    )

    conversation.refresh_from_db()
    assert conversation.pending_question == ""
    assert conversation.clarification_attempts == 0
    assert conversation.status == ConversationStatus.HANDOFF
    assert conversation.handoff_reason == "clarification_limit"


def test_delivery_is_reconciled_and_persisted(settings) -> None:
    conversation = Conversation.objects.create(
        account_id="1",
        inbox_id="2",
        external_id="42",
    )
    delivery_record = OutboundDelivery.objects.create(
        conversation=conversation,
        idempotency_key="rag:event:answer",
        content="Resposta com fonte.",
    )

    class FakeClient:
        calls = 0

        def send(self, delivery):  # type: ignore[no-untyped-def]
            self.calls += 1
            return "999"

    fake = FakeClient()
    sent = deliver(str(delivery_record.pk), client=fake)  # type: ignore[arg-type]
    repeated = deliver(str(delivery_record.pk), client=fake)  # type: ignore[arg-type]
    assert sent.status == DeliveryStatus.SENT
    assert repeated.status == DeliveryStatus.SENT
    assert fake.calls == 1
    assert sent.message.external_id == "999"


def test_private_delivery_is_not_reused_as_public_llm_history() -> None:
    conversation = completed_conversation()
    private_note = OutboundDelivery.objects.create(
        conversation=conversation,
        idempotency_key="rag:event:handoff-note",
        content="Contexto operacional somente para atendentes.",
        private=True,
    )

    class FakeClient:
        def send(self, delivery):  # type: ignore[no-untyped-def]
            return "private-999"

    sent = deliver(str(private_note.pk), client=FakeClient())  # type: ignore[arg-type]

    assert sent.message.direction == MessageDirection.SYSTEM
    assert recent_public_history(conversation) == []


def test_chatwoot_client_uses_proxy_safe_access_token_header(settings) -> None:
    settings.CHATWOOT_BASE_URL = "http://chatwoot.test:8080/"
    settings.CHATWOOT_AGENT_BOT_ACCESS_TOKEN = "bot-token"
    http_client = MagicMock()

    with patch(
        "rag_tcc_django.channels.client.httpx.Client",
        return_value=http_client,
    ) as client_factory:
        client = ChatwootClient()
        client.close()

    client_factory.assert_called_once_with(
        base_url="http://chatwoot.test:8080",
        headers={"api-access-token": "bot-token"},
        timeout=10.0,
    )
    http_client.close.assert_called_once_with()


def test_format_outcome_includes_official_document_url() -> None:
    formatted = format_outcome(
        "Resposta fundamentada.",
        [
            {
                "document_title": "Resolução 153/2025",
                "document_version": 1,
                "page_start": 5,
                "page_end": 6,
                "official_url": "https://pcc.uem.br/resolucao.pdf",
            }
        ],
    )

    assert formatted == (
        "Resposta fundamentada.\n\n"
        "Fontes:\n"
        "- Resolução 153/2025 (v1, p. 5-6)\n"
        "  https://pcc.uem.br/resolucao.pdf"
    )


def test_admin_urls_are_named() -> None:
    assert reverse("admin:rag_channels_conversation_changelist").endswith(
        "/admin/rag_channels/conversation/"
    )


def test_related_documents_are_presented_separately_from_confirmed_sources():
    message = format_outcome(
        "O trecho não esclarece a regra. Você se refere à eleição ou à votação?",
        [],
        [
            {"document_title": "Regulamento CTC", "official_url": "https://example.edu/ctc.pdf"},
            {"document_title": "Documento", "official_url": "javascript:alert(1)"},
        ],
    )
    assert "Documentos relacionados (não confirmam a resposta):" in message
    assert "https://example.edu/ctc.pdf" in message
    assert "Fontes:" not in message
    assert "javascript:" not in message


def test_conversation_updated_payload_keeps_only_label_change() -> None:
    raw = json.dumps(
        {
            "event": "conversation_updated",
            "id": 42,
            "inbox_id": 2,
            "status": "pending",
            "labels": ["vip", "human_handoff", "", 7],
            "account": {"id": 1, "name": "UEM"},
            "meta": {"sender": {"id": 501, "type": "contact", "email": "x@example.com"}},
            "changed_attributes": [
                {"updated_at": {"previous_value": 1, "current_value": 2}},
                {
                    "label_list": {
                        "previous_value": ["vip"],
                        "current_value": ["vip", "human_handoff"],
                    }
                },
            ],
        }
    ).encode()

    payload = parse_and_minimize(raw)

    assert payload["event"] == "conversation_updated"
    assert payload["conversation_id"] == "42"
    assert payload["account_id"] == "1"
    assert payload["inbox_id"] == "2"
    assert payload["labels"] == ["vip", "human_handoff"]
    assert payload["label_change"] == {
        "previous": ["vip"],
        "current": ["vip", "human_handoff"],
    }
    assert "x@example.com" not in json.dumps(payload)


def test_message_payload_exposes_conversation_labels() -> None:
    payload = parse_and_minimize(FIXTURE.read_bytes())

    assert payload["labels"] == []
    assert payload["label_change"] is None


def test_automation_notice_returns_after_triage_reset(settings) -> None:
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_BOT_ENABLED = True

    process_event(str(inbound_event("951", "Olá").pk), dispatch_delivery=lambda _: None)
    process_event(str(inbound_event("952", "talvez").pk), dispatch_delivery=lambda _: None)
    conversation = Conversation.objects.get(external_id="42")
    first, repeated = (
        OutboundDelivery.objects.filter(conversation=conversation)
        .order_by("created_at")
        .values_list("content", flat=True)
    )
    assert first.startswith(AUTOMATION_NOTICE)
    assert AUTOMATION_NOTICE not in repeated

    reset_conversation_triage(conversation, activate_bot=True)
    process_event(str(inbound_event("953", "Olá de novo").pk), dispatch_delivery=lambda _: None)

    latest = OutboundDelivery.objects.filter(conversation=conversation).latest("created_at")
    assert latest.content.startswith(AUTOMATION_NOTICE)
