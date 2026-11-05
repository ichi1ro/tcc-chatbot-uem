"""Autenticação e minimização da entrada do webhook do Chatwoot."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

SIGNATURE_HEADER = "X-Chatwoot-Signature"
TIMESTAMP_HEADER = "X-Chatwoot-Timestamp"
DELIVERY_HEADER = "X-Chatwoot-Delivery"
_SIGNATURE = re.compile(r"sha256=[0-9a-f]{64}\Z")
_DELIVERY = re.compile(r"[A-Za-z0-9._:-]{1,256}\Z")


class WebhookError(ValueError):
    status_code = 400
    code = "invalid_webhook"


class WebhookAuthenticationError(WebhookError):
    status_code = 401
    code = "invalid_webhook_authentication"


class WebhookPayloadError(WebhookError):
    code = "invalid_webhook_payload"


class WebhookTooLargeError(WebhookError):
    status_code = 413
    code = "webhook_payload_too_large"


@dataclass(frozen=True, slots=True)
class VerifiedWebhook:
    timestamp: int
    delivery_id: str
    raw_checksum: str


def verify_webhook(
    *,
    raw_body: bytes,
    secret: str,
    signature: str | None,
    timestamp: str | None,
    delivery_id: str | None,
    replay_window_seconds: int,
    max_body_bytes: int,
    now: datetime | None = None,
) -> VerifiedWebhook:
    if not secret:
        raise WebhookAuthenticationError
    if len(raw_body) > max_body_bytes:
        raise WebhookTooLargeError
    if not timestamp or not timestamp.isascii() or not timestamp.isdecimal():
        raise WebhookAuthenticationError
    signed_at = int(timestamp)
    current = int((now or datetime.now(UTC)).timestamp())
    if abs(current - signed_at) > replay_window_seconds:
        raise WebhookAuthenticationError
    expected = (
        "sha256="
        + hmac.new(
            secret.encode(),
            timestamp.encode("ascii") + b"." + raw_body,
            hashlib.sha256,
        ).hexdigest()
    )
    supplied = signature or ""
    if not _SIGNATURE.fullmatch(supplied) or not hmac.compare_digest(supplied, expected):
        raise WebhookAuthenticationError
    normalized_delivery = (delivery_id or "").strip()
    if normalized_delivery and not _DELIVERY.fullmatch(normalized_delivery):
        raise WebhookPayloadError
    checksum = hashlib.sha256(raw_body).hexdigest()
    return VerifiedWebhook(
        timestamp=signed_at,
        delivery_id=normalized_delivery,
        raw_checksum=checksum,
    )


def parse_and_minimize(raw_body: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WebhookPayloadError from exc
    if not isinstance(payload, dict):
        raise WebhookPayloadError
    conversation = payload.get("conversation")
    conversation = conversation if isinstance(conversation, dict) else payload
    account = payload.get("account")
    nested_account = conversation.get("account")
    account = (
        account
        if isinstance(account, dict)
        else nested_account
        if isinstance(nested_account, dict)
        else {}
    )
    inbox = payload.get("inbox")
    nested_inbox = conversation.get("inbox")
    inbox = (
        inbox if isinstance(inbox, dict) else nested_inbox if isinstance(nested_inbox, dict) else {}
    )
    sender = payload.get("sender") if isinstance(payload.get("sender"), dict) else {}
    meta = conversation.get("meta")
    meta = meta if isinstance(meta, dict) else {}
    contact_sender = meta.get("sender")
    contact_sender = contact_sender if isinstance(contact_sender, dict) else {}
    sender_type = _text(sender.get("type"), 40).casefold()
    sender_id = _identifier(sender.get("id"))
    contact_id = _identifier(contact_sender.get("id")) or sender_id
    if not sender_type and sender_id and sender_id == contact_id:
        sender_type = _text(contact_sender.get("type"), 40).casefold()
    agent_bot = payload.get("agent_bot")
    agent_bot = agent_bot if isinstance(agent_bot, dict) else {}
    content_attributes = (
        payload.get("content_attributes")
        if isinstance(payload.get("content_attributes"), dict)
        else {}
    )
    identifiers = {
        "event": _text(payload.get("event"), 80),
        "account_id": _identifier(account.get("id")),
        "inbox_id": _identifier(inbox.get("id") or conversation.get("inbox_id")),
        "conversation_id": _identifier(conversation.get("id")),
        "message_id": _identifier(payload.get("id")),
        "contact_id": contact_id,
        "sender_type": sender_type,
        "message_type": _text(payload.get("message_type"), 40).casefold(),
        "content_type": _text(payload.get("content_type"), 40).casefold(),
        "content": _text(payload.get("content"), 4000),
        "private": bool(payload.get("private", False)),
        "agent_bot_id": _identifier(payload.get("agent_bot_id") or agent_bot.get("id")),
        "outbound_correlation_id": _text(
            content_attributes.get("rag_tcc_delivery_id"),
            256,
        ),
        "conversation_status": _text(conversation.get("status"), 40).casefold(),
        "labels": _labels(conversation.get("labels")),
        "label_change": _label_change(payload.get("changed_attributes")),
    }
    if not identifiers["event"]:
        raise WebhookPayloadError
    return identifiers


def idempotency_key(verified: VerifiedWebhook, payload: dict[str, Any]) -> str:
    if verified.delivery_id:
        return f"delivery:{verified.delivery_id}"
    message_id = payload.get("message_id") or "none"
    event = payload.get("event") or "event"
    return f"payload:{event}:{message_id}:{verified.raw_checksum}"


def _identifier(value: object) -> str:
    if isinstance(value, int | str):
        normalized = str(value).strip()
        return normalized[:160]
    return ""


def _text(value: object, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _labels(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    labels: list[str] = []
    for item in value[:50]:
        label = _text(item, 100)
        if label and label not in labels:
            labels.append(label)
    return labels


def _label_change(value: object) -> dict[str, list[str]] | None:
    """Extrai a alteração de etiquetas de `changed_attributes` do `conversation_updated`."""
    if not isinstance(value, list):
        return None
    for item in value:
        change = item.get("label_list") if isinstance(item, dict) else None
        if isinstance(change, dict):
            return {
                "previous": _labels(change.get("previous_value")),
                "current": _labels(change.get("current_value")),
            }
    return None
