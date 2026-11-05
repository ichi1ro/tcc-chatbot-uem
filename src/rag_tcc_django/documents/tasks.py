"""Tarefas idempotentes relacionadas aos documentos."""

from __future__ import annotations

from celery import shared_task
from django.conf import settings

from rag_tcc_django.documents.services import auto_publish_version, extract_version


@shared_task(
    bind=True,
    autoretry_for=(),
    max_retries=0,
    name="rag_tcc_django.documents.extract_version",
)
def extract_document_version(self, version_id: str) -> str:  # type: ignore[no-untyped-def]
    version = extract_version(version_id)
    if settings.AUTO_PUBLISH_DOCUMENTS and version.status == "extracted":
        auto_publish_version(version_id)
    return str(version.pk)
