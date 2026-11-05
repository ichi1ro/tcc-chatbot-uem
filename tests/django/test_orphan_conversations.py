"""Conversas excluídas no Chatwoot e o botão "Sincronizar com o Chatwoot" do painel."""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest
from django.contrib.admin.models import DELETION, LogEntry
from django.contrib.auth import get_user_model
from django.urls import reverse

from rag_tcc_django.channels.client import ChatwootClient, TemporaryChatwootError
from rag_tcc_django.channels.models import Conversation, Message, OutboundDelivery
from rag_tcc_django.channels.synchronization import (
    delete_conversations,
    find_orphan_conversations,
)
from rag_tcc_django.rag.models import QueryRun

pytestmark = pytest.mark.django_db

SYNC_URL = "admin:rag_channels_conversation_sync_chatwoot"


@pytest.fixture
def chatwoot(settings):  # type: ignore[no-untyped-def]
    """Chatwoot falso: responde 404 para as conversas em ``missing``."""
    settings.CHATWOOT_BASE_URL = "http://chatwoot.test"
    settings.CHATWOOT_AGENT_BOT_ACCESS_TOKEN = "bot-token"
    settings.CHATWOOT_ACCOUNT_ID = "1"
    settings.CHATWOOT_INBOX_ID = "1,2"
    state = {"missing": set(), "failing": set()}

    def handler(request: httpx.Request) -> httpx.Response:
        external_id = request.url.path.rstrip("/").rsplit("/", 1)[-1]
        if external_id in state["failing"]:
            return httpx.Response(502, json={}, request=request)
        if external_id in state["missing"]:
            return httpx.Response(404, json={"error": "not found"}, request=request)
        return httpx.Response(200, json={"id": int(external_id)}, request=request)

    def make_client() -> ChatwootClient:
        transport = httpx.MockTransport(handler)
        return ChatwootClient(
            client=httpx.Client(transport=transport, base_url=settings.CHATWOOT_BASE_URL)
        )

    with patch("rag_tcc_django.channels.synchronization.ChatwootClient", side_effect=make_client):
        yield state


def _conversation(external_id: str, *, inbox_id: str = "1") -> Conversation:
    conversation = Conversation.objects.create(
        account_id="1", inbox_id=inbox_id, external_id=external_id
    )
    message = Message.objects.create(conversation=conversation, direction="inbound", content="Olá")
    OutboundDelivery.objects.create(
        conversation=conversation,
        message=message,
        idempotency_key=f"delivery-{external_id}",
        content="Resposta",
    )
    QueryRun.objects.create(question="Como solicitar defesa?", conversation=conversation)
    return conversation


@pytest.fixture
def secretary(client):  # type: ignore[no-untyped-def]
    user = get_user_model().objects.create_superuser(username="secretaria", password="secret")
    client.force_login(user)
    return client


def test_only_not_found_means_conversation_was_deleted(chatwoot) -> None:
    kept, deleted, failing = _conversation("41"), _conversation("42"), _conversation("43")
    chatwoot["missing"].add("42")
    chatwoot["failing"].add("43")

    scan = find_orphan_conversations()

    assert scan.checked == 2
    assert scan.orphans == [deleted]
    assert scan.unchecked == [failing]
    assert not scan.all_missing
    assert kept not in scan.orphans


def test_temporary_failure_is_not_read_as_missing(chatwoot) -> None:
    conversation = _conversation("43")
    chatwoot["failing"].add("43")

    with pytest.raises(TemporaryChatwootError):
        ChatwootClient().conversation_exists(conversation)


def test_conversations_outside_configured_inboxes_are_not_checked(chatwoot) -> None:
    _conversation("41", inbox_id="9")
    chatwoot["missing"].add("41")

    scan = find_orphan_conversations()

    assert (scan.checked, scan.orphans, scan.unchecked) == (0, [], [])


def test_deleting_conversation_keeps_query_runs_without_it(chatwoot) -> None:
    kept, deleted = _conversation("41"), _conversation("42")

    assert delete_conversations([deleted.pk]) == 1

    assert list(Conversation.objects.all()) == [kept]
    assert not Message.objects.filter(conversation_id=deleted.pk).exists()
    assert not OutboundDelivery.objects.filter(conversation_id=deleted.pk).exists()
    assert QueryRun.objects.count() == 2
    assert QueryRun.objects.filter(conversation__isnull=True).count() == 1


def test_panel_lists_orphans_and_deletes_after_confirmation(secretary, chatwoot) -> None:
    kept, deleted = _conversation("41"), _conversation("42")
    chatwoot["missing"].add("42")
    changelist = secretary.get(reverse("admin:rag_channels_conversation_changelist"))
    assert reverse(SYNC_URL) in changelist.content.decode()

    page = secretary.get(reverse(SYNC_URL))

    assert page.status_code == 200
    assert list(page.context["scan"].orphans) == [deleted]
    assert Conversation.objects.count() == 2

    response = secretary.post(reverse(SYNC_URL), {"conversation": [str(deleted.pk)]})

    assert response.status_code == 302
    assert list(Conversation.objects.all()) == [kept]
    assert LogEntry.objects.filter(action_flag=DELETION, object_id=str(deleted.pk)).exists()


def test_confirmation_rechecks_before_deleting(secretary, chatwoot) -> None:
    """Se a conversa voltou a responder no Chatwoot, ela não é excluída."""
    conversation = _conversation("42")

    secretary.post(reverse(SYNC_URL), {"conversation": [str(conversation.pk)]})

    assert Conversation.objects.filter(pk=conversation.pk).exists()


def test_panel_refuses_when_no_conversation_is_found(secretary, chatwoot) -> None:
    _conversation("41")
    _conversation("42")
    chatwoot["missing"].update({"41", "42"})

    response = secretary.get(reverse(SYNC_URL), follow=True)

    assert Conversation.objects.count() == 2
    assert "nada foi excluído" in response.content.decode()


def test_panel_reports_when_everything_is_synchronized(secretary, chatwoot) -> None:
    _conversation("41")

    response = secretary.get(reverse(SYNC_URL), follow=True)

    assert "as 1 conversa(s) existem no Chatwoot" in response.content.decode()


def test_sync_requires_handoff_permission(client, chatwoot) -> None:
    user = get_user_model().objects.create_user(
        username="leitor", password="secret", is_staff=True
    )
    client.force_login(user)

    assert client.get(reverse(SYNC_URL)).status_code == 403
