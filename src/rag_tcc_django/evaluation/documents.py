"""Documentos publicados selecionáveis como gabarito da recuperação."""

from django.db.models import Q
from django.utils import timezone

from rag_tcc_django.documents.models import Document
from rag_tcc_django.rag.models import ChildChunk


def available_documents():
    today = timezone.localdate()
    chunks = ChildChunk.objects.filter(
        index__is_active=True,
        parent__document_version__is_active=True,
        parent__document_version__document__is_enabled=True,
    ).filter(
        Q(parent__effective_date__isnull=True) | Q(parent__effective_date__lte=today),
        Q(parent__effective_until__isnull=True) | Q(parent__effective_until__gte=today),
    )
    return Document.objects.filter(
        pk__in=chunks.values("parent__document_version__document_id"),
    ).order_by("title", "pk")


def document_evidence(retrieval, citations):
    """Deduplica documentos sem premiar vários trechos da mesma fonte."""
    source_ids = [row.get("source_id") for row in retrieval if row.get("source_id")]
    mapping = dict(
        ChildChunk.objects.filter(source_id__in=source_ids).values_list(
            "source_id",
            "parent__document_version__document_id",
        )
    )
    retrieved, cited = [], []
    for row in retrieval:
        source_id = row.get("source_id")
        document_id = row.get("document_id") or mapping.get(source_id)
        # Um identificador desconhecido continua contando como resultado irrelevante.
        key = str(document_id) if document_id else f"unknown:{source_id}"
        if key not in retrieved:
            retrieved.append(key)
        if source_id in citations and key not in cited:
            cited.append(key)
    return retrieved, cited
