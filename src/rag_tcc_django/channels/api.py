"""Rota do webhook do Chatwoot implementada com Django Ninja."""

from __future__ import annotations

from django.conf import settings
from ninja import Router, Schema, Status

from rag_tcc_django.channels.services import register_event
from rag_tcc_django.channels.webhooks import (
    DELIVERY_HEADER,
    SIGNATURE_HEADER,
    TIMESTAMP_HEADER,
    WebhookError,
    idempotency_key,
    parse_and_minimize,
    verify_webhook,
)

router = Router(tags=["chatwoot"])


class WebhookResponse(Schema):
    status: str
    event_id: str | None = None
    code: str | None = None


@router.post(
    "/webhooks/chatwoot",
    response={
        202: WebhookResponse,
        400: WebhookResponse,
        401: WebhookResponse,
        413: WebhookResponse,
        415: WebhookResponse,
        503: WebhookResponse,
    },
)
def chatwoot_webhook(request):  # type: ignore[no-untyped-def]
    if not settings.CHATWOOT_WEBHOOK_SECRET:
        return Status(503, {"status": "error", "code": "chatwoot_not_configured"})
    if not (request.content_type or "").startswith("application/json"):
        return Status(415, {"status": "error", "code": "unsupported_media_type"})
    raw_body = request.body
    try:
        verified = verify_webhook(
            raw_body=raw_body,
            secret=settings.CHATWOOT_WEBHOOK_SECRET,
            signature=request.headers.get(SIGNATURE_HEADER),
            timestamp=request.headers.get(TIMESTAMP_HEADER),
            delivery_id=request.headers.get(DELIVERY_HEADER),
            replay_window_seconds=settings.CHATWOOT_REPLAY_WINDOW_SECONDS,
            max_body_bytes=settings.CHATWOOT_WEBHOOK_MAX_BYTES,
        )
        payload = parse_and_minimize(raw_body)
    except WebhookError as exc:
        return Status(exc.status_code, {"status": "error", "code": exc.code})
    event, created = register_event(
        idempotency_key=idempotency_key(verified, payload),
        delivery_id=verified.delivery_id,
        raw_checksum=verified.raw_checksum,
        payload=payload,
    )
    return Status(
        202,
        {
            "status": "accepted" if created else "duplicate",
            "event_id": str(event.pk),
        },
    )
