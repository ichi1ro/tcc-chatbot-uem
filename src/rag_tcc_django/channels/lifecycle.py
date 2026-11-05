"""Mapeamento puro de estados entre o controle do Django e a visibilidade no Chatwoot."""

from __future__ import annotations

from dataclasses import dataclass

from rag_tcc_django.channels.models import (
    ChatwootConversationStatus,
    ConversationStatus,
)

BOT_OWNED_STATUSES = frozenset((ConversationStatus.BOT, ConversationStatus.INVESTIGATING))
HUMAN_OWNED_STATUSES = frozenset(
    (
        ConversationStatus.HANDOFF,
        ConversationStatus.HUMAN,
        ConversationStatus.SNOOZED,
        ConversationStatus.CLOSED,
    )
)

_REMOTE_BY_LOCAL = {
    ConversationStatus.BOT: ChatwootConversationStatus.PENDING,
    ConversationStatus.INVESTIGATING: ChatwootConversationStatus.PENDING,
    ConversationStatus.HANDOFF: ChatwootConversationStatus.OPEN,
    ConversationStatus.HUMAN: ChatwootConversationStatus.OPEN,
    ConversationStatus.SNOOZED: ChatwootConversationStatus.SNOOZED,
    ConversationStatus.CLOSED: ChatwootConversationStatus.RESOLVED,
}

_INITIAL_LOCAL_BY_REMOTE = {
    ChatwootConversationStatus.PENDING: ConversationStatus.BOT,
    ChatwootConversationStatus.OPEN: ConversationStatus.HANDOFF,
    ChatwootConversationStatus.SNOOZED: ConversationStatus.SNOOZED,
    ChatwootConversationStatus.RESOLVED: ConversationStatus.CLOSED,
}


@dataclass(frozen=True, slots=True)
class RemoteStatusTransition:
    status: str
    clear_investigation: bool = False
    clear_handoff: bool = False
    reset_triage: bool = False


def desired_chatwoot_status(local_status: str) -> str:
    try:
        return str(_REMOTE_BY_LOCAL[local_status])
    except KeyError as exc:
        raise ValueError("Estado local de conversa inválido.") from exc


def initial_local_status(remote_status: str) -> str:
    return str(_INITIAL_LOCAL_BY_REMOTE.get(remote_status, ConversationStatus.BOT))


def bot_may_respond(local_status: str) -> bool:
    return local_status in BOT_OWNED_STATUSES


def transition_from_handoff_label(
    local_status: str,
    *,
    label: str,
    labels: list[str],
    label_change: dict[str, list[str]] | None = None,
    presence_pauses: bool = True,
) -> str | None:
    """A etiqueta de handoff é o único interruptor entre o bot e o atendente.

    Adicionada, pausa o bot; retirada, devolve a conversa ao bot. Numa mensagem do
    contato (``presence_pauses``), a simples presença também pausa, para o caso de o
    aviso da etiqueta ter se perdido.
    """
    if local_status == ConversationStatus.CLOSED:
        return None
    previous = (label_change or {}).get("previous", [])
    current = (label_change or {}).get("current", labels)
    added = label in current and label not in previous
    present = presence_pauses and label in labels
    if local_status in BOT_OWNED_STATUSES and (added if label_change else present):
        return str(ConversationStatus.HUMAN)
    removed = label_change is not None and label in previous and label not in current
    if removed and label not in labels and local_status in HUMAN_OWNED_STATUSES:
        return str(ConversationStatus.BOT)
    return None


def transition_from_chatwoot(
    local_status: str,
    remote_status: str,
) -> RemoteStatusTransition | None:
    """Mudança de status observada no Chatwoot.

    Quem atende é decidido só pela etiqueta de handoff; o status do Chatwoot é
    visibilidade. As exceções são o encerramento (resolvida) e a reabertura de uma
    conversa encerrada, que começa uma sessão nova com o bot; a suspensão e a
    retomada de um atendimento humano acompanham o status.
    """
    if remote_status == ChatwootConversationStatus.RESOLVED:
        return RemoteStatusTransition(
            status=ConversationStatus.CLOSED,
            clear_investigation=True,
        )
    if local_status == ConversationStatus.CLOSED:
        return RemoteStatusTransition(
            status=ConversationStatus.BOT,
            clear_investigation=True,
            clear_handoff=True,
            reset_triage=True,
        )
    if remote_status == ChatwootConversationStatus.SNOOZED and local_status in {
        ConversationStatus.HANDOFF,
        ConversationStatus.HUMAN,
    }:
        return RemoteStatusTransition(status=ConversationStatus.SNOOZED)
    if (
        local_status == ConversationStatus.SNOOZED
        and remote_status != ChatwootConversationStatus.SNOOZED
    ):
        return RemoteStatusTransition(status=ConversationStatus.HUMAN)
    return RemoteStatusTransition(status=local_status)
