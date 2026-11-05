"""Cliente pequeno de saída para o Chatwoot com reconciliação de entregas."""

from __future__ import annotations

from typing import Any

import httpx
from django.conf import settings

from rag_tcc_django.channels.models import (
    ChatwootConversationStatus,
    Conversation,
    OutboundDelivery,
)


def configured_inbox_ids() -> frozenset[str]:
    """Caixas de entrada da conta atendidas pelo bot (CHATWOOT_INBOX_ID separado por vírgulas)."""
    return frozenset(
        inbox_id.strip() for inbox_id in settings.CHATWOOT_INBOX_ID.split(",") if inbox_id.strip()
    )


class ChatwootError(RuntimeError):
    retryable = False


class TemporaryChatwootError(ChatwootError):
    retryable = True


class ChatwootNotFoundError(ChatwootError):
    """O Chatwoot respondeu 404: o recurso não existe (por exemplo, conversa excluída)."""


class ChatwootClient:
    def __init__(self, client: httpx.Client | None = None) -> None:
        if not settings.CHATWOOT_BASE_URL or not settings.CHATWOOT_AGENT_BOT_ACCESS_TOKEN:
            raise ChatwootError("Chatwoot is not configured")
        self._owned_client = client is None
        self._client = client or httpx.Client(
            base_url=settings.CHATWOOT_BASE_URL.rstrip("/"),
            # O Rack normaliza as duas grafias para HTTP_API_ACCESS_TOKEN, enquanto
            # servidores intermediários HTTP podem descartar campos com sublinhados no nome.
            headers={"api-access-token": settings.CHATWOOT_AGENT_BOT_ACCESS_TOKEN},
            timeout=10.0,
        )

    def close(self) -> None:
        if self._owned_client:
            self._client.close()

    def send(self, delivery: OutboundDelivery) -> str:
        conversation = delivery.conversation
        path = self._conversation_path(conversation)
        current = self._request("GET", path)
        messages = current.get("messages")
        if not isinstance(messages, list):
            raise ChatwootError("Chatwoot returned an invalid conversation")
        for message in messages:
            attributes = message.get("content_attributes") if isinstance(message, dict) else None
            if (
                isinstance(attributes, dict)
                and attributes.get("rag_tcc_delivery_id") == delivery.idempotency_key
            ):
                external_id = message.get("id")
                if isinstance(external_id, int | str):
                    return str(external_id)
        response = self._request(
            "POST",
            f"{path}/messages",
            json={
                "content": delivery.content,
                "message_type": "outgoing",
                "private": delivery.private,
                "content_type": "text",
                "content_attributes": {"rag_tcc_delivery_id": delivery.idempotency_key},
                "sender_type": "AgentBot",
                "sender_id": int(settings.CHATWOOT_AGENT_BOT_ID),
            },
        )
        external_id = response.get("id")
        if not isinstance(external_id, int | str):
            raise ChatwootError("Chatwoot returned no message identifier")
        return str(external_id)

    def synchronize(
        self,
        conversation: Conversation,
        *,
        desired_status: str,
        handoff_team_id: str = "",
        handoff_label: bool | None = None,
    ) -> str:
        """Leva a conversa ao status desejado.

        ``handoff_label``: True põe a etiqueta (o bot encaminhou), False a retira (o
        Django devolveu ao bot ou encerrou) e None não a toca: quando é o atendente que
        põe ou tira a etiqueta, o Django só acompanha e não escreve de volta, de modo
        que nenhum eco contradiz uma ação de uma pessoa.
        """
        valid_statuses = set(ChatwootConversationStatus.values)
        if desired_status not in valid_statuses:
            raise ChatwootError("invalid desired Chatwoot conversation status")
        path = self._conversation_path(conversation)
        current = self._request("GET", path)
        observed_status = current.get("status")
        if observed_status not in valid_statuses:
            raise ChatwootError("Chatwoot returned an invalid conversation status")
        # Ao devolver ao bot, a etiqueta sai antes da mudança de status.
        if handoff_label is False:
            self._synchronize_handoff_label(path, active=False)
        # Ao passar para atendimento humano, o AgentBot sai antes da abertura. Senão a
        # atribuição feita depois pelo Chatwoot (política da caixa ou automação da equipe)
        # convive com o bot, que continua aparecendo como responsável. Um atendente já
        # atribuído não é tocado.
        meta = current.get("meta")
        observed_assignee_type = meta.get("assignee_type") if isinstance(meta, dict) else None
        if (
            desired_status == ChatwootConversationStatus.OPEN
            and observed_assignee_type == "AgentBot"
        ):
            # Sem novo responsável, o Chatwoot responde null.
            self._request(
                "POST", f"{path}/assignments", json={"assignee_id": None}, allow_empty=True
            )
        if observed_status != desired_status:
            self._request(
                "POST",
                f"{path}/toggle_status",
                json={"status": desired_status},
            )
        if handoff_label is True:
            self._synchronize_handoff_label(path, active=True)

        if desired_status == ChatwootConversationStatus.PENDING:
            self._request(
                "POST",
                f"{path}/assignments",
                json={
                    "assignee_id": int(settings.CHATWOOT_AGENT_BOT_ID),
                    "assignee_type": "AgentBot",
                },
            )
        elif desired_status == ChatwootConversationStatus.OPEN and handoff_team_id:
            self._request(
                "POST",
                f"{path}/assignments",
                json={"team_id": int(handoff_team_id)},
            )
        return desired_status

    def conversation_exists(self, conversation: Conversation) -> bool:
        """Consulta a conversa no Chatwoot; só o 404 significa que ela foi excluída."""
        try:
            self._request("GET", self._conversation_path(conversation))
        except ChatwootNotFoundError:
            return False
        return True

    def _synchronize_handoff_label(self, path: str, *, active: bool) -> None:
        response = self._request("GET", f"{path}/labels")
        current_labels = response.get("payload")
        if not isinstance(current_labels, list) or not all(
            isinstance(label, str) for label in current_labels
        ):
            raise ChatwootError("Chatwoot returned an invalid conversation label list")

        managed_label = settings.CHATWOOT_HANDOFF_LABEL
        if active:
            desired_labels = (
                current_labels
                if managed_label in current_labels
                else [*current_labels, managed_label]
            )
        else:
            desired_labels = [label for label in current_labels if label != managed_label]
        if desired_labels != current_labels:
            self._request(
                "POST",
                f"{path}/labels",
                json={"labels": desired_labels},
            )

    @staticmethod
    def _conversation_path(conversation: Conversation) -> str:
        if (
            conversation.account_id != settings.CHATWOOT_ACCOUNT_ID
            or conversation.inbox_id not in configured_inbox_ids()
        ):
            raise ChatwootError("conversation target is outside configured Chatwoot scope")
        return (
            f"/api/v1/accounts/{conversation.account_id}/conversations/{conversation.external_id}"
        )

    def _request(
        self, method: str, path: str, *, allow_empty: bool = False, **kwargs: Any
    ) -> dict[str, Any]:
        try:
            response = self._client.request(method, path, **kwargs)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise TemporaryChatwootError(type(exc).__name__) from exc
        if response.status_code == 404:
            raise ChatwootNotFoundError("Chatwoot HTTP 404")
        if response.status_code >= 400:
            error_type = (
                TemporaryChatwootError
                if response.status_code in {408, 409, 425, 429} or response.status_code >= 500
                else ChatwootError
            )
            raise error_type(f"Chatwoot HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ChatwootError("Chatwoot returned invalid JSON") from exc
        if payload is None and allow_empty:
            return {}
        if not isinstance(payload, dict):
            raise ChatwootError("Chatwoot returned an invalid envelope")
        return payload
