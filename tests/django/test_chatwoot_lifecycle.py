from __future__ import annotations

import json
from datetime import timedelta
from unittest.mock import MagicMock, patch

import httpx
import pytest
from celery.exceptions import Retry
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from langchain_core.runnables import RunnableLambda

from rag_tcc_django.channels.client import (
    ChatwootClient,
    ChatwootError,
    TemporaryChatwootError,
)
from rag_tcc_django.channels.lifecycle import (
    bot_may_respond,
    desired_chatwoot_status,
    transition_from_chatwoot,
    transition_from_handoff_label,
)
from rag_tcc_django.channels.models import (
    AudienceType,
    ChatwootConversationStatus,
    Conversation,
    ConversationStatus,
    CourseLevel,
    OutboundDelivery,
    WebhookEvent,
    WebhookStatus,
)
from rag_tcc_django.channels.services import BOT_RETURN_NOTICE, process_event
from rag_tcc_django.channels.synchronization import (
    mark_chatwoot_sync_failure,
    synchronize_conversation,
)
from rag_tcc_django.channels.tasks import synchronize_chatwoot_conversation
from rag_tcc_django.rag.contracts import IntentDecision, RagOutcome
from rag_tcc_django.rag.langchain import RagStages
from rag_tcc_django.rag.orchestration import RagOrchestrator

pytestmark = pytest.mark.django_db


def _conversation(*, status: str = ConversationStatus.BOT) -> Conversation:
    return Conversation.objects.create(
        account_id="1",
        inbox_id="2",
        external_id="42",
        contact_id="501",
        status=status,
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


def _event(
    identifier: str,
    *,
    event_type: str = "message_created",
    remote_status: str = ChatwootConversationStatus.PENDING,
    message_type: str = "incoming",
    sender_type: str = "contact",
    private: bool = False,
    agent_bot_id: str = "",
    correlation_id: str = "",
    labels: list[str] | None = None,
    label_change: dict[str, list[str]] | None = None,
) -> WebhookEvent:
    return WebhookEvent.objects.create(
        idempotency_key=f"lifecycle:{identifier}",
        delivery_id=identifier,
        raw_checksum="a" * 64,
        event_type=event_type,
        external_event_id=identifier,
        payload={
            "event": event_type,
            "account_id": "1",
            "inbox_id": "2",
            "conversation_id": "42",
            "contact_id": "501",
            "message_id": identifier,
            "content": "Mensagem de teste",
            "content_type": "text",
            "message_type": message_type,
            "sender_type": sender_type,
            "private": private,
            "agent_bot_id": agent_bot_id,
            "outbound_correlation_id": correlation_id,
            "conversation_status": remote_status,
            "labels": labels or [],
            "label_change": label_change,
        },
    )


@pytest.mark.parametrize(
    ("local_status", "remote_status", "may_respond"),
    (
        (ConversationStatus.BOT, ChatwootConversationStatus.PENDING, True),
        (ConversationStatus.INVESTIGATING, ChatwootConversationStatus.PENDING, True),
        (ConversationStatus.HANDOFF, ChatwootConversationStatus.OPEN, False),
        (ConversationStatus.HUMAN, ChatwootConversationStatus.OPEN, False),
        (ConversationStatus.SNOOZED, ChatwootConversationStatus.SNOOZED, False),
        (ConversationStatus.CLOSED, ChatwootConversationStatus.RESOLVED, False),
    ),
)
def test_lifecycle_mapping_is_explicit(
    local_status: str,
    remote_status: str,
    may_respond: bool,
) -> None:
    assert desired_chatwoot_status(local_status) == remote_status
    assert bot_may_respond(local_status) is may_respond


def test_remote_transitions_preserve_triage_except_for_new_closed_session() -> None:
    # Pendente no Chatwoot não devolve ao bot: quem decide é a etiqueta.
    kept = transition_from_chatwoot(ConversationStatus.HUMAN, ChatwootConversationStatus.PENDING)
    reopened = transition_from_chatwoot(
        ConversationStatus.CLOSED,
        ChatwootConversationStatus.PENDING,
    )

    assert kept is not None
    assert kept.status == ConversationStatus.HUMAN
    assert not kept.reset_triage
    assert reopened is not None
    assert reopened.status == ConversationStatus.BOT
    assert reopened.reset_triage


def test_chatwoot_client_opens_labels_and_assigns_handoff_team(settings) -> None:
    settings.CHATWOOT_BASE_URL = "http://chatwoot.test"
    settings.CHATWOOT_AGENT_BOT_ACCESS_TOKEN = "bot-token"
    settings.CHATWOOT_AGENT_BOT_ID = "12"
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_HANDOFF_LABEL = "humanhandoff"
    requests: list[tuple[str, str, dict[str, object] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        requests.append((request.method, request.url.path, body))
        if request.method == "GET" and request.url.path.endswith("/labels"):
            payload = {"payload": ["urgente"]}
        elif request.method == "GET":
            payload = {"status": "pending"}
        else:
            payload = {}
        return httpx.Response(200, json=payload, request=request)

    transport = httpx.MockTransport(handler)
    http_client = httpx.Client(transport=transport, base_url=settings.CHATWOOT_BASE_URL)
    conversation = _conversation(status=ConversationStatus.HANDOFF)
    client = ChatwootClient(client=http_client)

    assert (
        client.synchronize(
            conversation,
            desired_status=ChatwootConversationStatus.OPEN,
            handoff_team_id="7",
            handoff_label=True,
        )
        == ChatwootConversationStatus.OPEN
    )
    http_client.close()

    path = "/api/v1/accounts/1/conversations/42"
    assert requests == [
        ("GET", path, None),
        ("POST", f"{path}/toggle_status", {"status": "open"}),
        ("GET", f"{path}/labels", None),
        (
            "POST",
            f"{path}/labels",
            {"labels": ["urgente", "humanhandoff"]},
        ),
        ("POST", f"{path}/assignments", {"team_id": 7}),
    ]


def test_chatwoot_client_skips_toggle_and_returns_assignment_to_agent_bot(settings) -> None:
    settings.CHATWOOT_BASE_URL = "http://chatwoot.test"
    settings.CHATWOOT_AGENT_BOT_ACCESS_TOKEN = "bot-token"
    settings.CHATWOOT_AGENT_BOT_ID = "12"
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_HANDOFF_LABEL = "humanhandoff"
    requests: list[tuple[str, str, dict[str, object] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        requests.append((request.method, request.url.path, body))
        if request.method == "GET" and request.url.path.endswith("/labels"):
            payload = {"payload": ["financeiro", "humanhandoff"]}
        elif request.method == "GET":
            payload = {"status": "pending"}
        else:
            payload = {}
        return httpx.Response(200, json=payload, request=request)

    http_client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url=settings.CHATWOOT_BASE_URL,
    )
    client = ChatwootClient(client=http_client)

    client.synchronize(
        _conversation(),
        desired_status=ChatwootConversationStatus.PENDING,
        handoff_label=False,
    )
    http_client.close()

    assert [method for method, _, _ in requests] == ["GET", "GET", "POST", "POST"]
    assert requests[-2][1].endswith("/labels")
    assert requests[-2][2] == {"labels": ["financeiro"]}
    assert requests[-1][1].endswith("/assignments")
    assert requests[-1][2] == {"assignee_id": 12, "assignee_type": "AgentBot"}


@pytest.mark.parametrize(
    "desired_status",
    (ChatwootConversationStatus.OPEN, ChatwootConversationStatus.SNOOZED),
)
def test_chatwoot_client_does_not_rewrite_converged_handoff_labels(
    settings,
    desired_status: str,
) -> None:
    settings.CHATWOOT_BASE_URL = "http://chatwoot.test"
    settings.CHATWOOT_AGENT_BOT_ACCESS_TOKEN = "bot-token"
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_HANDOFF_LABEL = "humanhandoff"
    requests: list[tuple[str, str, dict[str, object] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        requests.append((request.method, request.url.path, body))
        payload = (
            {"payload": ["humanhandoff", "manual"]}
            if request.url.path.endswith("/labels")
            else {"status": desired_status}
        )
        return httpx.Response(200, json=payload, request=request)

    http_client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url=settings.CHATWOOT_BASE_URL,
    )
    client = ChatwootClient(client=http_client)

    client.synchronize(
        _conversation(status=ConversationStatus.HANDOFF),
        desired_status=desired_status,
        handoff_label=True,
    )
    http_client.close()

    assert [(method, path.rsplit("/", 1)[-1]) for method, path, _ in requests] == [
        ("GET", "42"),
        ("GET", "labels"),
    ]


def test_chatwoot_client_removes_only_handoff_label_when_resolved(settings) -> None:
    settings.CHATWOOT_BASE_URL = "http://chatwoot.test"
    settings.CHATWOOT_AGENT_BOT_ACCESS_TOKEN = "bot-token"
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_HANDOFF_LABEL = "humanhandoff"
    requests: list[tuple[str, str, dict[str, object] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        requests.append((request.method, request.url.path, body))
        payload = (
            {"payload": ["auditoria", "humanhandoff"]}
            if request.method == "GET" and request.url.path.endswith("/labels")
            else {"status": "resolved"}
            if request.method == "GET"
            else {}
        )
        return httpx.Response(200, json=payload, request=request)

    http_client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url=settings.CHATWOOT_BASE_URL,
    )
    client = ChatwootClient(client=http_client)

    client.synchronize(
        _conversation(status=ConversationStatus.CLOSED),
        desired_status=ChatwootConversationStatus.RESOLVED,
        handoff_label=False,
    )
    http_client.close()

    assert requests[-1][1].endswith("/labels")
    assert requests[-1][2] == {"labels": ["auditoria"]}


def test_chatwoot_client_rejects_target_outside_configured_scope(settings) -> None:
    settings.CHATWOOT_BASE_URL = "http://chatwoot.test"
    settings.CHATWOOT_AGENT_BOT_ACCESS_TOKEN = "bot-token"
    settings.CHATWOOT_ACCOUNT_ID = "99"
    settings.CHATWOOT_INBOX_ID = "2"
    http_client = MagicMock()
    client = ChatwootClient(client=http_client)

    with pytest.raises(ChatwootError, match="outside configured Chatwoot scope"):
        client.synchronize(
            _conversation(),
            desired_status=ChatwootConversationStatus.PENDING,
        )

    http_client.request.assert_not_called()


def test_level_triggered_sync_audits_and_reschedules_stale_target(
    settings,
    django_capture_on_commit_callbacks,
) -> None:
    settings.CHATWOOT_BOT_ENABLED = True
    settings.CHATWOOT_HANDOFF_TEAM_ID = "7"
    conversation = _conversation(status=ConversationStatus.HANDOFF)
    calls: list[tuple[str, str]] = []
    dispatched: list[str] = []

    class RacingClient:
        def synchronize(  # type: ignore[no-untyped-def]
            self, current, *, desired_status, handoff_team_id, handoff_label=None
        ):
            calls.append((desired_status, handoff_team_id))
            Conversation.objects.filter(pk=current.pk).update(status=ConversationStatus.BOT)
            return desired_status

    with django_capture_on_commit_callbacks(execute=True):
        synchronized = synchronize_conversation(
            str(conversation.pk),
            client=RacingClient(),  # type: ignore[arg-type]
            dispatch=dispatched.append,
        )

    synchronized.refresh_from_db()
    assert calls == [(ChatwootConversationStatus.OPEN, "7")]
    assert synchronized.status == ConversationStatus.BOT
    assert synchronized.chatwoot_status == ChatwootConversationStatus.OPEN
    assert synchronized.chatwoot_synced_at is not None
    assert synchronized.chatwoot_sync_attempts == 1
    assert synchronized.chatwoot_sync_error == ""
    assert dispatched == [str(conversation.pk)]


def test_sync_task_retries_only_temporary_chatwoot_failure(settings) -> None:
    settings.CELERY_TASK_MAX_RETRIES = 2
    failure = TemporaryChatwootError("temporary detail must not be persisted")

    with (
        patch(
            "rag_tcc_django.channels.tasks.synchronize_conversation",
            side_effect=failure,
        ),
        patch("rag_tcc_django.channels.tasks.mark_chatwoot_sync_failure") as mark,
        patch.object(
            synchronize_chatwoot_conversation,
            "retry",
            side_effect=Retry("scheduled retry"),
        ) as retry,
        pytest.raises(Retry),
    ):
        synchronize_chatwoot_conversation.run("conversation-id")

    mark.assert_called_once_with("conversation-id", failure)
    retry.assert_called_once_with(exc=failure, countdown=1)
    assert synchronize_chatwoot_conversation.max_retries == 2


def test_opening_in_chatwoot_does_not_change_who_answers(settings) -> None:
    """O status do Chatwoot é visibilidade: abrir a conversa não pausa o bot."""
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    conversation = _conversation(status=ConversationStatus.INVESTIGATING)
    conversation.pending_question = "Pergunta ainda em investigação"
    conversation.clarification_attempts = 1
    conversation.save(update_fields=("pending_question", "clarification_attempts", "updated_at"))
    event = _event(
        "remote-open",
        event_type="conversation_status_changed",
        remote_status=ChatwootConversationStatus.OPEN,
    )

    processed = process_event(str(event.pk), dispatch_sync=lambda _: None)

    conversation.refresh_from_db()
    assert processed.status == WebhookStatus.COMPLETED
    assert conversation.status == ConversationStatus.INVESTIGATING
    assert conversation.pending_question == "Pergunta ainda em investigação"
    assert conversation.chatwoot_status == ChatwootConversationStatus.OPEN


@pytest.mark.parametrize(
    ("remote_status", "start", "expected"),
    (
        # Adiar um atendimento humano é acompanhado; adiar uma conversa do bot, não.
        (ChatwootConversationStatus.SNOOZED, ConversationStatus.HUMAN, ConversationStatus.SNOOZED),
        (ChatwootConversationStatus.SNOOZED, ConversationStatus.BOT, ConversationStatus.BOT),
        (
            ChatwootConversationStatus.RESOLVED,
            ConversationStatus.INVESTIGATING,
            ConversationStatus.CLOSED,
        ),
    ),
)
def test_status_webhook_represents_snoozed_and_resolved(
    settings,
    remote_status: str,
    start: str,
    expected: str,
) -> None:
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    conversation = _conversation(status=start)
    event = _event(
        f"status-{remote_status}-{start}",
        event_type="conversation_status_changed",
        remote_status=remote_status,
    )

    processed = process_event(str(event.pk), dispatch_sync=lambda _: None)

    conversation.refresh_from_db()
    assert processed.status == WebhookStatus.COMPLETED
    assert conversation.status == expected
    assert conversation.chatwoot_status == remote_status


@pytest.mark.parametrize(
    ("start", "expected"),
    (
        # A resposta registra a intervenção numa conversa já com o atendente...
        (ConversationStatus.HANDOFF, ConversationStatus.HUMAN),
        # ...mas não tira a conversa do bot: para assumir, põe-se a etiqueta.
        (ConversationStatus.BOT, ConversationStatus.BOT),
    ),
)
def test_agent_message_only_marks_intervention_on_human_conversation(
    settings, start: str, expected: str
) -> None:
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_BOT_ENABLED = True
    conversation = _conversation(status=start)
    event = _event(
        f"human-outgoing-{start}",
        message_type="outgoing",
        sender_type="user",
    )

    processed = process_event(str(event.pk))

    conversation.refresh_from_db()
    assert processed.status == WebhookStatus.IGNORED
    assert processed.error_code == "non_contact_message"
    assert conversation.status == expected


def test_agent_bot_message_does_not_look_like_human_intervention(settings) -> None:
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_AGENT_BOT_ID = "12"
    conversation = _conversation()
    event = _event(
        "agent-bot-outgoing",
        remote_status=ChatwootConversationStatus.OPEN,
        message_type="outgoing",
        sender_type="agentbot",
        agent_bot_id="12",
    )

    processed = process_event(str(event.pk))

    conversation.refresh_from_db()
    assert processed.status == WebhookStatus.IGNORED
    assert processed.error_code == "agent_bot_message"
    assert conversation.status == ConversationStatus.BOT


def test_sync_failure_persists_only_sanitized_diagnostic() -> None:
    conversation = _conversation()

    mark_chatwoot_sync_failure(
        str(conversation.pk),
        TemporaryChatwootError("token=never-store-this"),
    )

    conversation.refresh_from_db()
    assert conversation.chatwoot_sync_error.startswith("TemporaryChatwootError:")
    assert "never-store-this" not in conversation.chatwoot_sync_error


def test_panel_keeps_only_restart_triage_and_links_to_chatwoot(
    client,
    settings,
    django_capture_on_commit_callbacks,
) -> None:
    """Assumir, devolver e encerrar ficam no Chatwoot; o painel leva até a conversa."""
    from rag_tcc_django.admin_site import ADMIN_MODE_SESSION_KEY

    settings.CHATWOOT_BOT_ENABLED = True
    settings.CHATWOOT_PUBLIC_URL = "http://chatwoot.test:8080"
    administrator = get_user_model().objects.create_superuser(
        username="chatwoot-lifecycle-admin",
        password="secret",
    )
    client.force_login(administrator)
    conversation = _conversation(status=ConversationStatus.HUMAN)
    conversation.triage_initial_question = "Como funciona a qualificação?"
    conversation.save(update_fields=("triage_initial_question", "updated_at"))
    url = reverse("admin:rag_channels_conversation_changelist")
    link = "http://chatwoot.test:8080/app/accounts/1/conversations/42"

    for mode in ("guided", "advanced"):
        session = client.session
        session[ADMIN_MODE_SESSION_KEY] = mode
        session.save()
        page = client.get(url)
        actions = {value for value, _ in page.context["action_form"].fields["action"].choices}
        assert actions == {"", "restart_triage"}
        assert link in page.content.decode()
    detail = client.get(reverse("admin:rag_channels_conversation_change", args=[conversation.pk]))
    assert link in detail.content.decode()

    with (
        patch("rag_tcc_django.channels.tasks.synchronize_chatwoot_conversation.delay") as delay,
        patch("rag_tcc_django.channels.tasks.send_chatwoot_delivery.delay"),
        django_capture_on_commit_callbacks(execute=True),
    ):
        client.post(url, {"action": "restart_triage", "_selected_action": [str(conversation.pk)]})

    conversation.refresh_from_db()
    assert conversation.status == ConversationStatus.BOT
    assert not conversation.triage_is_complete
    assert conversation.triage_initial_question == ""
    assert [call.args for call in delay.call_args_list] == [(str(conversation.pk),)]


HANDOFF = "human_handoff"


@pytest.mark.parametrize(
    ("local_status", "labels", "label_change", "expected"),
    (
        (ConversationStatus.BOT, [HANDOFF], None, ConversationStatus.HUMAN),
        (ConversationStatus.INVESTIGATING, ["vip", HANDOFF], None, ConversationStatus.HUMAN),
        (
            ConversationStatus.BOT,
            [HANDOFF],
            {"previous": [], "current": [HANDOFF]},
            ConversationStatus.HUMAN,
        ),
        (
            ConversationStatus.HUMAN,
            [],
            {"previous": [HANDOFF], "current": []},
            ConversationStatus.BOT,
        ),
        (
            ConversationStatus.HANDOFF,
            ["vip"],
            {"previous": ["vip", HANDOFF], "current": ["vip"]},
            ConversationStatus.BOT,
        ),
        (
            ConversationStatus.SNOOZED,
            [],
            {"previous": [HANDOFF], "current": []},
            ConversationStatus.BOT,
        ),
        # A ausência sem remoção explícita não devolve a conversa ao bot.
        (ConversationStatus.HUMAN, [], None, None),
        (ConversationStatus.HANDOFF, ["vip"], {"previous": [], "current": ["vip"]}, None),
        # Ecos das reconciliações do próprio sistema não alteram o estado.
        (ConversationStatus.HANDOFF, [HANDOFF], {"previous": [], "current": [HANDOFF]}, None),
        (ConversationStatus.BOT, [], {"previous": [HANDOFF], "current": []}, None),
        (ConversationStatus.CLOSED, [HANDOFF], None, None),
        (ConversationStatus.CLOSED, [], {"previous": [HANDOFF], "current": []}, None),
        (ConversationStatus.BOT, ["humanhandoff"], None, None),
    ),
)
def test_handoff_label_transitions(
    local_status: str,
    labels: list[str],
    label_change: dict[str, list[str]] | None,
    expected: str | None,
) -> None:
    assert (
        transition_from_handoff_label(
            local_status,
            label=HANDOFF,
            labels=labels,
            label_change=label_change,
        )
        == expected
    )


def _label_settings(settings) -> None:  # type: ignore[no-untyped-def]
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_BOT_ENABLED = True
    settings.CHATWOOT_HANDOFF_LABEL = HANDOFF


def test_agent_label_pauses_bot_and_opens_conversation(
    settings,
    django_capture_on_commit_callbacks,
) -> None:
    _label_settings(settings)
    conversation = _conversation(status=ConversationStatus.INVESTIGATING)
    conversation.pending_question = "Pergunta em investigação"
    conversation.clarification_attempts = 1
    conversation.save(update_fields=("pending_question", "clarification_attempts", "updated_at"))
    event = _event(
        "label-added",
        event_type="conversation_updated",
        labels=[HANDOFF],
        label_change={"previous": [], "current": [HANDOFF]},
    )
    synced: list[str] = []

    with django_capture_on_commit_callbacks(execute=True):
        processed = process_event(str(event.pk), dispatch_sync=synced.append)

    conversation.refresh_from_db()
    assert processed.status == WebhookStatus.COMPLETED
    assert conversation.status == ConversationStatus.HUMAN
    assert conversation.pending_question == ""
    assert conversation.clarification_attempts == 0
    assert synced == [str(conversation.pk)]
    assert desired_chatwoot_status(conversation.status) == ChatwootConversationStatus.OPEN


def test_removing_label_returns_conversation_to_bot(
    settings,
    django_capture_on_commit_callbacks,
) -> None:
    _label_settings(settings)
    conversation = _conversation(status=ConversationStatus.HUMAN)
    conversation.handoff_reason = "insufficient_evidence"
    conversation.save(update_fields=("handoff_reason", "updated_at"))
    event = _event(
        "label-removed",
        event_type="conversation_updated",
        remote_status=ChatwootConversationStatus.OPEN,
        labels=["vip"],
        label_change={"previous": ["vip", HANDOFF], "current": ["vip"]},
    )
    synced: list[str] = []
    delivered: list[str] = []

    with django_capture_on_commit_callbacks(execute=True):
        process_event(
            str(event.pk), dispatch_sync=synced.append, dispatch_delivery=delivered.append
        )

    conversation.refresh_from_db()
    assert conversation.status == ConversationStatus.BOT
    assert conversation.handoff_reason == ""
    assert synced == [str(conversation.pk)]
    notice = OutboundDelivery.objects.get(conversation=conversation)
    assert notice.content == BOT_RETURN_NOTICE
    assert notice.private is False
    assert delivered == [str(notice.pk)]
    assert desired_chatwoot_status(conversation.status) == ChatwootConversationStatus.PENDING


def test_label_on_contact_message_blocks_rag_even_without_update_event(
    settings,
    django_capture_on_commit_callbacks,
) -> None:
    _label_settings(settings)
    conversation = _conversation()
    event = _event("labelled-message", labels=[HANDOFF])
    orchestrator = MagicMock()

    with django_capture_on_commit_callbacks(execute=True):
        processed = process_event(
            str(event.pk),
            orchestrator=orchestrator,
            dispatch_sync=lambda _: None,
        )

    conversation.refresh_from_db()
    assert processed.status == WebhookStatus.IGNORED
    assert processed.error_code == "human_handoff_active"
    assert conversation.status == ConversationStatus.HUMAN
    orchestrator.run.assert_not_called()


def test_answer_is_discarded_when_agent_takes_over_during_rag(settings) -> None:
    _label_settings(settings)
    conversation = _conversation()
    event = _event("takeover-during-rag")

    def run(question, **kwargs):  # type: ignore[no-untyped-def]
        Conversation.objects.filter(pk=conversation.pk).update(status=ConversationStatus.HUMAN)
        return RagOutcome(
            run_id="00000000-0000-0000-0000-000000000002",
            answer="Resposta que não deve ser enviada.",
            citations=[],
            sources=[],
            handoff=False,
            duration_ms=5,
        )

    orchestrator = MagicMock()
    orchestrator.run.side_effect = run

    processed = process_event(
        str(event.pk),
        orchestrator=orchestrator,
        dispatch_delivery=lambda _: None,
    )

    conversation.refresh_from_db()
    assert processed.status == WebhookStatus.IGNORED
    assert processed.error_code == "human_handoff_active"
    assert conversation.status == ConversationStatus.HUMAN
    assert not OutboundDelivery.objects.filter(conversation=conversation).exists()


def test_contact_asking_for_attendant_skips_pending_triage_and_is_handed_off(
    settings,
    django_capture_on_commit_callbacks,
) -> None:
    _label_settings(settings)
    settings.CHATWOOT_HUMAN_HANDOFF_ENABLED = True
    conversation = Conversation.objects.create(
        account_id="1",
        inbox_id="2",
        external_id="42",
        contact_id="501",
    )
    event = _event("asks-attendant")
    event.payload["content"] = "Quero falar com um atendente"
    event.save(update_fields=("payload",))
    synced: list[str] = []
    delivered: list[str] = []

    with django_capture_on_commit_callbacks(execute=True):
        processed = process_event(
            str(event.pk),
            orchestrator=RagOrchestrator(
                stages=RagStages(
                    router=RunnableLambda(
                        lambda _: IntentDecision(route="human", reason="pediu atendente")
                    ),
                    analysis=MagicMock(),
                    assessment=MagicMock(),
                    answer=MagicMock(),
                )
            ),
            dispatch_delivery=delivered.append,
            dispatch_sync=synced.append,
        )

    conversation.refresh_from_db()
    assert processed.status == WebhookStatus.COMPLETED
    assert conversation.status == ConversationStatus.HANDOFF
    assert conversation.handoff_reason == "user_requested_human"
    assert not conversation.triage_is_complete
    assert synced == [str(conversation.pk)]
    deliveries = OutboundDelivery.objects.filter(conversation=conversation)
    public = deliveries.get(private=False)
    note = deliveries.get(private=True)
    assert "atendente humano" in public.content
    assert "o contato pediu atendimento humano" in note.content
    assert len(delivered) == 2


@pytest.mark.parametrize(
    ("event_type", "remote_status", "expected_sync"),
    (
        ("conversation_created", ChatwootConversationStatus.PENDING, True),
        ("message_created", ChatwootConversationStatus.PENDING, True),
        # Conversa que já nasce aberta fica com os atendentes; o bot não é atribuído.
        ("conversation_created", ChatwootConversationStatus.OPEN, False),
    ),
)
def test_new_bot_conversation_assigns_agent_bot_from_first_event(
    settings,
    django_capture_on_commit_callbacks,
    event_type: str,
    remote_status: str,
    expected_sync: bool,
) -> None:
    _label_settings(settings)
    settings.CHATWOOT_AGENT_BOT_ID = "7"
    event = _event("first-event", event_type=event_type, remote_status=remote_status)
    synced: list[str] = []

    with django_capture_on_commit_callbacks(execute=True):
        process_event(
            str(event.pk),
            orchestrator=MagicMock(),
            dispatch_delivery=lambda _: None,
            dispatch_sync=synced.append,
        )

    conversation = Conversation.objects.get(external_id="42")
    assert synced[:1] == ([str(conversation.pk)] if expected_sync else [])

    # Eventos seguintes da mesma conversa não repetem a atribuição.
    synced.clear()
    second = _event("second-event", event_type="conversation_created", remote_status=remote_status)
    with django_capture_on_commit_callbacks(execute=True):
        process_event(str(second.pk), dispatch_sync=synced.append)
    assert synced == []


def test_pending_sync_assigns_agent_bot(settings) -> None:
    from rag_tcc_django.channels.client import ChatwootClient

    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_AGENT_BOT_ID = "7"
    settings.CHATWOOT_HANDOFF_LABEL = HANDOFF
    conversation = _conversation()
    client = ChatwootClient.__new__(ChatwootClient)
    calls: list[tuple[str, str, object]] = []

    def request(method: str, path: str, **kwargs: object) -> dict[str, object]:
        calls.append((method, path, kwargs.get("json")))
        if path.endswith("/labels"):
            return {"payload": []}
        return {"status": ChatwootConversationStatus.PENDING}

    client._request = request  # type: ignore[method-assign]
    client.synchronize(conversation, desired_status=ChatwootConversationStatus.PENDING)

    assert (
        "POST",
        "/api/v1/accounts/1/conversations/42/assignments",
        {"assignee_id": 7, "assignee_type": "AgentBot"},
    ) in calls


def test_bot_serves_every_configured_inbox_of_the_account(
    settings,
    django_capture_on_commit_callbacks,
) -> None:
    from rag_tcc_django.channels.client import ChatwootClient, ChatwootError

    _label_settings(settings)
    settings.CHATWOOT_INBOX_ID = "2, 3"
    accepted = _event("other-inbox", event_type="conversation_created")
    accepted.payload = {**accepted.payload, "inbox_id": "3"}
    accepted.save(update_fields=("payload",))
    rejected = _event("unknown-inbox", event_type="conversation_created")
    rejected.payload = {**rejected.payload, "inbox_id": "4", "conversation_id": "43"}
    rejected.save(update_fields=("payload",))

    with django_capture_on_commit_callbacks(execute=True):
        assert process_event(str(accepted.pk), dispatch_sync=lambda _: None).status == (
            WebhookStatus.COMPLETED
        )
        ignored = process_event(str(rejected.pk), dispatch_sync=lambda _: None)

    assert ignored.error_code == "out_of_scope_inbox"
    conversation = Conversation.objects.get(external_id="42")
    assert conversation.inbox_id == "3"
    assert ChatwootClient._conversation_path(conversation).endswith("/conversations/42")
    conversation.inbox_id = "4"
    with pytest.raises(ChatwootError):
        ChatwootClient._conversation_path(conversation)


@pytest.mark.parametrize(
    ("local_status", "expected"),
    (
        (ConversationStatus.HANDOFF, ConversationStatus.HANDOFF),
        (ConversationStatus.HUMAN, ConversationStatus.HUMAN),
        # Conversa encerrada e reaberta recomeça pela triagem, sem aviso de retomada.
        (ConversationStatus.CLOSED, ConversationStatus.BOT),
    ),
)
def test_marking_pending_in_chatwoot_does_not_return_to_bot(
    settings,
    django_capture_on_commit_callbacks,
    local_status: str,
    expected: str,
) -> None:
    _label_settings(settings)
    conversation = _conversation(status=local_status)
    event = _event(
        "marked-pending",
        event_type="conversation_status_changed",
        remote_status=ChatwootConversationStatus.PENDING,
    )
    delivered: list[str] = []

    with django_capture_on_commit_callbacks(execute=True):
        process_event(
            str(event.pk), dispatch_sync=lambda _: None, dispatch_delivery=delivered.append
        )

    conversation.refresh_from_db()
    assert conversation.status == expected
    assert not OutboundDelivery.objects.filter(content=BOT_RETURN_NOTICE).exists()
    assert delivered == []


def test_bot_return_notice_is_not_repeated_when_state_flaps(
    settings,
    django_capture_on_commit_callbacks,
) -> None:
    from rag_tcc_django.channels.services import transition_conversation

    _label_settings(settings)
    conversation = _conversation(status=ConversationStatus.HUMAN)
    delivered: list[str] = []

    with django_capture_on_commit_callbacks(execute=True):
        transition_conversation(
            conversation, ConversationStatus.BOT, dispatch_delivery=delivered.append
        )
        transition_conversation(conversation, ConversationStatus.HUMAN)
        transition_conversation(
            conversation, ConversationStatus.BOT, dispatch_delivery=delivered.append
        )

    assert OutboundDelivery.objects.filter(content=BOT_RETURN_NOTICE).count() == 1
    assert len(delivered) == 1

    # Uma nova devolução depois da janela volta a avisar.
    OutboundDelivery.objects.filter(content=BOT_RETURN_NOTICE).update(
        created_at=timezone.now() - timedelta(minutes=5)
    )
    with django_capture_on_commit_callbacks(execute=True):
        transition_conversation(conversation, ConversationStatus.HUMAN)
        transition_conversation(
            conversation, ConversationStatus.BOT, dispatch_delivery=delivered.append
        )
    assert OutboundDelivery.objects.filter(content=BOT_RETURN_NOTICE).count() == 2
    assert len(delivered) == 2


def test_label_presence_only_pauses_bot_when_asked() -> None:
    assert (
        transition_from_handoff_label(
            ConversationStatus.BOT, label=HANDOFF, labels=[HANDOFF], presence_pauses=False
        )
        is None
    )
    assert (
        transition_from_handoff_label(
            ConversationStatus.BOT,
            label=HANDOFF,
            labels=[HANDOFF],
            label_change={"previous": [], "current": [HANDOFF]},
            presence_pauses=False,
        )
        == ConversationStatus.HUMAN
    )


def test_releasing_agent_bot_accepts_null_from_chatwoot(settings) -> None:
    from rag_tcc_django.channels.client import ChatwootClient

    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_HANDOFF_LABEL = HANDOFF
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.method} {request.url.path.rsplit('/', 1)[-1]}")
        if request.url.path.endswith("/assignments"):
            return httpx.Response(200, text="null")
        if request.url.path.endswith("/labels"):
            return httpx.Response(200, json={"payload": []})
        if request.url.path.endswith("/toggle_status"):
            return httpx.Response(200, json={"payload": {"success": True}})
        return httpx.Response(
            200, json={"status": "pending", "meta": {"assignee_type": "AgentBot"}}
        )

    client = ChatwootClient.__new__(ChatwootClient)
    client._client = httpx.Client(
        transport=httpx.MockTransport(handler), base_url="http://chatwoot.test"
    )

    assert client.synchronize(_conversation(), desired_status="open") == "open"
    assert calls[:2] == ["GET 42", "POST assignments"]


@pytest.mark.parametrize(
    ("status", "label"),
    (
        # O bot põe a etiqueta quando ele mesmo encaminha...
        (ConversationStatus.HANDOFF, True),
        # ...e a tira quando o Django devolve ao bot ou encerra.
        (ConversationStatus.BOT, False),
        (ConversationStatus.INVESTIGATING, False),
        (ConversationStatus.CLOSED, False),
        # Mudanças feitas pelo atendente não são reescritas: sem eco que as contradiga.
        (ConversationStatus.HUMAN, None),
        (ConversationStatus.SNOOZED, None),
    ),
)
def test_django_writes_the_label_only_for_its_own_decisions(status: str, label) -> None:
    from rag_tcc_django.channels.synchronization import _handoff_label_for

    assert _handoff_label_for(status) is label


@pytest.mark.parametrize(
    ("observed", "desired", "handoff_label", "observed_labels", "expected_order"),
    (
        # Devolução ao bot pelo Django: tira a etiqueta antes de marcar como pendente.
        ("open", "pending", False, [HANDOFF], ["labels", "toggle_status", "assignments"]),
        # Encaminhamento do bot com o AgentBot responsável: libera o bot, abre, põe a etiqueta.
        ("pending/AgentBot", "open", True, [], ["assignments", "toggle_status", "labels"]),
        # Atendimento humano decidido pelo atendente: só abre; a etiqueta já é dele.
        ("pending/User", "open", None, [HANDOFF], ["toggle_status"]),
    ),
)
def test_sync_orders_label_and_status(
    settings,
    observed: str,
    desired: str,
    handoff_label,
    observed_labels: list[str],
    expected_order: list[str],
) -> None:
    from rag_tcc_django.channels.client import ChatwootClient

    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "2"
    settings.CHATWOOT_AGENT_BOT_ID = "7"
    settings.CHATWOOT_HANDOFF_LABEL = HANDOFF
    client = ChatwootClient.__new__(ChatwootClient)
    writes: list[str] = []

    def request(method: str, path: str, **kwargs: object) -> dict[str, object]:
        if method == "POST":
            writes.append(path.rsplit("/", 1)[-1])
        if path.endswith("/labels"):
            return {"payload": observed_labels}
        status, _, assignee_type = observed.partition("/")
        return {"status": status, "meta": {"assignee_type": assignee_type or None}}

    client._request = request  # type: ignore[method-assign]
    client.synchronize(_conversation(), desired_status=desired, handoff_label=handoff_label)

    assert writes == expected_order
