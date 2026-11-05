"""Máquinas de estado persistentes para entradas e entregas de saída."""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from rag_tcc_django.channels.client import ChatwootClient, configured_inbox_ids
from rag_tcc_django.channels.lifecycle import (
    HUMAN_OWNED_STATUSES,
    bot_may_respond,
    initial_local_status,
    transition_from_chatwoot,
    transition_from_handoff_label,
)
from rag_tcc_django.channels.models import (
    ChatwootConversationStatus,
    Conversation,
    ConversationStatus,
    DeliveryStatus,
    Message,
    MessageDirection,
    OutboundDelivery,
    WebhookEvent,
    WebhookStatus,
)
from rag_tcc_django.channels.synchronization import enqueue_chatwoot_sync
from rag_tcc_django.channels.triage import (
    AUTOMATION_NOTICE,
    TriageProfile,
    advance_triage,
    is_substantive_initial_question,
)
from rag_tcc_django.rag.contracts import RagOutcome
from rag_tcc_django.rag.evidence import safe_official_url
from rag_tcc_django.rag.orchestration import RagOrchestrator
from rag_tcc_django.rag.pipeline import requests_human_attendant

_HANDOFF_REASON_LABELS = {
    "clarification_limit": "limite de esclarecimentos atingido",
    "insufficient_evidence": "evidências institucionais insuficientes",
    "insufficient_evidence_after_correction": ("evidências insuficientes após reformular a busca"),
    "invalid_or_missing_citations": "fontes da resposta não puderam ser validadas",
    "user_requested_human": "o contato pediu atendimento humano",
    "model_requested_handoff": "o assistente solicitou atendimento humano",
    "no_compatible_active_index": "base institucional compatível indisponível",
    "no_evidence": "nenhuma evidência institucional foi localizada",
    "no_evidence_after_clarification": ("nenhuma evidência foi localizada após esclarecimento"),
    "orchestration_failure": "falha controlada na execução do assistente",
}


def register_event(
    *,
    idempotency_key: str,
    delivery_id: str,
    raw_checksum: str,
    payload: dict[str, object],
    dispatch: Callable[[str], object] | None = None,
) -> tuple[WebhookEvent, bool]:
    from rag_tcc_django.channels.tasks import process_chatwoot_event

    dispatch = dispatch or process_chatwoot_event.delay
    try:
        with transaction.atomic():
            event, created = WebhookEvent.objects.get_or_create(
                idempotency_key=idempotency_key,
                defaults={
                    "delivery_id": delivery_id,
                    "raw_checksum": raw_checksum,
                    "event_type": str(payload.get("event", "")),
                    "external_event_id": str(payload.get("message_id", "")),
                    "payload": payload,
                },
            )
            if created:
                transaction.on_commit(lambda: dispatch(str(event.pk)))
    except IntegrityError:
        event = WebhookEvent.objects.get(idempotency_key=idempotency_key)
        created = False
    return event, created


def _ignore(event_id: str, reason: str) -> WebhookEvent:
    WebhookEvent.objects.filter(pk=event_id).update(
        status=WebhookStatus.IGNORED,
        error_code=reason[:80],
        processed_at=timezone.now(),
    )
    return WebhookEvent.objects.get(pk=event_id)


def _clear_investigation(
    conversation: Conversation,
    update_fields: set[str],
) -> None:
    conversation.pending_question = ""
    conversation.clarification_attempts = 0
    update_fields.update(("pending_question", "clarification_attempts"))


def _clear_triage_profile(
    conversation: Conversation,
    update_fields: set[str],
) -> None:
    context = dict(conversation.context)
    context.pop("triage", None)
    context.pop("automation_notice_sent", None)
    conversation.audience_type = ""
    conversation.is_uem_student = None
    conversation.center = ""
    conversation.program = ""
    conversation.course = ""
    conversation.entry_year = None
    conversation.triage_completed_at = None
    conversation.triage_initial_question = ""
    conversation.context = context
    update_fields.update(
        (
            "audience_type",
            "is_uem_student",
            "center",
            "program",
            "course",
            "entry_year",
            "triage_completed_at",
            "triage_initial_question",
            "context",
        )
    )


def reset_conversation_triage(
    conversation: Conversation,
    *,
    activate_bot: bool = False,
) -> Conversation:
    update_fields = {"updated_at"}
    _clear_triage_profile(conversation, update_fields)
    _clear_investigation(conversation, update_fields)
    if activate_bot or conversation.status == ConversationStatus.INVESTIGATING:
        conversation.status = ConversationStatus.BOT
        conversation.handoff_reason = ""
        update_fields.update(("status", "handoff_reason"))
    conversation.save(update_fields=tuple(update_fields))
    return conversation


BOT_RETURN_NOTICE_WINDOW_SECONDS = 30
BOT_RETURN_NOTICE = (
    "O atendimento voltou para o assistente automatizado da pós-graduação. Se ainda "
    "tiver alguma dúvida, é só enviar sua pergunta por aqui; se preferir falar de novo "
    "com uma pessoa, é só pedir."
)


def _announce_bot_return(
    conversation: Conversation,
    previous_status: str,
    dispatch_delivery: Callable[[str], object] | None = None,
) -> None:
    """Avisa o contato quando a conversa sai do atendimento humano e volta ao bot."""
    # Uma conversa encerrada que é reaberta recomeça pela triagem, que já se apresenta.
    if (
        not settings.CHATWOOT_BOT_ENABLED
        or previous_status not in HUMAN_OWNED_STATUSES - {ConversationStatus.CLOSED}
        or not bot_may_respond(conversation.status)
    ):
        return
    # Uma oscilação de estado durante a sincronização não repete o aviso.
    if conversation.deliveries.filter(
        content=BOT_RETURN_NOTICE,
        created_at__gte=timezone.now() - timedelta(seconds=BOT_RETURN_NOTICE_WINDOW_SECONDS),
    ).exists():
        return
    if dispatch_delivery is None:
        from rag_tcc_django.channels.tasks import send_chatwoot_delivery

        dispatch_delivery = send_chatwoot_delivery.delay
    delivery = OutboundDelivery.objects.create(
        idempotency_key=f"bot-return:{conversation.pk}:{uuid.uuid4().hex}",
        conversation=conversation,
        content=BOT_RETURN_NOTICE,
        private=False,
    )
    delivery_id = str(delivery.pk)
    transaction.on_commit(lambda: dispatch_delivery(delivery_id))


def transition_conversation(
    conversation: Conversation,
    status: str,
    *,
    handoff_reason: str = "",
    reset_triage: bool = False,
    dispatch_delivery: Callable[[str], object] | None = None,
) -> Conversation:
    """Aplica uma transição local do operador e suas invariantes de controle."""
    if status not in set(ConversationStatus.values):
        raise ValueError("Situação de conversa inválida.")
    update_fields = {"status", "updated_at"}
    if reset_triage:
        _clear_triage_profile(conversation, update_fields)
    if status != ConversationStatus.INVESTIGATING:
        _clear_investigation(conversation, update_fields)
    if status == ConversationStatus.BOT:
        conversation.handoff_reason = ""
        update_fields.add("handoff_reason")
    elif status == ConversationStatus.HANDOFF:
        conversation.handoff_reason = (
            " ".join(handoff_reason.split())[:200] or "admin_requested_handoff"
        )
        update_fields.add("handoff_reason")
    previous_status = conversation.status
    conversation.status = status
    conversation.save(update_fields=tuple(update_fields))
    _announce_bot_return(conversation, previous_status, dispatch_delivery)
    return conversation


def observe_chatwoot_status(
    conversation: Conversation,
    remote_status: str,
    *,
    dispatch_delivery: Callable[[str], object] | None = None,
) -> Conversation:
    """Aplica uma observação remota sem devolvê-la ao Chatwoot."""
    transition = transition_from_chatwoot(conversation.status, remote_status)
    if transition is None:
        return conversation

    update_fields = {
        "status",
        "chatwoot_status",
        "chatwoot_synced_at",
        "chatwoot_sync_error",
        "updated_at",
    }
    if transition.reset_triage:
        _clear_triage_profile(conversation, update_fields)
    if transition.clear_investigation:
        _clear_investigation(conversation, update_fields)
    if transition.clear_handoff:
        conversation.handoff_reason = ""
        update_fields.add("handoff_reason")
    elif (
        remote_status == ChatwootConversationStatus.OPEN
        and transition.status == ConversationStatus.HANDOFF
        and not conversation.handoff_reason
    ):
        conversation.handoff_reason = "chatwoot_opened"
        update_fields.add("handoff_reason")

    previous_status = conversation.status
    conversation.status = transition.status
    conversation.chatwoot_status = remote_status
    conversation.chatwoot_synced_at = timezone.now()
    conversation.chatwoot_sync_error = ""
    conversation.save(update_fields=tuple(update_fields))
    _announce_bot_return(conversation, previous_status, dispatch_delivery)
    return conversation


def recent_public_history(
    conversation: Conversation,
    *,
    exclude_message_id: object | None = None,
) -> list[dict[str, str]]:
    """Retorna os turnos públicos mais recentes e limitados em ordem cronológica."""
    messages = conversation.messages.filter(
        direction__in=(MessageDirection.INBOUND, MessageDirection.OUTBOUND)
    )
    if exclude_message_id is not None:
        messages = messages.exclude(pk=exclude_message_id)
    newest = list(messages.order_by("-created_at")[: settings.RAG_HISTORY_MAX_MESSAGES])
    remaining_chars = settings.RAG_HISTORY_MAX_CHARS
    selected: list[dict[str, str]] = []
    for message in newest:
        if remaining_chars <= 0:
            break
        content = " ".join(message.content.split())
        if not content:
            continue
        content = content[:remaining_chars]
        selected.append(
            {
                "role": ("user" if message.direction == MessageDirection.INBOUND else "assistant"),
                "content": content,
            }
        )
        remaining_chars -= len(content)
    return list(reversed(selected))


def _finish_event(event_id: str) -> WebhookEvent:
    event = WebhookEvent.objects.select_for_update().get(pk=event_id)
    event.status = WebhookStatus.COMPLETED
    event.processed_at = timezone.now()
    event.save(update_fields=("status", "processed_at", "updated_at"))
    return event


def _ignore_locked_event(event_id: str, reason: str) -> WebhookEvent:
    event = WebhookEvent.objects.select_for_update().get(pk=event_id)
    event.status = WebhookStatus.IGNORED
    event.error_code = reason[:80]
    event.processed_at = timezone.now()
    event.save(update_fields=("status", "error_code", "processed_at", "updated_at"))
    return event


def _observe_payload_status(
    conversation: Conversation,
    remote_status: str,
    *,
    dispatch_sync: Callable[[str], object] | None = None,
    dispatch_delivery: Callable[[str], object] | None = None,
) -> Conversation:
    if remote_status not in set(ChatwootConversationStatus.values):
        return conversation
    with transaction.atomic():
        locked = Conversation.objects.select_for_update().get(pk=conversation.pk)
        previous_status = locked.status
        observed = observe_chatwoot_status(
            locked, remote_status, dispatch_delivery=dispatch_delivery
        )
        # Quando o atendente muda quem atende pelo status (pendente, aberta, resolvida),
        # a etiqueta e o responsável acompanham: marcar como pendente devolve ao bot.
        if _owner(previous_status) != _owner(observed.status):
            enqueue_chatwoot_sync(observed.pk, dispatch=dispatch_sync)
        return observed


def _owner(status: str) -> str:
    if status == ConversationStatus.CLOSED:
        return "closed"
    return "bot" if bot_may_respond(status) else "human"


def _observe_handoff_label(
    conversation: Conversation,
    payload: dict[str, object],
    *,
    presence_pauses: bool = True,
    dispatch_sync: Callable[[str], object] | None = None,
    dispatch_delivery: Callable[[str], object] | None = None,
) -> Conversation:
    """Aplica a etiqueta de handoff vista no Chatwoot e reconcilia o status remoto."""
    labels = payload.get("labels")
    label_change = payload.get("label_change")
    with transaction.atomic():
        locked = Conversation.objects.select_for_update().get(pk=conversation.pk)
        status = transition_from_handoff_label(
            locked.status,
            label=settings.CHATWOOT_HANDOFF_LABEL,
            labels=labels if isinstance(labels, list) else [],
            label_change=label_change if isinstance(label_change, dict) else None,
            presence_pauses=presence_pauses,
        )
        if status is None:
            return locked
        transition_conversation(locked, status, dispatch_delivery=dispatch_delivery)
        enqueue_chatwoot_sync(locked.pk, dispatch=dispatch_sync)
        return locked


def process_event(
    event_id: str,
    *,
    orchestrator: RagOrchestrator | None = None,
    dispatch_delivery: Callable[[str], object] | None = None,
    dispatch_sync: Callable[[str], object] | None = None,
) -> WebhookEvent:
    from rag_tcc_django.channels.tasks import send_chatwoot_delivery

    dispatch_delivery = dispatch_delivery or send_chatwoot_delivery.delay
    pending_question = ""
    clarification_attempts = 0
    rag_context: dict[str, object] = {}
    rag_history: list[dict[str, str]] = []
    with transaction.atomic():
        event = WebhookEvent.objects.select_for_update().get(pk=event_id)
        if event.status in {WebhookStatus.COMPLETED, WebhookStatus.IGNORED}:
            return event
        if event.status == WebhookStatus.PROCESSING:
            return event
        event.status = WebhookStatus.PROCESSING
        event.attempt_count += 1
        event.error_code = ""
        event.error_detail = ""
        event.save(
            update_fields=(
                "status",
                "attempt_count",
                "error_code",
                "error_detail",
                "updated_at",
            )
        )
        payload = dict(event.payload)

    if str(payload.get("account_id", "")) != settings.CHATWOOT_ACCOUNT_ID:
        return _ignore(event_id, "out_of_scope_account")
    inbox_id = str(payload.get("inbox_id", ""))
    if inbox_id not in configured_inbox_ids():
        return _ignore(event_id, "out_of_scope_inbox")
    event_type = str(payload.get("event", ""))
    conversation_id = str(payload.get("conversation_id", ""))
    if not conversation_id:
        return _ignore(event_id, "missing_conversation_id")
    remote_status = str(payload.get("conversation_status", ""))
    valid_remote_status = remote_status in set(ChatwootConversationStatus.values)
    conversation, conversation_created = Conversation.objects.get_or_create(
        provider="chatwoot",
        account_id=settings.CHATWOOT_ACCOUNT_ID,
        external_id=conversation_id,
        defaults={
            "inbox_id": inbox_id,
            "contact_id": str(payload.get("contact_id", "")),
            "status": initial_local_status(remote_status),
            "chatwoot_status": remote_status if valid_remote_status else "",
            "chatwoot_synced_at": timezone.now() if valid_remote_status else None,
        },
    )
    if conversation_created and bot_may_respond(conversation.status):
        # Atribui o agente bot já na primeira interação, e não só ao retirar a etiqueta.
        enqueue_chatwoot_sync(conversation.pk, dispatch=dispatch_sync)
    if event_type == "conversation_created":
        _observe_payload_status(
            conversation,
            remote_status,
            dispatch_sync=dispatch_sync,
            dispatch_delivery=dispatch_delivery,
        )
        return _complete_event(event_id)
    if event_type == "conversation_status_changed":
        _observe_payload_status(
            conversation,
            remote_status,
            dispatch_sync=dispatch_sync,
            dispatch_delivery=dispatch_delivery,
        )
        with transaction.atomic():
            return _finish_event(event_id)
    if event_type == "conversation_updated":
        _observe_handoff_label(
            conversation,
            payload,
            presence_pauses=False,
            dispatch_sync=dispatch_sync,
            dispatch_delivery=dispatch_delivery,
        )
        return _complete_event(event_id)
    if event_type != "message_created":
        return _ignore(event_id, "unsupported_event")
    if payload.get("outbound_correlation_id"):
        return _ignore(event_id, "outbound_correlation")
    sender_type = str(payload.get("sender_type", ""))
    message_type = str(payload.get("message_type", ""))
    is_outgoing = message_type in {"outgoing", "1"}
    configured_bot_id = str(settings.CHATWOOT_AGENT_BOT_ID)
    agent_bot_id = str(payload.get("agent_bot_id", ""))
    is_agent_bot_message = is_outgoing and (
        sender_type in {"agentbot", "agent_bot"}
        or (not sender_type and bool(configured_bot_id) and agent_bot_id == configured_bot_id)
    )
    if is_agent_bot_message:
        return _ignore(event_id, "agent_bot_message")

    conversation = _observe_payload_status(
        conversation,
        remote_status,
        dispatch_sync=dispatch_sync,
        dispatch_delivery=dispatch_delivery,
    )
    conversation = _observe_handoff_label(
        conversation,
        payload,
        dispatch_sync=dispatch_sync,
        dispatch_delivery=dispatch_delivery,
    )
    if message_type not in {"incoming", "0"} or sender_type not in {"contact", "user"}:
        is_public_human_message = (
            is_outgoing
            and not payload.get("private")
            and sender_type in {"user", "agent", "administrator"}
        )
        if is_public_human_message:
            with transaction.atomic():
                locked_conversation = Conversation.objects.select_for_update().get(
                    pk=conversation.pk
                )
                # Quem atende é decidido pela etiqueta: a resposta só registra que o
                # atendente interveio numa conversa que já está com ele.
                if locked_conversation.status == ConversationStatus.HANDOFF:
                    transition_conversation(locked_conversation, ConversationStatus.HUMAN)
        return _ignore(event_id, "non_contact_message")
    if payload.get("private") or str(payload.get("content_type", "")) not in {"", "text"}:
        return _ignore(event_id, "unsupported_message")
    content = " ".join(str(payload.get("content", "")).split())
    if not content:
        return _ignore(event_id, "empty_message")
    if not settings.CHATWOOT_BOT_ENABLED:
        return _ignore(event_id, "automation_disabled")
    if not bot_may_respond(conversation.status):
        return _ignore(event_id, "human_handoff_active")

    external_message_id = str(payload.get("message_id", ""))
    checksum = hashlib.sha256(content.encode()).hexdigest()
    resumed_initial_question = ""
    with transaction.atomic():
        locked_conversation = Conversation.objects.select_for_update().get(pk=conversation.pk)
        inbound_message, message_created = Message.objects.get_or_create(
            conversation=locked_conversation,
            external_id=external_message_id,
            defaults={
                "direction": MessageDirection.INBOUND,
                "content": content,
                "content_checksum": checksum,
                "metadata": {"webhook_event_id": str(event_id)},
            },
        )
        if not message_created:
            return _ignore_locked_event(event_id, "duplicate_message")
        locked_conversation.last_message_at = timezone.now()
        contact_id = str(payload.get("contact_id", ""))
        update_fields = ["last_message_at", "updated_at"]
        if not locked_conversation.contact_id and contact_id:
            locked_conversation.contact_id = contact_id
            update_fields.append("contact_id")

        profile = TriageProfile.from_conversation(locked_conversation)
        # Quem pede um atendente não precisa concluir a triagem antes.
        if not profile.is_complete and not requests_human_attendant(content):
            if (
                profile.audience_type is None
                and not locked_conversation.triage_initial_question
                and is_substantive_initial_question(content)
            ):
                locked_conversation.triage_initial_question = content[:2000]
                update_fields.append("triage_initial_question")
            triage = advance_triage(profile, content)
            locked_conversation.audience_type = triage.profile.audience_type or ""
            locked_conversation.is_uem_student = triage.profile.is_uem_student
            locked_conversation.center = str(triage.profile.as_context()["center"] or "")
            locked_conversation.program = triage.profile.program or ""
            locked_conversation.course = triage.profile.course or ""
            locked_conversation.entry_year = triage.profile.entry_year
            locked_conversation.triage_completed_at = timezone.now() if triage.completed else None
            context = dict(locked_conversation.context)
            context["triage"] = triage.profile.as_context()
            notice_pending = not context.get("automation_notice_sent")
            context["automation_notice_sent"] = True
            locked_conversation.context = context
            update_fields.extend(
                (
                    "audience_type",
                    "is_uem_student",
                    "center",
                    "program",
                    "course",
                    "entry_year",
                    "triage_completed_at",
                    "context",
                )
            )
            locked_conversation.save(update_fields=tuple(update_fields))
            if triage.completed:
                resumed_initial_question = locked_conversation.triage_initial_question
            if not resumed_initial_question:
                delivery, created = OutboundDelivery.objects.get_or_create(
                    idempotency_key=f"triage:{event_id}:{triage.reason}",
                    defaults={
                        "conversation": locked_conversation,
                        "content": (
                            f"{AUTOMATION_NOTICE}\n\n{triage.response}"
                            if notice_pending
                            else triage.response
                        ),
                        "private": False,
                    },
                )
                if created:
                    transaction.on_commit(lambda: dispatch_delivery(str(delivery.pk)))
                return _finish_event(event_id)

        locked_conversation.save(update_fields=tuple(update_fields))
        pending_question = locked_conversation.pending_question
        clarification_attempts = locked_conversation.clarification_attempts
        rag_context = dict(locked_conversation.context)
        if pending_question:
            rag_context["investigation"] = {
                "original_question": pending_question,
                "current_response": content,
                "attempts_used": clarification_attempts,
                "attempts_remaining": max(
                    0,
                    settings.RAG_MAX_CLARIFICATIONS - clarification_attempts,
                ),
            }
        rag_history = recent_public_history(
            locked_conversation,
            exclude_message_id=inbound_message.pk,
        )
        conversation = locked_conversation

    run_options: dict[str, object] = {
        "current_message": resumed_initial_question or content,
        "history": rag_history,
        "context": rag_context,
        "conversation_id": str(conversation.pk),
        "clarifications_remaining": max(
            0,
            settings.RAG_MAX_CLARIFICATIONS - clarification_attempts,
        ),
    }
    rag_question = pending_question or resumed_initial_question or content
    # Ao estourar o tempo, responde com a falha e encaminha. Repetir a tarefa não
    # adiantaria: a mensagem já está gravada e a nova tentativa seria descartada.
    outcome = (orchestrator or RagOrchestrator()).run(
        rag_question,
        **run_options,
        reraise_timeout=False,
    )
    response_content = format_outcome(outcome.answer, outcome.sources, outcome.related_sources)
    with transaction.atomic():
        locked_conversation = Conversation.objects.select_for_update().get(pk=conversation.pk)
        # Um atendente pode ter assumido a conversa enquanto o RAG executava.
        if not bot_may_respond(locked_conversation.status):
            return _ignore_locked_event(event_id, "human_handoff_active")
        conversation_update_fields = ["updated_at"]
        if outcome.needs_clarification:
            next_attempt = clarification_attempts + 1
            if next_attempt > settings.RAG_MAX_CLARIFICATIONS:
                raise RuntimeError("O pipeline excedeu o limite de esclarecimentos.")
            locked_conversation.pending_question = rag_question
            locked_conversation.clarification_attempts = next_attempt
            locked_conversation.status = ConversationStatus.INVESTIGATING
            conversation_update_fields.extend(
                ("pending_question", "clarification_attempts", "status")
            )
        elif pending_question or locked_conversation.status == ConversationStatus.INVESTIGATING:
            locked_conversation.pending_question = ""
            locked_conversation.clarification_attempts = 0
            locked_conversation.status = ConversationStatus.BOT
            conversation_update_fields.extend(
                ("pending_question", "clarification_attempts", "status")
            )
        if resumed_initial_question:
            locked_conversation.triage_initial_question = ""
            conversation_update_fields.append("triage_initial_question")
        handoff_accepted = outcome.handoff and settings.CHATWOOT_HUMAN_HANDOFF_ENABLED
        if handoff_accepted:
            locked_conversation.status = ConversationStatus.HANDOFF
            locked_conversation.handoff_reason = outcome.handoff_reason or "insufficient_evidence"
            conversation_update_fields.extend(("status", "handoff_reason"))
        if len(conversation_update_fields) > 1:
            locked_conversation.save(update_fields=tuple(conversation_update_fields))
        if handoff_accepted:
            enqueue_chatwoot_sync(
                locked_conversation.pk,
                dispatch=dispatch_sync,
            )
        delivery, created = OutboundDelivery.objects.get_or_create(
            idempotency_key=f"rag:{event_id}:answer",
            defaults={
                "conversation": locked_conversation,
                "content": response_content,
                "private": False,
            },
        )
        if created:
            delivery_id = str(delivery.pk)
            transaction.on_commit(lambda delivery_id=delivery_id: dispatch_delivery(delivery_id))
        if handoff_accepted:
            handoff_note, note_created = OutboundDelivery.objects.get_or_create(
                idempotency_key=f"rag:{event_id}:handoff-note",
                defaults={
                    "conversation": locked_conversation,
                    "content": format_handoff_note(
                        locked_conversation,
                        question=rag_question,
                        outcome=outcome,
                    ),
                    "private": True,
                },
            )
            if note_created:
                note_id = str(handoff_note.pk)
                transaction.on_commit(lambda note_id=note_id: dispatch_delivery(note_id))
        event = WebhookEvent.objects.select_for_update().get(pk=event_id)
        event.status = WebhookStatus.COMPLETED
        event.processed_at = timezone.now()
        event.save(update_fields=("status", "processed_at", "updated_at"))
    return event


def _complete_event(event_id: str) -> WebhookEvent:
    WebhookEvent.objects.filter(pk=event_id).update(
        status=WebhookStatus.COMPLETED,
        processed_at=timezone.now(),
    )
    return WebhookEvent.objects.get(pk=event_id)


def format_outcome(
    answer: str,
    sources: list[dict[str, object]],
    related_sources: list[dict[str, object]] | None = None,
) -> str:
    lines = [answer.strip()]
    if sources:
        lines.extend(("", "Fontes:"))
        for source in sources[:4]:
            pages = (
                str(source.get("page_start"))
                if source.get("page_start") == source.get("page_end")
                else f"{source.get('page_start')}-{source.get('page_end')}"
            )
            reference = (
                f"- {source.get('document_title')} (v{source.get('document_version')}, p. {pages})"
            )
            official_url = source.get("official_url")
            if isinstance(official_url, str) and official_url.strip():
                reference = f"{reference}\n  {official_url.strip()}"
            lines.append(reference)
    if related_sources:
        lines.extend(("", "Documentos relacionados (não confirmam a resposta):"))
        for source in related_sources[:3]:
            title = " ".join(str(source.get("document_title") or "Documento").split())[:160]
            lines.append(f"- {title}")
            url = safe_official_url(source.get("official_url"))
            if url and len(url) <= 800:
                lines.append(f"  {url}")
    return "\n".join(lines)[:4000]


def format_handoff_note(
    conversation: Conversation,
    *,
    question: str,
    outcome: RagOutcome,
) -> str:
    """Monta uma nota privada limitada sem detalhes do modelo ou texto de exceção."""
    reason = _HANDOFF_REASON_LABELS.get(
        outcome.handoff_reason or "",
        "o assistente não pôde responder com segurança",
    )
    audience = (
        conversation.get_audience_type_display()
        if conversation.audience_type
        else {
            True: "Aluno atual",
            False: "Público externo",
            None: "não informado",
        }[conversation.is_uem_student]
    )
    course = conversation.get_course_display() if conversation.course else "não informado"
    normalized_question = " ".join(question.split())[:1000] or "não informada"
    run_id = " ".join(str(outcome.run_id).split())[:80] or "não informado"
    lines = (
        "Encaminhamento automático do assistente",
        f"Motivo: {reason}.",
        f"Pergunta: {normalized_question}",
        "Perfil validado na triagem:",
        f"- Público: {audience}",
        f"- Centro: {conversation.center or 'não informado'}",
        f"- Programa: {conversation.program or 'não informado'}",
        f"- Curso: {course}",
        f"- Ano de ingresso: {conversation.entry_year or 'não informado'}",
        f"Execução RAG: {run_id}",
    )
    return "\n".join(lines)[:4000]


def deliver(delivery_id: str, *, client: ChatwootClient | None = None) -> OutboundDelivery:
    with transaction.atomic():
        delivery = (
            OutboundDelivery.objects.select_for_update()
            .select_related("conversation")
            .get(pk=delivery_id)
        )
        if delivery.status == DeliveryStatus.SENT:
            return delivery
        if delivery.status == DeliveryStatus.SENDING:
            return delivery
        delivery.status = DeliveryStatus.SENDING
        delivery.attempt_count += 1
        delivery.save(update_fields=("status", "attempt_count", "updated_at"))

    outbound = client or ChatwootClient()
    try:
        external_id = outbound.send(delivery)
    finally:
        if client is None:
            outbound.close()
    with transaction.atomic():
        sent = OutboundDelivery.objects.select_for_update().get(pk=delivery_id)
        sent.status = DeliveryStatus.SENT
        sent.external_message_id = external_id
        sent.sent_at = timezone.now()
        sent.last_error_code = ""
        sent.last_error_detail = ""
        sent.save(
            update_fields=(
                "status",
                "external_message_id",
                "sent_at",
                "last_error_code",
                "last_error_detail",
                "updated_at",
            )
        )
        message, _ = Message.objects.get_or_create(
            conversation=sent.conversation,
            external_id=external_id,
            defaults={
                "direction": (
                    MessageDirection.SYSTEM if sent.private else MessageDirection.OUTBOUND
                ),
                "content": sent.content,
                "content_checksum": hashlib.sha256(sent.content.encode()).hexdigest(),
                "metadata": {"delivery_id": str(sent.pk)},
            },
        )
        sent.message = message
        sent.save(update_fields=("message", "updated_at"))
    return sent


def mark_event_failure(event_id: str, exc: Exception) -> None:
    WebhookEvent.objects.filter(pk=event_id).update(
        status=WebhookStatus.FAILED,
        error_code=type(exc).__name__[:80],
        error_detail="Falha no processamento; consulte os logs pelo identificador.",
    )


def mark_delivery_failure(delivery_id: str, exc: Exception, *, retry: bool) -> None:
    OutboundDelivery.objects.filter(pk=delivery_id).update(
        status=DeliveryStatus.RETRY if retry else DeliveryStatus.FAILED,
        last_error_code=type(exc).__name__[:80],
        last_error_detail="Falha de entrega; consulte os logs pelo identificador.",
    )
