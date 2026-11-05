"""Recuperador híbrido filtrado do LangChain apoiado por Django e PostgreSQL."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from threading import current_thread, main_thread

from django.conf import settings
from django.contrib.postgres.search import SearchQuery, SearchRank
from django.db import close_old_connections, connection
from django.db.models import F, Q, QuerySet
from django.db.models.functions import Cast
from django.utils import timezone
from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.retrievers import BaseRetriever
from pgvector.django import CosineDistance, HalfVector, HalfVectorField

from rag_tcc_django.rag.embeddings import get_embeddings
from rag_tcc_django.rag.models import ChildChunk, EmbeddingIndex, IndexStatus
from rag_tcc_django.taxonomy import (
    INSTITUTIONAL_SCOPE_CENTER,
    INSTITUTIONAL_SCOPE_PROGRAM,
    INSTITUTIONAL_SCOPE_UNIVERSITY,
    center_for_program,
    normalize_center,
    normalize_course,
    normalize_institutional_scope,
    normalize_program,
    resolve_institutional_scope,
)


@dataclass(frozen=True, slots=True)
class RetrievalFilters:
    institutional_scope: str = ""
    center: str = ""
    program: str = ""
    course: str = ""
    as_of: date | None = None

    def normalized(self) -> RetrievalFilters:
        program = normalize_program(self.program)
        center = normalize_center(self.center) or center_for_program(program)
        scope = normalize_institutional_scope(self.institutional_scope)
        if not scope:
            if program:
                scope = INSTITUTIONAL_SCOPE_PROGRAM
            else:
                scope = INSTITUTIONAL_SCOPE_CENTER
                center = center or "CTC"
        scope, center, program = resolve_institutional_scope(scope, center, program)
        return RetrievalFilters(
            institutional_scope=scope,
            center=center,
            program=program,
            course=normalize_course(self.course),
            as_of=self.as_of or timezone.localdate(),
        )

    def to_dict(self) -> dict[str, object]:
        normalized = self.normalized()
        return {
            "institutional_scope": normalized.institutional_scope,
            "center": normalized.center,
            "program": normalized.program,
            "course": normalized.course,
            "as_of": normalized.as_of.isoformat() if normalized.as_of else None,
        }


class NoCompatibleActiveIndex(RuntimeError):
    """Indica que o fluxo RAG configurado não pode consultar o índice ativo."""


@dataclass(frozen=True, slots=True)
class RankedCandidate:
    child: ChildChunk
    semantic_rank: int | None
    lexical_rank: int | None
    similarity: float
    lexical_score: float
    hybrid_score: float


def _select_distinct_parent_candidates(
    candidates: Iterable[ChildChunk],
    *,
    limit: int,
) -> list[ChildChunk]:
    """Mantém o filho mais bem classificado de cada pai na ordem dos candidatos."""
    selected: list[ChildChunk] = []
    seen_parents: set[object] = set()
    for child in candidates:
        if child.parent_id in seen_parents:
            continue
        seen_parents.add(child.parent_id)
        selected.append(child)
        if len(selected) >= limit:
            break
    return selected


def fuse_ranked_candidates(
    semantic_candidates: Iterable[ChildChunk],
    lexical_candidates: Iterable[ChildChunk],
    *,
    rrf_k: int,
    semantic_weight: float,
    lexical_weight: float,
) -> list[RankedCandidate]:
    """Funde duas listas ordenadas sem comparar as escalas de pontuação bruta."""
    rows: dict[object, dict[str, object]] = {}
    for rank, child in enumerate(semantic_candidates, start=1):
        distance = float(child.distance)
        rows[child.pk] = {
            "child": child,
            "semantic_rank": rank,
            "lexical_rank": None,
            "similarity": max(-1.0, min(1.0, 1.0 - distance)),
            "lexical_score": 0.0,
            "hybrid_score": semantic_weight / (rrf_k + rank),
        }
    for rank, child in enumerate(lexical_candidates, start=1):
        current = rows.setdefault(
            child.pk,
            {
                "child": child,
                "semantic_rank": None,
                "lexical_rank": None,
                "similarity": 0.0,
                "lexical_score": 0.0,
                "hybrid_score": 0.0,
            },
        )
        current["lexical_rank"] = rank
        current["lexical_score"] = float(child.lexical_score)
        current["hybrid_score"] = float(current["hybrid_score"]) + (
            lexical_weight / (rrf_k + rank)
        )
    fused = [RankedCandidate(**values) for values in rows.values()]  # type: ignore[arg-type]
    return sorted(fused, key=lambda item: (-item.hybrid_score, item.child.source_id))


def _select_distinct_parent_ranked(
    candidates: Iterable[RankedCandidate],
    *,
    limit: int,
) -> list[RankedCandidate]:
    selected: list[RankedCandidate] = []
    seen_parents: set[object] = set()
    for candidate in candidates:
        if candidate.child.parent_id in seen_parents:
            continue
        seen_parents.add(candidate.child.parent_id)
        selected.append(candidate)
        if len(selected) >= limit:
            break
    return selected


class DjangoHybridRetriever(BaseRetriever):
    """Expõe o índice híbrido ativo do Django por meio do contrato do LangChain."""

    embeddings: Embeddings | None = None
    top_k: int | None = None
    max_parents: int | None = None
    filters: RetrievalFilters | None = None

    @staticmethod
    def _active_index() -> EmbeddingIndex | None:
        from rag_tcc_django.rag.indexing import index_configuration

        candidates = EmbeddingIndex.objects.filter(
            is_active=True,
            status=IndexStatus.ACTIVE,
            provider=settings.EMBEDDING_PROVIDER,
            model=settings.EMBEDDING_MODEL,
            dimension=settings.EMBEDDING_DIMENSION,
            version=settings.EMBEDDING_INDEX_VERSION,
        ).prefetch_related("document_versions")
        for candidate in candidates:
            version_ids = [str(version.pk) for version in candidate.document_versions.all()]
            _, expected_fingerprint = index_configuration(version_ids)
            if candidate.config_fingerprint == expected_fingerprint:
                return candidate
        return None

    @staticmethod
    def _filtered_queryset(
        active: EmbeddingIndex,
        filters: RetrievalFilters,
    ) -> QuerySet[ChildChunk]:
        normalized = filters.normalized()
        queryset = ChildChunk.objects.filter(
            index=active,
            parent__document_version__is_active=True,
            parent__document_version__document__is_enabled=True,
        ).select_related("parent__document_version__document")
        if normalized.institutional_scope == INSTITUTIONAL_SCOPE_UNIVERSITY:
            queryset = queryset.filter(
                parent__institutional_scope=INSTITUTIONAL_SCOPE_UNIVERSITY
            )
        elif normalized.institutional_scope == INSTITUTIONAL_SCOPE_CENTER:
            # Sem programa definido, os programas do centro também entram: quem não é
            # aluno (ex-aluno, interessado, público externo) costuma não ter um.
            queryset = queryset.filter(
                Q(parent__institutional_scope=INSTITUTIONAL_SCOPE_UNIVERSITY)
                | Q(parent__center=normalized.center)
            )
        else:
            queryset = queryset.filter(
                Q(parent__institutional_scope=INSTITUTIONAL_SCOPE_UNIVERSITY)
                | Q(
                    parent__institutional_scope=INSTITUTIONAL_SCOPE_CENTER,
                    parent__center=normalized.center,
                )
                | Q(
                    parent__institutional_scope=INSTITUTIONAL_SCOPE_PROGRAM,
                    parent__center=normalized.center,
                    parent__program=normalized.program,
                )
            )
        if normalized.course:
            queryset = queryset.filter(
                Q(parent__course="") | Q(parent__course=normalized.course)
            )
        if normalized.as_of:
            queryset = queryset.filter(
                Q(parent__effective_date__isnull=True)
                | Q(parent__effective_date__lte=normalized.as_of),
                Q(parent__effective_until__isnull=True)
                | Q(parent__effective_until__gte=normalized.as_of),
            )
        return queryset

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: CallbackManagerForRetrieverRun,
    ) -> list[Document]:
        del run_manager
        threaded = current_thread() is not main_thread()
        if threaded:
            close_old_connections()
        try:
            return self._retrieve_documents(query)
        finally:
            # LCEL pode executar o recuperador em outra linha de execução. A conexão
            # criada nessa linha precisa ser encerrada na própria fronteira; o Django
            # não consegue fechá-la a partir da linha principal.
            if threaded and not connection.in_atomic_block:
                connection.close()

    def _retrieve_documents(self, query: str) -> list[Document]:
        active = self._active_index()
        if active is None:
            raise NoCompatibleActiveIndex("no_compatible_active_index")
        client = self.embeddings or get_embeddings()
        vector = client.embed_query(query)
        if len(vector) != settings.EMBEDDING_DIMENSION or not all(
            math.isfinite(value) for value in vector
        ):
            raise ValueError("O embedding da consulta possui dimensão incompatível.")

        limit = max(1, min(self.top_k or settings.RETRIEVAL_TOP_K, 20))
        parent_limit = max(1, min(self.max_parents or settings.RETRIEVAL_MAX_PARENTS, 4))
        result_limit = min(limit, parent_limit)
        candidate_limit = min(
            settings.RETRIEVAL_MAX_CANDIDATES,
            limit * settings.RETRIEVAL_CANDIDATE_FACTOR,
        )
        base = self._filtered_queryset(
            active,
            (self.filters or RetrievalFilters()).normalized(),
        )
        indexed_embedding = Cast(
            "embedding",
            HalfVectorField(dimensions=settings.EMBEDDING_DIMENSION),
        )
        semantic_candidates = list(
            base.annotate(distance=CosineDistance(indexed_embedding, HalfVector(vector)))
            .order_by("distance", "source_id")[:candidate_limit]
        )
        search_query = SearchQuery(
            query,
            config=settings.RETRIEVAL_LEXICAL_CONFIG,
            search_type="websearch",
        )
        lexical_candidates = list(
            base.filter(search_vector=search_query)
            .annotate(
                lexical_score=SearchRank(
                    F("search_vector"),
                    search_query,
                    cover_density=True,
                )
            )
            .order_by("-lexical_score", "source_id")[:candidate_limit]
        )
        fused = fuse_ranked_candidates(
            semantic_candidates,
            lexical_candidates,
            rrf_k=settings.RETRIEVAL_RRF_K,
            semantic_weight=settings.RETRIEVAL_SEMANTIC_WEIGHT,
            lexical_weight=settings.RETRIEVAL_LEXICAL_WEIGHT,
        )
        documents: list[Document] = []
        for candidate in _select_distinct_parent_ranked(fused, limit=result_limit):
            child = candidate.child
            parent = child.parent
            version = parent.document_version
            documents.append(
                Document(
                    id=child.source_id,
                    page_content=parent.text,
                    metadata={
                        "index_id": str(active.pk),
                        "source_id": child.source_id,
                        "parent_source_id": parent.source_id,
                        "document_title": version.document.title,
                        "document_id": str(version.document_id),
                        "document_version": version.version_number,
                        "page_start": child.page_start,
                        "page_end": child.page_end,
                        "matched_passage": child.text,
                        "section": parent.article_or_section,
                        "similarity": candidate.similarity,
                        "semantic_rank": candidate.semantic_rank,
                        "lexical_rank": candidate.lexical_rank,
                        "lexical_score": candidate.lexical_score,
                        "hybrid_score": candidate.hybrid_score,
                        "official_url": version.document.official_url,
                        "institutional_scope": parent.institutional_scope,
                        "center": parent.center,
                        "program": parent.program,
                        "course": parent.course,
                        "publication_date": (
                            parent.publication_date.isoformat()
                            if parent.publication_date
                            else None
                        ),
                        "effective_date": (
                            parent.effective_date.isoformat()
                            if parent.effective_date
                            else None
                        ),
                        "effective_until": (
                            parent.effective_until.isoformat()
                            if parent.effective_until
                            else None
                        ),
                    },
                )
            )
        return documents
