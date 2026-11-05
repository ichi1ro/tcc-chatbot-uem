"""Modelos de leitura para a experiência guiada de administração do corpus."""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Prefetch

from rag_tcc_django.documents.models import (
    Document,
    DocumentVersion,
    DocumentVersionStatus,
)
from rag_tcc_django.rag.indexing import index_configuration
from rag_tcc_django.rag.models import EmbeddingIndex, IndexStatus


@dataclass(frozen=True)
class CorpusDocumentState:
    document: Document
    latest_version: DocumentVersion | None
    active_version: DocumentVersion | None
    indexed_version: DocumentVersion | None
    publication: EmbeddingIndex | None
    code: str
    label: str
    detail: str
    tone: str

    @property
    def is_published_latest(self) -> bool:
        return bool(
            self.latest_version
            and self.indexed_version
            and self.latest_version.pk == self.indexed_version.pk
        )


@dataclass(frozen=True)
class CorpusDashboard:
    active_index: EmbeddingIndex | None
    pending_publication: EmbeddingIndex | None
    documents: tuple[CorpusDocumentState, ...]


@dataclass(frozen=True)
class SnapshotIncluded:
    document: Document
    version: DocumentVersion
    replaces: DocumentVersion | None = None


@dataclass(frozen=True)
class SnapshotExcluded:
    document: Document
    version: DocumentVersion | None
    reason: str


@dataclass(frozen=True)
class CorpusSnapshotPreview:
    included: tuple[SnapshotIncluded, ...]
    excluded: tuple[SnapshotExcluded, ...]
    fingerprint: str

    @property
    def version_ids(self) -> tuple[str, ...]:
        return tuple(str(item.version.pk) for item in self.included)


def _documents_with_versions() -> list[Document]:
    versions = DocumentVersion.objects.select_related("approved_by").order_by(
        "-version_number"
    )
    return list(
        Document.objects.prefetch_related(
            Prefetch("versions", queryset=versions, to_attr="corpus_versions")
        ).order_by("title")
    )


def get_corpus_dashboard() -> CorpusDashboard:
    documents = _documents_with_versions()
    active_index = (
        EmbeddingIndex.objects.filter(status=IndexStatus.ACTIVE, is_active=True)
        .prefetch_related("document_versions__document")
        .first()
    )
    indexed_by_document: dict[object, DocumentVersion] = {}
    if active_index is not None:
        indexed_by_document = {
            version.document_id: version
            for version in active_index.document_versions.all()
        }

    publications = list(
        EmbeddingIndex.objects.filter(
            activation_requested=True,
            publication_target__isnull=False,
        )
        .select_related("publication_target__document")
        .order_by("-created_at")
    )
    publication_by_version: dict[object, EmbeddingIndex] = {}
    for publication in publications:
        publication_by_version.setdefault(publication.publication_target_id, publication)
    pending_publication = next(
        (
            publication
            for publication in publications
            if publication.status
            in {IndexStatus.QUEUED, IndexStatus.BUILDING, IndexStatus.READY}
        ),
        None,
    )

    states: list[CorpusDocumentState] = []
    for document in documents:
        versions = list(document.corpus_versions)  # type: ignore[attr-defined]
        latest = versions[0] if versions else None
        active = next((version for version in versions if version.is_active), None)
        indexed = indexed_by_document.get(document.pk)
        publication = publication_by_version.get(latest.pk) if latest else None
        code, label, detail, tone = _display_state(
            latest=latest,
            indexed=indexed,
            publication=publication,
        )
        states.append(
            CorpusDocumentState(
                document=document,
                latest_version=latest,
                active_version=active,
                indexed_version=indexed,
                publication=publication,
                code=code,
                label=label,
                detail=detail,
                tone=tone,
            )
        )
    return CorpusDashboard(
        active_index=active_index,
        pending_publication=pending_publication,
        documents=tuple(states),
    )


def _display_state(
    *,
    latest: DocumentVersion | None,
    indexed: DocumentVersion | None,
    publication: EmbeddingIndex | None,
) -> tuple[str, str, str, str]:
    if latest is None:
        return "empty", "Sem PDF", "Envie a primeira versão deste documento.", "neutral"
    if indexed is not None and indexed.pk == latest.pk:
        return (
            "published",
            "Publicado no assistente",
            f"A versão v{latest.version_number} pertence ao índice ativo.",
            "success",
        )
    if publication is not None and publication.status in {
        IndexStatus.QUEUED,
        IndexStatus.BUILDING,
        IndexStatus.READY,
    }:
        return (
            "publishing",
            "Publicando",
            "O novo índice está sendo construído; o corpus anterior continua disponível.",
            "progress",
        )
    if publication is not None and publication.status == IndexStatus.FAILED:
        return (
            "publication_failed",
            "Falha na publicação",
            "O corpus anterior continua ativo. Revise o erro e tente novamente.",
            "danger",
        )
    if latest.status == DocumentVersionStatus.PENDING:
        return "received", "Recebido", "A extração foi colocada na fila.", "progress"
    if latest.status == DocumentVersionStatus.EXTRACTING:
        return "extracting", "Extraindo", "O PDF está sendo processado.", "progress"
    if latest.status == DocumentVersionStatus.FAILED:
        return (
            "extraction_failed",
            "Falha na extração",
            "O PDF não pôde ser preparado para revisão.",
            "danger",
        )
    if latest.status == DocumentVersionStatus.EXTRACTED:
        return (
            "ready_review",
            "Pronto para revisão",
            "Confira o texto extraído antes de publicar.",
            "warning",
        )
    if latest.status in {
        DocumentVersionStatus.APPROVED,
        DocumentVersionStatus.ACTIVE,
        DocumentVersionStatus.RETIRED,
    }:
        detail = "Esta versão ainda não pertence ao índice ativo."
        if indexed is not None:
            detail = (
                f"O assistente ainda usa a versão v{indexed.version_number}; "
                f"a v{latest.version_number} não foi publicada."
            )
        return "approved", "Aprovado, ainda fora do assistente", detail, "warning"
    return "unknown", "Estado desconhecido", "Abra a versão para inspecionar.", "neutral"


def preview_corpus_snapshot(
    target_version: DocumentVersion | None = None,
) -> CorpusSnapshotPreview:
    documents = _documents_with_versions()
    included: list[SnapshotIncluded] = []
    excluded: list[SnapshotExcluded] = []
    target_document_id = target_version.document_id if target_version else None

    for document in documents:
        versions = list(document.corpus_versions)  # type: ignore[attr-defined]
        latest = versions[0] if versions else None
        active = next(
            (
                version
                for version in versions
                if version.is_active and version.status == DocumentVersionStatus.ACTIVE
            ),
            None,
        )
        if not document.is_enabled:
            excluded.append(SnapshotExcluded(document, latest, "Documento desabilitado"))
            continue
        if target_document_id == document.pk:
            assert target_version is not None
            included.append(
                SnapshotIncluded(
                    document=document,
                    version=target_version,
                    replaces=active if active and active.pk != target_version.pk else None,
                )
            )
            continue
        if active is not None:
            included.append(SnapshotIncluded(document=document, version=active))
            if latest is not None and latest.pk != active.pk:
                excluded.append(
                    SnapshotExcluded(
                        document,
                        latest,
                        _exclusion_reason(latest, newer_than_active=True),
                    )
                )
            continue
        excluded.append(SnapshotExcluded(document, latest, _exclusion_reason(latest)))

    version_ids = [str(item.version.pk) for item in included]
    _, fingerprint = index_configuration(version_ids)
    return CorpusSnapshotPreview(
        included=tuple(included),
        excluded=tuple(excluded),
        fingerprint=fingerprint,
    )


def _exclusion_reason(
    version: DocumentVersion | None,
    *,
    newer_than_active: bool = False,
) -> str:
    if version is None:
        return "Nenhum PDF enviado"
    if version.status == DocumentVersionStatus.APPROVED:
        return "Versão aprovada, mas ainda não selecionada para publicação"
    if version.status == DocumentVersionStatus.EXTRACTED:
        return "Aguardando revisão"
    if version.status == DocumentVersionStatus.FAILED:
        return "Falha na extração"
    if version.status in {DocumentVersionStatus.PENDING, DocumentVersionStatus.EXTRACTING}:
        return "Extração em andamento"
    if newer_than_active:
        return "Versão mais nova ainda fora do assistente"
    return "Sem versão ativa"
