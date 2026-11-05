"""Tarefas Celery para índices vetoriais imutáveis."""

from __future__ import annotations

from celery import shared_task

from rag_tcc_django.rag.indexing import build_index, queue_index_build


@shared_task(bind=True, max_retries=0, name="rag_tcc_django.rag.build_index")
def build_embedding_index(
    self,  # type: ignore[no-untyped-def]
    index_id: str,
    activate_on_success: bool = False,
) -> str:
    return str(build_index(index_id, activate_on_success=activate_on_success).pk)


@shared_task(bind=True, max_retries=0, name="rag_tcc_django.rag.queue_active_index")
def build_index_for_active_documents(
    self,  # type: ignore[no-untyped-def]
    activate_on_success: bool = False,
) -> str:
    return str(queue_index_build(activate_on_success=activate_on_success).pk)
