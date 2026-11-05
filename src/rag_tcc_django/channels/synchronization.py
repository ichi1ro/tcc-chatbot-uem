"""Reconciliação por estado entre as conversas do Django e do Chatwoot."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from rag_tcc_django.channels.client import ChatwootClient, ChatwootError, configured_inbox_ids
from rag_tcc_django.channels.lifecycle import desired_chatwoot_status
from rag_tcc_django.channels.models import (
    Conversation,
    ConversationStatus,
    Message,
    OutboundDelivery,
)

SyncDispatch = Callable[[str], object]


def _lock_key(conversation_id: object) -> int:
    return int.from_bytes(uuid.UUID(str(conversation_id)).bytes[:8], "big", signed=True)


@contextmanager
def conversation_sync_lock(conversation_id: object) -> Iterator[None]:
    """Serializa as sincronizações de uma conversa entre os processos do worker."""
    key = _lock_key(conversation_id)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_lock(%s)", [key])
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [key])


def enqueue_chatwoot_sync(
    conversation_id: object,
    *,
    dispatch: SyncDispatch | None = None,
) -> bool:
    if not settings.CHATWOOT_BOT_ENABLED:
        return False
    if dispatch is None:
        from rag_tcc_django.channels.tasks import synchronize_chatwoot_conversation

        dispatch = synchronize_chatwoot_conversation.delay
    normalized_id = str(conversation_id)
    transaction.on_commit(lambda: dispatch(normalized_id))
    return True


def _handoff_label_for(status: str) -> bool | None:
    """O Django só escreve a etiqueta pelas decisões dele mesmo.

    O bot a põe quando encaminha (handoff) e a tira quando a conversa volta ao bot ou é
    encerrada; nas mudanças feitas por um atendente (human, snoozed), não a toca.
    """
    if status == ConversationStatus.HANDOFF:
        return True
    if status in (
        ConversationStatus.BOT,
        ConversationStatus.INVESTIGATING,
        ConversationStatus.CLOSED,
    ):
        return False
    return None


def synchronize_conversation(
    conversation_id: str,
    *,
    client: ChatwootClient | None = None,
    dispatch: SyncDispatch | None = None,
) -> Conversation:
    # Duas sincronizações da mesma conversa intercalavam os pedidos ao Chatwoot e a
    # conversa oscilava entre bot e atendente; a segunda agora espera a primeira.
    with conversation_sync_lock(conversation_id):
        return _synchronize_conversation(conversation_id, client=client, dispatch=dispatch)


def _synchronize_conversation(
    conversation_id: str,
    *,
    client: ChatwootClient | None,
    dispatch: SyncDispatch | None,
) -> Conversation:
    with transaction.atomic():
        conversation = Conversation.objects.select_for_update().get(pk=conversation_id)
        desired_status = desired_chatwoot_status(conversation.status)
        conversation.chatwoot_sync_attempts += 1
        conversation.chatwoot_sync_error = ""
        conversation.save(
            update_fields=(
                "chatwoot_sync_attempts",
                "chatwoot_sync_error",
                "updated_at",
            )
        )

    outbound = client or ChatwootClient()
    try:
        applied_status = outbound.synchronize(
            conversation,
            desired_status=desired_status,
            handoff_team_id=settings.CHATWOOT_HANDOFF_TEAM_ID,
            handoff_label=_handoff_label_for(conversation.status),
        )
    finally:
        if client is None:
            outbound.close()

    with transaction.atomic():
        synchronized = Conversation.objects.select_for_update().get(pk=conversation_id)
        latest_desired_status = desired_chatwoot_status(synchronized.status)
        synchronized.chatwoot_status = applied_status
        synchronized.chatwoot_synced_at = timezone.now()
        synchronized.chatwoot_sync_error = ""
        synchronized.save(
            update_fields=(
                "chatwoot_status",
                "chatwoot_synced_at",
                "chatwoot_sync_error",
                "updated_at",
            )
        )
        if latest_desired_status != applied_status:
            enqueue_chatwoot_sync(synchronized.pk, dispatch=dispatch)
    return synchronized


def mark_chatwoot_sync_failure(conversation_id: str, exc: Exception) -> None:
    Conversation.objects.filter(pk=conversation_id).update(
        chatwoot_sync_error=(f"{type(exc).__name__}: falha ao sincronizar; consulte os logs.")[:300]
    )


@dataclass
class OrphanScan:
    """Resultado da comparação das conversas do Django com as do Chatwoot."""

    checked: int = 0
    orphans: list[Conversation] = field(default_factory=list)
    unchecked: list[Conversation] = field(default_factory=list)

    @property
    def all_missing(self) -> bool:
        # Se nenhuma conversa existe, o mais provável é configuração errada (token,
        # conta ou caixa), não exclusões no Chatwoot: nesse caso nada é excluído.
        return self.checked > 1 and len(self.orphans) == self.checked


def find_orphan_conversations(
    conversations: Iterable[Conversation] | None = None,
    *,
    client: ChatwootClient | None = None,
) -> OrphanScan:
    """Lista as conversas do Django que já não existem no Chatwoot (resposta 404).

    Conversas de outra conta ou de caixas que não estão mais em CHATWOOT_INBOX_ID não
    são consultadas; erros que não sejam 404 deixam a conversa em ``unchecked``.
    """
    if conversations is None:
        conversations = Conversation.objects.filter(
            account_id=settings.CHATWOOT_ACCOUNT_ID,
            inbox_id__in=configured_inbox_ids(),
        ).order_by("created_at")
    scan = OrphanScan()
    outbound = client or ChatwootClient()
    try:
        for conversation in conversations:
            try:
                exists = outbound.conversation_exists(conversation)
            except ChatwootError:
                scan.unchecked.append(conversation)
                continue
            scan.checked += 1
            if not exists:
                scan.orphans.append(conversation)
    finally:
        if client is None:
            outbound.close()
    return scan


def delete_conversations(conversation_ids: Iterable[object]) -> int:
    """Exclui conversas com as mensagens e entregas; as execuções do RAG ficam, sem conversa."""
    ids = list(conversation_ids)
    with transaction.atomic():
        OutboundDelivery.objects.filter(conversation_id__in=ids).delete()
        Message.objects.filter(conversation_id__in=ids).delete()
        _, deleted = Conversation.objects.filter(pk__in=ids).delete()
    return deleted.get(Conversation._meta.label, 0)
