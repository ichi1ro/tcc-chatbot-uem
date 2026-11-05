from __future__ import annotations

import hashlib
from datetime import date
from uuid import uuid4

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from langchain_core.embeddings import Embeddings

from rag_tcc_django.documents.models import (
    Document,
    DocumentPage,
    DocumentVersion,
    DocumentVersionStatus,
)
from rag_tcc_django.documents.services import activate_version, revise_effective_period
from rag_tcc_django.rag import indexing as indexing_module
from rag_tcc_django.rag.chunking import PageInput, chunk_pages
from rag_tcc_django.rag.embeddings import DeterministicEmbeddings
from rag_tcc_django.rag.indexing import (
    IndexStateError,
    activate_index,
    build_index,
    index_configuration,
    queue_corpus_publication,
    queue_index_build,
    reset_failed_index,
    validate_index_integrity,
)
from rag_tcc_django.rag.models import (
    ChildChunk,
    EmbeddingIndex,
    IndexStatus,
    ParentChunk,
)
from rag_tcc_django.rag.retrieval import (
    DjangoHybridRetriever,
    NoCompatibleActiveIndex,
    RetrievalFilters,
    _select_distinct_parent_candidates,
    fuse_ranked_candidates,
)


def test_chunking_is_deterministic_and_bounded() -> None:
    pages = (
        PageInput(1, "Art. 1 " + "matrícula prazo documento " * 20),
        PageInput(2, "Seção II " + "qualificação banca defesa " * 20),
    )
    first = chunk_pages(pages, parent_tokens=40, child_tokens=12, overlap_tokens=3)
    second = chunk_pages(pages, parent_tokens=40, child_tokens=12, overlap_tokens=3)
    assert first == second
    assert first
    assert all(parent.token_count <= 40 for parent in first)
    assert all(child.token_count <= 12 for parent in first for child in parent.children)
    assert all(child.overlap_tokens in {0, 3} for parent in first for child in parent.children)


def test_retrieval_candidate_selection_keeps_best_child_per_parent() -> None:
    first_parent = uuid4()
    second_parent = uuid4()
    candidates = [
        ChildChunk(parent_id=first_parent, source_id="parent0:child0"),
        ChildChunk(parent_id=first_parent, source_id="parent0:child1"),
        ChildChunk(parent_id=second_parent, source_id="parent1:child0"),
    ]

    selected = _select_distinct_parent_candidates(candidates, limit=2)

    assert [child.source_id for child in selected] == [
        "parent0:child0",
        "parent1:child0",
    ]


def test_rrf_fuses_rankings_without_comparing_raw_scores() -> None:
    first = ChildChunk(id=uuid4(), parent_id=uuid4(), source_id="a")
    second = ChildChunk(id=uuid4(), parent_id=uuid4(), source_id="b")
    third = ChildChunk(id=uuid4(), parent_id=uuid4(), source_id="c")
    first.distance = 0.05
    second.distance = 0.20
    second.lexical_score = 0.4
    third.lexical_score = 99.0

    fused = fuse_ranked_candidates(
        [first, second],
        [second, third],
        rrf_k=60,
        semantic_weight=1.0,
        lexical_weight=1.0,
    )

    assert [item.child.source_id for item in fused] == ["b", "a", "c"]
    assert fused[0].semantic_rank == 2
    assert fused[0].lexical_rank == 1
    assert fused[0].hybrid_score == pytest.approx(1 / 62 + 1 / 61)
    assert fused[2].similarity == 0.0


@pytest.fixture
def active_version(db) -> DocumentVersion:  # type: ignore[no-untyped-def]
    document = Document.objects.create(title="Regulamento", slug="regulamento-index")
    content = b"%PDF-index"
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        original_file=SimpleUploadedFile("index.pdf", content),
        original_filename="index.pdf",
        checksum_sha256=hashlib.sha256(content).hexdigest(),
        file_size=len(content),
        status=DocumentVersionStatus.ACTIVE,
        is_active=True,
        page_count=1,
        useful_page_count=1,
    )
    DocumentPage.objects.create(
        version=version,
        page_number=1,
        text="Art. 1 O prazo de qualificação é definido pelo regulamento do programa. " * 5,
        character_count=350,
        word_count=60,
        useful=True,
        diagnostic="useful_text",
    )
    return version


@pytest.mark.django_db
def test_immutable_index_build_activation_and_rollback(
    settings,
    active_version: DocumentVersion,
    django_capture_on_commit_callbacks,
) -> None:
    settings.EMBEDDING_PROVIDER = "fake"
    settings.EMBEDDING_MODEL = "fake-2048"
    settings.EMBEDDING_DIMENSION = 2048
    settings.EMBEDDING_INDEX_VERSION = "test-v1"
    dispatched: list[tuple[str, bool]] = []
    with django_capture_on_commit_callbacks(execute=True):
        first = queue_index_build(
            dispatch=lambda index_id, activate: dispatched.append((index_id, activate))
        )
    assert dispatched == [(str(first.pk), False)]
    client = DeterministicEmbeddings(model="fake-2048", dimension=2048)
    built = build_index(str(first.pk), embeddings=client)
    assert built.status == IndexStatus.READY
    assert built.parent_count > 0
    assert built.child_count == built.vector_count > 0
    activate_index(str(first.pk))

    with django_capture_on_commit_callbacks(execute=True):
        second = queue_index_build(dispatch=lambda *_: None)
    build_index(str(second.pk), embeddings=client)
    activate_index(str(second.pk))
    first.refresh_from_db()
    assert first.status == IndexStatus.RETIRED
    activate_index(str(first.pk))
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.is_active
    assert not second.is_active


@pytest.mark.django_db
def test_build_copies_metadata_and_fingerprint_invalidates_stale_snapshot(
    settings,
    active_version: DocumentVersion,
) -> None:
    client = _configure_fake_embeddings(settings)
    document = active_version.document
    document.institutional_scope = "program"
    document.center = "CTC"
    document.program = "PCC"
    document.course = "masters"
    document.publication_date = date(2026, 2, 20)
    document.save(
        update_fields=(
            "institutional_scope",
            "center",
            "program",
            "course",
            "publication_date",
            "updated_at",
        )
    )
    active_version.effective_date = date(2026, 3, 1)
    active_version.effective_until = date(2028, 2, 29)
    active_version.save(update_fields=("effective_date", "effective_until", "updated_at"))
    configuration, original_fingerprint = index_configuration([str(active_version.pk)])

    index = queue_index_build(dispatch=lambda *_: None)
    built = build_index(str(index.pk), embeddings=client)
    parent = built.parents.get()

    assert built.lexical_count == built.child_count == built.vector_count
    assert parent.institutional_scope == "program"
    assert parent.center == "CTC"
    assert parent.program == "PCC"
    assert parent.course == "masters"
    assert parent.publication_date == date(2026, 2, 20)
    assert parent.effective_date == date(2026, 3, 1)
    assert parent.effective_until == date(2028, 2, 29)
    assert configuration["document_metadata"][0]["document__program"] == "PCC"  # type: ignore[index]
    assert configuration["document_metadata"][0]["document__center"] == "CTC"  # type: ignore[index]

    activate_index(str(index.pk))
    document.program = "PCV"
    document.save(update_fields=("program", "updated_at"))
    _, changed_fingerprint = index_configuration([str(active_version.pk)])
    assert changed_fingerprint != original_fingerprint

    with pytest.raises(NoCompatibleActiveIndex):
        DjangoHybridRetriever(
            embeddings=client,
            filters=RetrievalFilters(program="PCC", course="masters"),
        ).invoke("prazo de qualificação")


@pytest.mark.django_db
def test_hierarchical_filter_includes_ancestors_and_excludes_siblings(
    active_version: DocumentVersion,
) -> None:
    index = EmbeddingIndex.objects.create(
        version="scope-test-v1",
        provider="fake",
        model="fake-2048",
        dimension=2048,
        metric="cosine",
        config_fingerprint="s" * 64,
        status=IndexStatus.READY,
    )
    scopes = (
        ("uem", "university", "", ""),
        ("ctc", "center", "CTC", ""),
        ("cce", "center", "CCE", ""),
        ("pcc", "program", "CTC", "PCC"),
        ("pcv", "program", "CTC", "PCV"),
    )
    for position, (marker, scope, center, program) in enumerate(scopes):
        parent = ParentChunk.objects.create(
            index=index,
            document_version=active_version,
            position=position,
            text=f"Texto {marker}",
            token_count=2,
            article_or_section="",
            page_start=1,
            page_end=1,
            source_id=f"{marker}:parent",
            institutional_scope=scope,
            center=center,
            program=program,
        )
        ChildChunk.objects.create(
            index=index,
            parent=parent,
            position=0,
            text=f"Texto {marker}",
            token_count=2,
            page_start=1,
            page_end=1,
            source_id=f"{marker}:child",
            embedding=[0.0] * 2048,
        )

    program_rows = DjangoHybridRetriever._filtered_queryset(
        index,
        RetrievalFilters(program="PCC"),
    )
    assert set(program_rows.values_list("source_id", flat=True)) == {
        "uem:child",
        "ctc:child",
        "pcc:child",
    }

    center_rows = DjangoHybridRetriever._filtered_queryset(
        index,
        RetrievalFilters(institutional_scope="center", center="CCE"),
    )
    assert set(center_rows.values_list("source_id", flat=True)) == {
        "uem:child",
        "cce:child",
    }

    # Sem programa definido, a busca no centro inclui os programas dele.
    ctc_rows = DjangoHybridRetriever._filtered_queryset(
        index,
        RetrievalFilters(institutional_scope="center", center="CTC"),
    )
    assert set(ctc_rows.values_list("source_id", flat=True)) == {
        "uem:child",
        "ctc:child",
        "pcc:child",
        "pcv:child",
    }

    university_rows = DjangoHybridRetriever._filtered_queryset(
        index,
        RetrievalFilters(institutional_scope="university"),
    )
    assert list(university_rows.values_list("source_id", flat=True)) == ["uem:child"]


@pytest.mark.django_db
def test_failed_candidate_preserves_active_index(
    settings,
    active_version: DocumentVersion,
    django_capture_on_commit_callbacks,
) -> None:
    settings.EMBEDDING_PROVIDER = "fake"
    settings.EMBEDDING_MODEL = "fake-2048"
    settings.EMBEDDING_DIMENSION = 2048
    settings.EMBEDDING_INDEX_VERSION = "test-v1"
    with django_capture_on_commit_callbacks(execute=True):
        active = queue_index_build(dispatch=lambda *_: None)
    build_index(
        str(active.pk),
        embeddings=DeterministicEmbeddings(model="fake-2048", dimension=2048),
    )
    activate_index(str(active.pk))
    with django_capture_on_commit_callbacks(execute=True):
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
    candidate.refresh_from_db()
    active.refresh_from_db()
    assert candidate.status == IndexStatus.FAILED
    assert active.status == IndexStatus.ACTIVE
    assert active.is_active


@pytest.mark.django_db
def test_retrieval_without_compatible_index_is_typed(settings) -> None:
    settings.EMBEDDING_PROVIDER = "fake"
    settings.EMBEDDING_MODEL = "fake-2048"
    settings.EMBEDDING_DIMENSION = 2048
    settings.EMBEDDING_INDEX_VERSION = "missing"
    with pytest.raises(NoCompatibleActiveIndex):
        DjangoHybridRetriever(
            embeddings=DeterministicEmbeddings(model="fake-2048", dimension=2048)
        ).invoke("qualificação")


@pytest.mark.django_db
def test_retrieval_rejects_index_from_another_pipeline_fingerprint(settings) -> None:
    settings.EMBEDDING_PROVIDER = "fake"
    settings.EMBEDDING_MODEL = "fake-2048"
    settings.EMBEDDING_DIMENSION = 2048
    settings.EMBEDDING_INDEX_VERSION = "pipeline-contract-v1"
    EmbeddingIndex.objects.create(
        version=settings.EMBEDDING_INDEX_VERSION,
        provider=settings.EMBEDDING_PROVIDER,
        model=settings.EMBEDDING_MODEL,
        dimension=settings.EMBEDDING_DIMENSION,
        metric="cosine",
        config_fingerprint="f" * 64,
        status=IndexStatus.ACTIVE,
        is_active=True,
    )

    with pytest.raises(NoCompatibleActiveIndex):
        DjangoHybridRetriever(
            embeddings=DeterministicEmbeddings(model="fake-2048", dimension=2048)
        ).invoke("qualificação")


def _configure_fake_embeddings(settings) -> DeterministicEmbeddings:  # type: ignore[no-untyped-def]
    settings.EMBEDDING_PROVIDER = "fake"
    settings.EMBEDDING_MODEL = "fake-2048"
    settings.EMBEDDING_DIMENSION = 2048
    settings.EMBEDDING_INDEX_VERSION = "guided-test-v1"
    return DeterministicEmbeddings(model="fake-2048", dimension=2048)


def _extracted_version(*, title: str, slug: str, marker: str) -> DocumentVersion:
    document = Document.objects.create(title=title, slug=slug)
    content = f"%PDF-{marker}".encode()
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        original_file=SimpleUploadedFile(f"{slug}.pdf", content),
        original_filename=f"{slug}.pdf",
        checksum_sha256=hashlib.sha256(content).hexdigest(),
        file_size=len(content),
        status=DocumentVersionStatus.EXTRACTED,
        page_count=1,
        useful_page_count=1,
    )
    DocumentPage.objects.create(
        version=version,
        page_number=1,
        text=f"Art. 1 Texto útil para publicação do documento {title}. " * 8,
        character_count=400,
        word_count=70,
        useful=True,
        diagnostic="useful_text",
    )
    return version


def _active_index(
    settings,  # type: ignore[no-untyped-def]
    active_version: DocumentVersion,
    client: DeterministicEmbeddings,
) -> EmbeddingIndex:
    _configure_fake_embeddings(settings)
    index = queue_index_build(dispatch=lambda *_: None)
    build_index(str(index.pk), embeddings=client)
    return activate_index(str(index.pk))


@pytest.mark.django_db
def test_guided_publication_activates_version_and_index_atomically(
    settings,
    active_version: DocumentVersion,
    django_capture_on_commit_callbacks,
) -> None:
    client = _configure_fake_embeddings(settings)
    previous_index = _active_index(settings, active_version, client)
    target = _extracted_version(
        title="Resolução nova",
        slug="resolucao-nova",
        marker="guided-success",
    )
    dispatched: list[str] = []

    with django_capture_on_commit_callbacks(execute=True):
        candidate = queue_corpus_publication(
            str(target.pk),
            actor_label="test:curator",
            dispatch=dispatched.append,
        )
    target.refresh_from_db()
    assert target.status == DocumentVersionStatus.APPROVED
    assert not target.is_active
    assert previous_index.is_active
    assert dispatched == [str(candidate.pk)]

    published = build_index(str(candidate.pk), embeddings=client)
    target.refresh_from_db()
    previous_index.refresh_from_db()
    assert published.status == IndexStatus.ACTIVE
    assert published.is_active
    assert not published.activation_requested
    assert target.status == DocumentVersionStatus.ACTIVE
    assert target.is_active
    assert previous_index.status == IndexStatus.RETIRED
    assert set(published.document_versions.values_list("pk", flat=True)) == {
        active_version.pk,
        target.pk,
    }
    operations = list(target.status_events.values_list("details__operation", flat=True))
    assert "publication_requested" in operations
    assert "publication_activated" in operations


@pytest.mark.django_db
def test_effective_period_revision_reuses_content_and_preserves_active_index(
    settings,
    active_version: DocumentVersion,
) -> None:
    client = _configure_fake_embeddings(settings)
    previous_index = _active_index(settings, active_version, client)
    previous_fingerprint = previous_index.config_fingerprint
    original_file_name = active_version.original_file.name
    original_checksum = active_version.checksum_sha256
    original_page_text = active_version.pages.get().text

    revised = revise_effective_period(
        str(active_version.pk),
        effective_date=date(2026, 8, 1),
        effective_until=None,
        actor=None,
    )

    active_version.refresh_from_db()
    previous_index.refresh_from_db()
    assert revised.pk != active_version.pk
    assert revised.version_number == active_version.version_number + 1
    assert revised.content_source_id == active_version.pk
    assert revised.original_file.name == original_file_name
    assert revised.checksum_sha256 == original_checksum
    assert revised.pages.get().text == original_page_text
    assert revised.effective_date == date(2026, 8, 1)
    assert active_version.effective_date is None
    assert previous_index.is_active
    assert previous_index.config_fingerprint == previous_fingerprint
    _, still_compatible = index_configuration([str(active_version.pk)])
    assert still_compatible == previous_fingerprint

    candidate = queue_corpus_publication(
        str(revised.pk),
        actor_label="test:effective-period",
        dispatch=lambda _: None,
    )
    published = build_index(str(candidate.pk), embeddings=client)

    active_version.refresh_from_db()
    revised.refresh_from_db()
    previous_index.refresh_from_db()
    assert published.status == IndexStatus.ACTIVE
    assert revised.status == DocumentVersionStatus.ACTIVE
    assert revised.is_active
    assert active_version.status == DocumentVersionStatus.RETIRED
    assert not previous_index.is_active
    assert published.parents.get(document_version=revised).effective_date == date(2026, 8, 1)


@pytest.mark.django_db
def test_guided_publication_failure_preserves_previous_corpus_and_can_retry(
    settings,
    active_version: DocumentVersion,
) -> None:
    client = _configure_fake_embeddings(settings)
    previous_index = _active_index(settings, active_version, client)
    target = _extracted_version(
        title="Resolução com falha",
        slug="resolucao-falha",
        marker="guided-failure",
    )
    candidate = queue_corpus_publication(
        str(target.pk),
        actor_label="test:curator",
        dispatch=lambda _: None,
    )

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
    candidate.refresh_from_db()
    target.refresh_from_db()
    previous_index.refresh_from_db()
    assert candidate.status == IndexStatus.FAILED
    assert candidate.activation_requested
    assert target.status == DocumentVersionStatus.APPROVED
    assert not target.is_active
    assert previous_index.status == IndexStatus.ACTIVE
    assert previous_index.is_active

    retried = reset_failed_index(str(candidate.pk), actor_label="test:retry")
    assert retried.status == IndexStatus.QUEUED
    assert retried.activation_requested
    assert retried.publication_target_id == target.pk


@pytest.mark.django_db
def test_stale_guided_snapshot_does_not_replace_active_index(
    settings,
    active_version: DocumentVersion,
) -> None:
    client = _configure_fake_embeddings(settings)
    previous_index = _active_index(settings, active_version, client)
    target = _extracted_version(
        title="Documento alvo",
        slug="documento-alvo",
        marker="stale-target",
    )
    candidate = queue_corpus_publication(
        str(target.pk),
        actor_label="test:curator",
        dispatch=lambda _: None,
    )

    replacement_content = b"%PDF-active-replacement"
    replacement = DocumentVersion.objects.create(
        document=active_version.document,
        version_number=2,
        original_file=SimpleUploadedFile("replacement.pdf", replacement_content),
        original_filename="replacement.pdf",
        checksum_sha256=hashlib.sha256(replacement_content).hexdigest(),
        file_size=len(replacement_content),
        status=DocumentVersionStatus.APPROVED,
        page_count=1,
        useful_page_count=1,
    )
    DocumentPage.objects.create(
        version=replacement,
        page_number=1,
        text="Versão concorrente com conteúdo útil. " * 10,
        useful=True,
        diagnostic="useful_text",
    )
    activate_version(str(replacement.pk), actor_label="test:concurrent")

    with pytest.raises(IndexStateError, match="corpus mudou"):
        build_index(str(candidate.pk), embeddings=client)
    candidate.refresh_from_db()
    previous_index.refresh_from_db()
    target.refresh_from_db()
    assert candidate.status == IndexStatus.FAILED
    assert previous_index.status == IndexStatus.ACTIVE
    assert previous_index.is_active
    assert target.status == DocumentVersionStatus.APPROVED


@pytest.mark.django_db
def test_integrity_failure_preserves_previous_active_index(
    settings,
    active_version: DocumentVersion,
    monkeypatch,
) -> None:
    client = _configure_fake_embeddings(settings)
    previous_index = _active_index(settings, active_version, client)
    target = _extracted_version(
        title="Documento com integridade inválida",
        slug="integridade-invalida",
        marker="integrity-failure",
    )
    candidate = queue_corpus_publication(
        str(target.pk),
        actor_label="test:curator",
        dispatch=lambda _: None,
    )

    def reject_integrity(index):  # type: ignore[no-untyped-def]
        raise IndexStateError("integridade simulada")

    monkeypatch.setattr(indexing_module, "validate_index_integrity", reject_integrity)
    with pytest.raises(IndexStateError, match="integridade simulada"):
        build_index(str(candidate.pk), embeddings=client)

    candidate.refresh_from_db()
    previous_index.refresh_from_db()
    target.refresh_from_db()
    assert candidate.status == IndexStatus.FAILED
    assert previous_index.status == IndexStatus.ACTIVE
    assert previous_index.is_active
    assert target.status == DocumentVersionStatus.APPROVED
    assert not target.is_active


@pytest.mark.django_db
def test_guided_publication_is_idempotent_and_serialized(
    settings,
    active_version: DocumentVersion,
) -> None:
    client = _configure_fake_embeddings(settings)
    _active_index(settings, active_version, client)
    first_target = _extracted_version(
        title="Primeiro alvo",
        slug="primeiro-alvo",
        marker="first-target",
    )
    second_target = _extracted_version(
        title="Segundo alvo",
        slug="segundo-alvo",
        marker="second-target",
    )
    first = queue_corpus_publication(
        str(first_target.pk),
        actor_label="test:curator",
        dispatch=lambda _: None,
    )
    repeated = queue_corpus_publication(
        str(first_target.pk),
        actor_label="test:curator",
        dispatch=lambda _: None,
    )
    assert repeated.pk == first.pk
    assert EmbeddingIndex.objects.filter(activation_requested=True).count() == 1

    with pytest.raises(IndexStateError, match="publicação em andamento"):
        queue_corpus_publication(
            str(second_target.pk),
            actor_label="test:curator",
            dispatch=lambda _: None,
        )

    active = build_index(str(first.pk), embeddings=client)
    no_op = queue_corpus_publication(
        str(first_target.pk),
        actor_label="test:curator",
        dispatch=lambda _: None,
    )
    assert no_op.pk == active.pk
    assert no_op.status == IndexStatus.ACTIVE


@pytest.mark.django_db
def test_integrity_validator_rejects_cross_index_child(
    active_version: DocumentVersion,
) -> None:
    first = EmbeddingIndex.objects.create(
        version="integrity-v1",
        provider="fake",
        model="fake-2048",
        dimension=2048,
        metric="cosine",
        config_fingerprint="a" * 64,
        status=IndexStatus.BUILDING,
        document_count=1,
        parent_count=1,
        child_count=1,
        vector_count=1,
    )
    second = EmbeddingIndex.objects.create(
        version="integrity-v2",
        provider="fake",
        model="fake-2048",
        dimension=2048,
        metric="cosine",
        config_fingerprint="b" * 64,
        status=IndexStatus.BUILDING,
    )
    first.document_versions.add(active_version)
    second.document_versions.add(active_version)
    ParentChunk.objects.create(
        index=first,
        document_version=active_version,
        position=0,
        text="Parent correto",
        token_count=2,
        page_start=1,
        page_end=1,
        source_id="first:parent0",
    )
    foreign_parent = ParentChunk.objects.create(
        index=second,
        document_version=active_version,
        position=0,
        text="Parent de outro índice",
        token_count=4,
        page_start=1,
        page_end=1,
        source_id="second:parent0",
    )
    ChildChunk.objects.create(
        index=first,
        parent=foreign_parent,
        position=0,
        text="Child inconsistente",
        token_count=2,
        page_start=1,
        page_end=1,
        source_id="first:child0",
        embedding=[0.0] * 2048,
    )

    with pytest.raises(IndexStateError, match="fragmento pai de outro índice"):
        validate_index_integrity(first)


@pytest.mark.django_db
def test_integrity_validator_rejects_parent_version_outside_snapshot(
    active_version: DocumentVersion,
) -> None:
    outsider = _extracted_version(
        title="Versão externa",
        slug="versao-externa",
        marker="outside-snapshot",
    )
    index = EmbeddingIndex.objects.create(
        version="integrity-v3",
        provider="fake",
        model="fake-2048",
        dimension=2048,
        metric="cosine",
        config_fingerprint="c" * 64,
        status=IndexStatus.BUILDING,
        document_count=1,
        parent_count=1,
    )
    index.document_versions.add(active_version)
    ParentChunk.objects.create(
        index=index,
        document_version=outsider,
        position=0,
        text="Parent externo",
        token_count=2,
        page_start=1,
        page_end=1,
        source_id="outside:parent0",
    )

    with pytest.raises(IndexStateError, match="versões declaradas"):
        validate_index_integrity(index)
