"""Invólucros limitados do Celery para as máquinas de estado dos canais."""

from __future__ import annotations

from celery import shared_task
from django.conf import settings

from rag_tcc_django.channels.client import TemporaryChatwootError
from rag_tcc_django.channels.services import (
    deliver,
    mark_delivery_failure,
    mark_event_failure,
    process_event,
)
from rag_tcc_django.channels.synchronization import (
    mark_chatwoot_sync_failure,
    synchronize_conversation,
)


@shared_task(bind=True, max_retries=2, name="rag_tcc_django.channels.process_event")
def process_chatwoot_event(self, event_id: str) -> str:  # type: ignore[no-untyped-def]
    try:
        return str(process_event(event_id).pk)
    except Exception as exc:
        mark_event_failure(event_id, exc)
        if self.request.retries < settings.CELERY_TASK_MAX_RETRIES:
            raise self.retry(exc=exc, countdown=2**self.request.retries) from exc
        raise


@shared_task(bind=True, max_retries=2, name="rag_tcc_django.channels.send_delivery")
def send_chatwoot_delivery(self, delivery_id: str) -> str:  # type: ignore[no-untyped-def]
    try:
        return str(deliver(delivery_id).pk)
    except Exception as exc:
        retry = isinstance(exc, TemporaryChatwootError) and (
            self.request.retries < settings.CELERY_TASK_MAX_RETRIES
        )
        mark_delivery_failure(delivery_id, exc, retry=retry)
        if retry:
            raise self.retry(exc=exc, countdown=2**self.request.retries) from exc
        raise


@shared_task(bind=True, max_retries=2, name="rag_tcc_django.channels.sync_conversation")
def synchronize_chatwoot_conversation(  # type: ignore[no-untyped-def]
    self,
    conversation_id: str,
) -> str:
    try:
        return str(synchronize_conversation(conversation_id).pk)
    except Exception as exc:
        retry = isinstance(exc, TemporaryChatwootError) and (
            self.request.retries < settings.CELERY_TASK_MAX_RETRIES
        )
        mark_chatwoot_sync_failure(conversation_id, exc)
        if retry:
            raise self.retry(exc=exc, countdown=2**self.request.retries) from exc
        raise
