from __future__ import annotations

import hashlib
from datetime import date

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from langchain_core.embeddings import Embeddings
from langchain_core.runnables import RunnableLambda

from rag_tcc_django.channels.models import Conversation, DeliveryStatus, OutboundDelivery
from rag_tcc_django.channels.services import deliver
from rag_tcc_django.documents.models import DocumentVersionStatus
from rag_tcc_django.documents.services import (
    activate_version,
    approve_version,
    extract_version,
    revise_effective_period,
    submit_document,
)
from rag_tcc_django.rag.contracts import (
    EvidenceAssessment,
    GroundedAnswer,
    IntentDecision,
    QueryAnalysis,
)
from rag_tcc_django.rag.embeddings import DeterministicEmbeddings
from rag_tcc_django.rag.indexing import (
    IndexStateError,
    activate_index,
    build_index,
    queue_corpus_publication,
    queue_index_build,
)
from rag_tcc_django.rag.langchain import RagStages
from rag_tcc_django.rag.models import EmbeddingIndex, IndexStatus, QueryRun
from rag_tcc_django.rag.orchestration import RagOrchestrator
from rag_tcc_django.rag.retrieval import DjangoHybridRetriever, RetrievalFilters

pytestmark = [pytest.mark.integration, pytest.mark.django_db(transaction=True)]


def test_postgres_effective_period_revision_locks_only_the_version_row(
    pdf_bytes: bytes,
) -> None:
    original = submit_document(
        title="Vigência PostgreSQL",
        slug="vigencia-postgresql",
        description="",
        authority="CTC/UEM",
        official_url="",
        effective_date=date(2026, 1, 1),
        uploaded_file=SimpleUploadedFile("period.pdf", pdf_bytes),
        checksum_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
        actor=None,
        dispatch=lambda _: None,
    )
    extract_version(str(original.pk))
    original.refresh_from_db()
    assert original.content_source_id is None
    snapshot = EmbeddingIndex.objects.create(
        version="postgres-effective-period-v1",
        provider="fake",
        model="fake-2048",
        dimension=2048,
        metric="cosine",
        config_fingerprint="f" * 64,
        status=IndexStatus.ACTIVE,
        is_active=True,
        document_count=1,
    )
    snapshot.document_versions.set((original,))

    revised = revise_effective_period(
        str(original.pk),
        effective_date=date(2026, 8, 1),
        effective_until=None,
        actor=None,
    )

    original.refresh_from_db()
    assert revised.pk != original.pk
    assert revised.content_source_id == original.pk
    assert revised.original_file.name == original.original_file.name
    assert revised.pages.count() == original.pages.count()
    assert revised.effective_date == date(2026, 8, 1)
    assert original.effective_date == date(2026, 1, 1)


def test_postgres_upload_to_cited_answer_delivery_failure_preservation_and_rollback(
    settings,
    pdf_bytes: bytes,
) -> None:
    settings.EMBEDDING_PROVIDER = "fake"
    settings.EMBEDDING_MODEL = "fake-2048"
    settings.EMBEDDING_DIMENSION = 2048
    settings.EMBEDDING_INDEX_VERSION = "postgres-e2e-v1"
    settings.PARENT_CHUNK_TOKENS = 120
    settings.CHILD_CHUNK_TOKENS = 40
    settings.CHUNK_OVERLAP_TOKENS = 8
    settings.RETRIEVAL_TOP_K = 10
    settings.RETRIEVAL_MAX_PARENTS = 4

    version = submit_document(
        title="Regulamento E2E",
        slug="regulamento-e2e",
        description="",
        authority="CTC/UEM",
        official_url="https://example.edu/regulamento-e2e.pdf",
        program="PCC",
        course="masters",
        publication_date=date(2026, 1, 15),
        effective_date=date(2026, 1, 1),
        effective_until=date(2027, 12, 31),
        uploaded_file=SimpleUploadedFile("e2e.pdf", pdf_bytes),
        checksum_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
        actor=None,
        dispatch=lambda _: None,
    )
    extract_version(str(version.pk))
    approve_version(str(version.pk), actor_label="test")
    active_version = activate_version(str(version.pk), actor_label="test")
    assert active_version.status == DocumentVersionStatus.ACTIVE

    embedding = DeterministicEmbeddings(model="fake-2048", dimension=2048)
    first = queue_index_build(dispatch=lambda *_: None)
    build_index(str(first.pk), embeddings=embedding)
    activate_index(str(first.pk))
    retrieval = DjangoHybridRetriever(
        embeddings=embedding,
        filters=RetrievalFilters(
            program="PCC",
            course="masters",
            as_of=date(2026, 8, 2),
        ),
    ).invoke("qualificação prazos acadêmicos")
    assert retrieval
    assert len({item.metadata["parent_source_id"] for item in retrieval}) == len(retrieval)
    assert retrieval[0].metadata["official_url"] == "https://example.edu/regulamento-e2e.pdf"
    assert retrieval[0].metadata["program"] == "PCC"
    assert retrieval[0].metadata["course"] == "masters"
    assert retrieval[0].metadata["semantic_rank"] is not None
    assert any(item.metadata["lexical_rank"] is not None for item in retrieval)
    assert retrieval[0].metadata["hybrid_score"] > 0
    first.refresh_from_db()
    assert first.lexical_count == first.child_count == first.vector_count
    assert not first.children.filter(search_vector__isnull=True).exists()

    mismatched = DjangoHybridRetriever(
        embeddings=embedding,
        filters=RetrievalFilters(program="PCV", course="masters"),
    ).invoke("qualificação prazos acadêmicos")
    assert mismatched == []
    course_mismatch = DjangoHybridRetriever(
        embeddings=embedding,
        filters=RetrievalFilters(program="PCC", course="doctorate"),
    ).invoke("qualificação prazos acadêmicos")
    assert course_mismatch == []
    expired = DjangoHybridRetriever(
        embeddings=embedding,
        filters=RetrievalFilters(program="PCC", as_of=date(2030, 1, 1)),
    ).invoke("qualificação prazos acadêmicos")
    assert expired == []
    source_id = str(retrieval[0].metadata["source_id"])

    stages = RagStages(
        router=RunnableLambda(lambda _: IntentDecision(route="rag", reason="institucional")),
        analysis=RunnableLambda(
            lambda _: QueryAnalysis(
                normalized_query="qualificação prazos acadêmicos",
                intent="consultar_prazo",
            )
        ),
        assessment=RunnableLambda(
            lambda _: EvidenceAssessment(sufficient=True, reason="fonte direta")
        ),
        answer=RunnableLambda(
            lambda _: GroundedAnswer(
                answer="O regulamento define os prazos acadêmicos.",
                citations=[source_id],
            )
        ),
    )
    outcome = RagOrchestrator(
        stages=stages,
        retriever=DjangoHybridRetriever(embeddings=embedding),
    ).run(
        "Quais são os prazos de qualificação?",
        context={
            "triage": {
                "center": "CTC",
                "program": "PCC",
                "course": "masters",
                "complete": True,
            }
        },
    )
    assert not outcome.handoff
    assert outcome.citations == [source_id]
    assert outcome.sources[0]["official_url"] == "https://example.edu/regulamento-e2e.pdf"
    persisted_run = QueryRun.objects.get(pk=outcome.run_id)
    assert persisted_run.retrieval[0]["semantic_rank"] is not None
    assert "lexical_rank" in persisted_run.retrieval[0]
    assert persisted_run.retrieval[0]["hybrid_score"] > 0
    assert persisted_run.retrieval[0]["program"] == "PCC"

    conversation = Conversation.objects.create(
        account_id="1",
        inbox_id="2",
        external_id="e2e-42",
    )
    delivery_record = OutboundDelivery.objects.create(
        conversation=conversation,
        idempotency_key="e2e-delivery",
        content=outcome.answer,
    )

    class FakeChatwoot:
        def send(self, delivery):  # type: ignore[no-untyped-def]
            return "e2e-message-1"

    sent = deliver(str(delivery_record.pk), client=FakeChatwoot())  # type: ignore[arg-type]
    assert sent.status == DeliveryStatus.SENT

    candidate = queue_index_build(dispatch=lambda *_: None)

    class WrongDimension(Embeddings):
        provider = "fake"
        model = "bad"
        dimension = 2048

        def embed_documents(self, texts):  # type: ignore[no-untyped-def]
            return [[0.0] for _ in texts]

        def embed_query(self, text):  # type: ignore[no-untyped-def]
            return [0.0]

    with pytest.raises(IndexStateError):
        build_index(str(candidate.pk), embeddings=WrongDimension())
    first.refresh_from_db()
    candidate.refresh_from_db()
    assert first.is_active
    assert candidate.status == IndexStatus.FAILED

    second = queue_index_build(dispatch=lambda *_: None)
    build_index(str(second.pk), embeddings=embedding)
    activate_index(str(second.pk))
    activate_index(str(first.pk))
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.is_active
    assert not second.is_active

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexdef FROM pg_indexes WHERE indexname = 'rag_child_embedding_hnsw'"
        )
        definition = cursor.fetchone()
        cursor.execute(
            "SELECT indexdef FROM pg_indexes WHERE indexname = 'rag_child_search_vector_gin'"
        )
        lexical_definition = cursor.fetchone()
        cursor.execute(
            "SELECT count(*) FROM pg_stat_activity "
            "WHERE datname = current_database() "
            "AND backend_type = 'client backend' "
            "AND pid <> pg_backend_pid()"
        )
        leaked_connections = cursor.fetchone()
    assert definition is not None
    assert "USING hnsw" in definition[0]
    assert lexical_definition is not None
    assert "USING gin" in lexical_definition[0]
    assert leaked_connections == (0,)


def test_postgres_guided_publication_swaps_version_and_index_together(
    settings,
    pdf_bytes: bytes,
) -> None:
    settings.EMBEDDING_PROVIDER = "fake"
    settings.EMBEDDING_MODEL = "fake-2048"
    settings.EMBEDDING_DIMENSION = 2048
    settings.EMBEDDING_INDEX_VERSION = "postgres-guided-v1"

    current = submit_document(
        title="Documento atual",
        slug="documento-atual-guided",
        description="",
        authority="CTC/UEM",
        official_url="",
        effective_date=None,
        uploaded_file=SimpleUploadedFile("current.pdf", pdf_bytes),
        checksum_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
        actor=None,
        dispatch=lambda _: None,
    )
    extract_version(str(current.pk))
    approve_version(str(current.pk), actor_label="test")
    activate_version(str(current.pk), actor_label="test")
    embedding = DeterministicEmbeddings(model="fake-2048", dimension=2048)
    previous_index = queue_index_build(dispatch=lambda *_: None)
    build_index(str(previous_index.pk), embeddings=embedding)
    activate_index(str(previous_index.pk))

    target_bytes = pdf_bytes + b"\n% guided target"
    target = submit_document(
        title="Documento novo",
        slug="documento-novo-guided",
        description="",
        authority="CTC/UEM",
        official_url="",
        effective_date=None,
        uploaded_file=SimpleUploadedFile("target.pdf", target_bytes),
        checksum_sha256=hashlib.sha256(target_bytes).hexdigest(),
        actor=None,
        dispatch=lambda _: None,
    )
    extract_version(str(target.pk))
    candidate = queue_corpus_publication(
        str(target.pk),
        actor_label="test:postgres-curator",
        dispatch=lambda _: None,
    )
    target.refresh_from_db()
    previous_index.refresh_from_db()
    assert target.status == DocumentVersionStatus.APPROVED
    assert not target.is_active
    assert previous_index.is_active

    published = build_index(str(candidate.pk), embeddings=embedding)
    target.refresh_from_db()
    previous_index.refresh_from_db()
    assert target.status == DocumentVersionStatus.ACTIVE
    assert target.is_active
    assert published.status == IndexStatus.ACTIVE
    assert published.is_active
    assert previous_index.status == IndexStatus.RETIRED
    assert not previous_index.is_active
