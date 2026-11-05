"""Serviços de construção imutável e ativação atômica de índices."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser
from django.contrib.postgres.search import SearchVector
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from langchain_core.embeddings import Embeddings

from rag_tcc_django.documents.models import DocumentVersion, DocumentVersionStatus
from rag_tcc_django.documents.services import (
    activate_version,
    actor_identity,
    approve_version,
    record_version_event,
)
from rag_tcc_django.rag.chunking import SPLITTER_VERSION, PageInput, chunk_pages
from rag_tcc_django.rag.embeddings import get_embeddings
from rag_tcc_django.rag.models import ChildChunk, EmbeddingIndex, IndexStatus, ParentChunk


class IndexStateError(ValueError):
    pass


def index_configuration(version_ids: list[str]) -> tuple[dict[str, object], str]:
    version_metadata = list(
        DocumentVersion.objects.filter(pk__in=version_ids)
        .select_related("document")
        .order_by("pk")
        .values(
            "id",
            "effective_date",
            "effective_until",
            "document__institutional_scope",
            "document__center",
            "document__program",
            "document__course",
            "document__publication_date",
        )
    )
    for item in version_metadata:
        for key in ("effective_date", "effective_until", "document__publication_date"):
            value = item[key]
            item[key] = value.isoformat() if value is not None else None
        item["id"] = str(item["id"])
    configuration: dict[str, object] = {
        "provider": settings.EMBEDDING_PROVIDER,
        "model": settings.EMBEDDING_MODEL,
        "dimension": settings.EMBEDDING_DIMENSION,
        "version": settings.EMBEDDING_INDEX_VERSION,
        "metric": "cosine",
        "splitter": SPLITTER_VERSION,
        "parent_tokens": settings.PARENT_CHUNK_TOKENS,
        "child_tokens": settings.CHILD_CHUNK_TOKENS,
        "overlap_tokens": settings.CHUNK_OVERLAP_TOKENS,
        "document_versions": sorted(version_ids),
        "document_metadata": version_metadata,
        "retrieval_strategy": "postgres_hierarchical_hybrid_rrf_v3",
        "lexical_config": settings.RETRIEVAL_LEXICAL_CONFIG,
        "rrf_k": settings.RETRIEVAL_RRF_K,
        "semantic_weight": settings.RETRIEVAL_SEMANTIC_WEIGHT,
        "lexical_weight": settings.RETRIEVAL_LEXICAL_WEIGHT,
        "candidate_factor": settings.RETRIEVAL_CANDIDATE_FACTOR,
        "max_candidates": settings.RETRIEVAL_MAX_CANDIDATES,
    }
    encoded = json.dumps(configuration, sort_keys=True, separators=(",", ":")).encode()
    return configuration, hashlib.sha256(encoded).hexdigest()


def queue_index_build(
    *,
    activate_on_success: bool = False,
    dispatch: Callable[[str, bool], object] | None = None,
) -> EmbeddingIndex:
    from rag_tcc_django.rag.tasks import build_embedding_index

    dispatch = dispatch or build_embedding_index.delay
    with transaction.atomic():
        versions = list(
            DocumentVersion.objects.select_for_update()
            .filter(
                is_active=True,
                status=DocumentVersionStatus.ACTIVE,
                document__is_enabled=True,
            )
            .order_by("document_id")
        )
        if not versions:
            raise IndexStateError("Não há versões documentais ativas para indexar.")
        _, fingerprint = index_configuration([str(version.pk) for version in versions])
        running = EmbeddingIndex.objects.filter(
            config_fingerprint=fingerprint,
            status__in=(IndexStatus.QUEUED, IndexStatus.BUILDING),
        ).first()
        if running is not None:
            if activate_on_success and not running.activation_requested:
                running.activation_requested = True
                try:
                    running.save(update_fields=("activation_requested", "updated_at"))
                except IntegrityError as exc:
                    raise IndexStateError("Já existe uma publicação em andamento.") from exc
            return running
        index = EmbeddingIndex.objects.create(
            version=settings.EMBEDDING_INDEX_VERSION,
            provider=settings.EMBEDDING_PROVIDER,
            model=settings.EMBEDDING_MODEL,
            dimension=settings.EMBEDDING_DIMENSION,
            metric="cosine",
            config_fingerprint=fingerprint,
            status=IndexStatus.QUEUED,
            activation_requested=activate_on_success,
        )
        index.document_versions.set(versions)
        transaction.on_commit(lambda: dispatch(str(index.pk), activate_on_success))
    return index


def queue_corpus_publication(
    version_id: str,
    *,
    actor: AbstractBaseUser | None = None,
    actor_label: str | None = None,
    dispatch: Callable[[str], object] | None = None,
) -> EmbeddingIndex:
    """Aprova uma versão revisada e enfileira uma publicação atômica do corpus."""
    from rag_tcc_django.rag.corpus import preview_corpus_snapshot
    from rag_tcc_django.rag.tasks import build_embedding_index

    dispatch = dispatch or build_embedding_index.delay
    label = actor_label or actor_identity(actor, "system:publication")
    with transaction.atomic():
        target = (
            DocumentVersion.objects.select_for_update()
            .select_related("document")
            .get(pk=version_id)
        )
        if (
            target.status
            not in {
                DocumentVersionStatus.EXTRACTED,
                DocumentVersionStatus.APPROVED,
                DocumentVersionStatus.ACTIVE,
            }
            or target.useful_page_count < 1
            or not target.document.is_enabled
        ):
            raise IndexStateError(
                "Somente uma versão extraída, revisável e de documento habilitado "
                "pode ser publicada."
            )

        # Bloqueia o instantâneo atual do corpus e o registro coordenador da publicação.
        list(
            DocumentVersion.objects.select_for_update().filter(
                is_active=True,
                status=DocumentVersionStatus.ACTIVE,
            )
        )
        pending = (
            EmbeddingIndex.objects.select_for_update()
            .filter(
                activation_requested=True,
                status__in=(IndexStatus.QUEUED, IndexStatus.BUILDING, IndexStatus.READY),
            )
            .first()
        )
        preview = preview_corpus_snapshot(target)

        already_active = EmbeddingIndex.objects.filter(
            config_fingerprint=preview.fingerprint,
            status=IndexStatus.ACTIVE,
            is_active=True,
            document_versions=target,
        ).first()
        if already_active is not None:
            return already_active
        if pending is not None:
            if (
                pending.config_fingerprint == preview.fingerprint
                and pending.publication_target_id == target.pk
            ):
                return pending
            raise IndexStateError(
                "Já existe uma publicação em andamento. Aguarde sua conclusão antes "
                "de publicar outro instantâneo do corpus."
            )

        try:
            with transaction.atomic():
                index = EmbeddingIndex.objects.create(
                    version=settings.EMBEDDING_INDEX_VERSION,
                    provider=settings.EMBEDDING_PROVIDER,
                    model=settings.EMBEDDING_MODEL,
                    dimension=settings.EMBEDDING_DIMENSION,
                    metric="cosine",
                    config_fingerprint=preview.fingerprint,
                    status=IndexStatus.QUEUED,
                    activation_requested=True,
                    publication_target=target,
                    requested_by=(actor if getattr(actor, "is_authenticated", False) else None),
                    requested_by_label=label,
                )
        except IntegrityError as exc:
            raise IndexStateError("Já existe uma publicação em andamento.") from exc
        index.document_versions.set(preview.version_ids)
        event_details = {
            "operation": "publication_requested",
            "index_id": str(index.pk),
            "snapshot_version_ids": list(preview.version_ids),
            "worker": "system:indexer",
        }
        if target.status == DocumentVersionStatus.EXTRACTED:
            target = approve_version(
                str(target.pk),
                actor=actor,
                actor_label=label,
                details=event_details,
            )
        else:
            record_version_event(
                target,
                actor=actor,
                actor_label=label,
                details=event_details,
            )
        transaction.on_commit(lambda: dispatch(str(index.pk)))
    return index


def _validate_vectors(vectors: list[list[float]], *, expected: int, count: int) -> None:
    if len(vectors) != count:
        raise IndexStateError("O provedor retornou uma quantidade inesperada de vetores.")
    for vector in vectors:
        if len(vector) != expected or not all(math.isfinite(value) for value in vector):
            raise IndexStateError("O provedor retornou um vetor incompatível.")


def validate_index_integrity(index: EmbeddingIndex) -> None:
    """Valida invariantes entre tabelas antes de liberar um índice imutável."""
    version_ids = set(index.document_versions.values_list("pk", flat=True))
    parent_version_ids = set(index.parents.values_list("document_version_id", flat=True))
    if not version_ids or parent_version_ids != version_ids:
        raise IndexStateError(
            "As versões declaradas e os fragmentos pai do índice são inconsistentes."
        )
    if index.parents.exclude(document_version_id__in=version_ids).exists():
        raise IndexStateError("Um fragmento pai usa uma versão fora do instantâneo.")
    if index.children.exclude(parent__index_id=F("index_id")).exists():
        raise IndexStateError("Um fragmento filho aponta para um fragmento pai de outro índice.")

    parent_count = index.parents.count()
    child_count = index.children.count()
    if (
        index.document_count != len(version_ids)
        or index.parent_count != parent_count
        or index.child_count != child_count
        or index.vector_count != child_count
        or index.lexical_count != child_count
    ):
        raise IndexStateError("As contagens persistidas do índice são inconsistentes.")
    for vector in index.children.values_list("embedding", flat=True).iterator(chunk_size=64):
        if vector is None or len(vector) != index.dimension:
            raise IndexStateError("Um fragmento filho possui vetor semântico incompatível.")
    if index.children.filter(search_vector__isnull=True).exists():
        raise IndexStateError("Um fragmento filho não possui índice textual.")


def build_index(
    index_id: str,
    *,
    activate_on_success: bool = False,
    embeddings: Embeddings | None = None,
) -> EmbeddingIndex:
    with transaction.atomic():
        index = EmbeddingIndex.objects.select_for_update().get(pk=index_id)
        if index.status in {IndexStatus.ACTIVE, IndexStatus.RETIRED}:
            return index
        if index.status == IndexStatus.READY:
            if index.activation_requested:
                if index.publication_target_id:
                    return publish_index_snapshot(index_id)
                return activate_index(index_id)
            return index
        if index.status != IndexStatus.QUEUED:
            raise IndexStateError("O índice não está aguardando construção.")
        index.status = IndexStatus.BUILDING
        index.started_at = timezone.now()
        index.error_code = ""
        index.error_detail = ""
        index.save(
            update_fields=("status", "started_at", "error_code", "error_detail", "updated_at")
        )
        version_ids = list(index.document_versions.values_list("pk", flat=True))

    try:
        versions = list(
            DocumentVersion.objects.filter(pk__in=version_ids)
            .select_related("document")
            .prefetch_related("pages")
            .order_by("document_id")
        )
        parent_specs: list[tuple[DocumentVersion, object]] = []
        child_specs: list[tuple[int, object]] = []
        for version in versions:
            pages = tuple(
                PageInput(page_number=page.page_number, text=page.text)
                for page in version.pages.all()
                if page.useful
            )
            parents = chunk_pages(
                pages,
                parent_tokens=settings.PARENT_CHUNK_TOKENS,
                child_tokens=settings.CHILD_CHUNK_TOKENS,
                overlap_tokens=settings.CHUNK_OVERLAP_TOKENS,
            )
            for parent in parents:
                parent_number = len(parent_specs)
                parent_specs.append((version, parent))
                child_specs.extend((parent_number, child) for child in parent.children)
        if not child_specs:
            raise IndexStateError("Nenhum fragmento útil foi produzido.")
        client = embeddings or get_embeddings()
        texts = [child.text for _, child in child_specs]
        vectors = client.embed_documents(texts)
        _validate_vectors(vectors, expected=index.dimension, count=len(child_specs))

        with transaction.atomic():
            locked = EmbeddingIndex.objects.select_for_update().get(pk=index_id)
            if locked.status != IndexStatus.BUILDING:
                raise IndexStateError("O estado do índice mudou durante a construção.")
            locked.children.all().delete()
            locked.parents.all().delete()
            parent_rows: list[ParentChunk] = []
            for version, parent in parent_specs:
                source_id = (
                    f"{version.document.slug}:v{version.version_number}:"
                    f"p{parent.page_start}-{parent.page_end}:parent{parent.position}"
                )
                parent_rows.append(
                    ParentChunk(
                        index=locked,
                        document_version=version,
                        position=parent.position,
                        text=parent.text,
                        token_count=parent.token_count,
                        article_or_section=parent.section,
                        page_start=parent.page_start,
                        page_end=parent.page_end,
                        source_id=source_id,
                        institutional_scope=version.document.institutional_scope,
                        center=version.document.center,
                        program=version.document.program,
                        course=version.document.course,
                        publication_date=version.document.publication_date,
                        effective_date=version.effective_date,
                        effective_until=version.effective_until,
                    )
                )
            ParentChunk.objects.bulk_create(parent_rows)
            child_rows: list[ChildChunk] = []
            for vector, (parent_number, child) in zip(vectors, child_specs, strict=True):
                parent_row = parent_rows[parent_number]
                child_rows.append(
                    ChildChunk(
                        index=locked,
                        parent=parent_row,
                        position=child.position,
                        text=child.text,
                        token_count=child.token_count,
                        overlap_tokens=child.overlap_tokens,
                        page_start=child.page_start,
                        page_end=child.page_end,
                        source_id=f"{parent_row.source_id}:child{child.position}",
                        embedding=vector,
                    )
                )
            ChildChunk.objects.bulk_create(child_rows)
            ChildChunk.objects.filter(index=locked).update(
                search_vector=SearchVector(
                    "text",
                    config=settings.RETRIEVAL_LEXICAL_CONFIG,
                )
            )
            locked.status = IndexStatus.READY
            locked.document_count = len(versions)
            locked.parent_count = len(parent_rows)
            locked.child_count = len(child_rows)
            locked.vector_count = len(vectors)
            locked.lexical_count = len(child_rows)
            locked.finished_at = timezone.now()
            locked.save(
                update_fields=(
                    "document_count",
                    "parent_count",
                    "child_count",
                    "vector_count",
                    "lexical_count",
                    "finished_at",
                    "updated_at",
                )
            )
            validate_index_integrity(locked)
            locked.status = IndexStatus.READY
            locked.save(update_fields=("status", "updated_at"))
        activation_requested = activate_on_success or index.activation_requested
        if activation_requested:
            refreshed = EmbeddingIndex.objects.get(pk=index_id)
            if refreshed.publication_target_id:
                return publish_index_snapshot(index_id)
            return activate_index(index_id)
    except Exception as exc:
        _mark_index_failed(index_id, exc)
        raise
    return EmbeddingIndex.objects.get(pk=index_id)


def _mark_index_failed(index_id: str, exc: Exception) -> EmbeddingIndex:
    with transaction.atomic():
        # O PostgreSQL não aplica FOR UPDATE ao lado anulável da junção externa
        # produzida por select_related() para publication_target.
        failed = EmbeddingIndex.objects.select_for_update().get(pk=index_id)
        if failed.status == IndexStatus.ACTIVE:
            return failed
        failed.status = IndexStatus.FAILED
        failed.is_active = False
        failed.error_code = type(exc).__name__[:80]
        failed.error_detail = "Falha na construção; consulte os logs pelo identificador."
        failed.finished_at = timezone.now()
        failed.save(
            update_fields=(
                "status",
                "is_active",
                "error_code",
                "error_detail",
                "finished_at",
                "updated_at",
            )
        )
        if failed.publication_target is not None:
            record_version_event(
                failed.publication_target,
                actor=failed.requested_by,
                actor_label=failed.requested_by_label or "system:publication",
                details={
                    "operation": "publication_failed",
                    "index_id": str(failed.pk),
                    "error_code": failed.error_code,
                    "worker": "system:indexer",
                },
            )
        return failed


def publish_index_snapshot(index_id: str) -> EmbeddingIndex:
    """Ativa atomicamente a versão alvo do documento e seu instantâneo vetorial."""
    with transaction.atomic():
        # Bloqueia primeiro o registro coordenador; as relações anuláveis são carregadas
        # separadamente porque o PostgreSQL rejeita FOR UPDATE sobre seu LEFT JOIN.
        index = EmbeddingIndex.objects.select_for_update().get(pk=index_id)
        if not index.activation_requested or index.publication_target is None:
            raise IndexStateError("O índice não representa uma publicação guiada.")
        if index.status != IndexStatus.READY:
            raise IndexStateError("Somente um índice pronto pode concluir a publicação.")

        target = DocumentVersion.objects.select_for_update().get(pk=index.publication_target_id)
        if (
            target.status
            not in {
                DocumentVersionStatus.APPROVED,
                DocumentVersionStatus.ACTIVE,
            }
            or not target.document.is_enabled
        ):
            raise IndexStateError("A versão alvo não está mais aprovada e habilitada.")
        snapshot_ids = set(index.document_versions.select_for_update().values_list("pk", flat=True))
        if target.pk not in snapshot_ids:
            raise IndexStateError("A versão alvo não pertence ao instantâneo do corpus construído.")
        expected_other_ids = snapshot_ids - {target.pk}
        current_other_ids = set(
            DocumentVersion.objects.select_for_update()
            .filter(
                is_active=True,
                status=DocumentVersionStatus.ACTIVE,
                document__is_enabled=True,
            )
            .exclude(document_id=target.document_id)
            .values_list("pk", flat=True)
        )
        if current_other_ids != expected_other_ids:
            raise IndexStateError("O corpus mudou durante a construção. Gere uma nova publicação.")

        activation_details = {
            "operation": "publication_activated",
            "index_id": str(index.pk),
            "worker": "system:indexer",
        }
        if target.status == DocumentVersionStatus.APPROVED:
            activate_version(
                str(target.pk),
                actor=index.requested_by,
                actor_label=index.requested_by_label or "system:publication",
                details=activation_details,
            )
        elif target.is_active:
            record_version_event(
                target,
                actor=index.requested_by,
                actor_label=index.requested_by_label or "system:publication",
                details=activation_details,
            )
        else:
            raise IndexStateError("A versão alvo ativa mudou durante a publicação.")
        return activate_index(index_id)


def activate_index(index_id: str) -> EmbeddingIndex:
    with transaction.atomic():
        target = EmbeddingIndex.objects.select_for_update().get(pk=index_id)
        if target.status not in {IndexStatus.READY, IndexStatus.RETIRED}:
            raise IndexStateError("Somente um índice pronto ou desativado pode ser ativado.")
        if (
            target.provider != settings.EMBEDDING_PROVIDER
            or target.model != settings.EMBEDDING_MODEL
            or target.dimension != settings.EMBEDDING_DIMENSION
            or target.version != settings.EMBEDDING_INDEX_VERSION
        ):
            raise IndexStateError("O índice não é compatível com a configuração atual.")
        versions = list(target.document_versions.select_for_update())
        if not versions or any(not version.is_active for version in versions):
            raise IndexStateError("As versões documentais deste índice não estão mais ativas.")
        _, expected_fingerprint = index_configuration([str(version.pk) for version in versions])
        if target.config_fingerprint != expected_fingerprint:
            raise IndexStateError(
                "O índice não é compatível com os metadados e a recuperação atuais."
            )
        previous = list(EmbeddingIndex.objects.select_for_update().filter(is_active=True))
        for old in previous:
            old.status = IndexStatus.RETIRED
            old.is_active = False
            old.save(update_fields=("status", "is_active", "updated_at"))
        target.status = IndexStatus.ACTIVE
        target.is_active = True
        target.activation_requested = False
        target.activated_at = timezone.now()
        target.save(
            update_fields=(
                "status",
                "is_active",
                "activation_requested",
                "activated_at",
                "updated_at",
            )
        )
    return target


def reset_failed_index(
    index_id: str,
    *,
    actor: AbstractBaseUser | None = None,
    actor_label: str | None = None,
) -> EmbeddingIndex:
    from rag_tcc_django.rag.tasks import build_embedding_index

    with transaction.atomic():
        index = EmbeddingIndex.objects.select_for_update().get(pk=index_id)
        if index.status != IndexStatus.FAILED:
            raise IndexStateError("Somente índices com falha podem ser tentados novamente.")
        if (
            index.activation_requested
            and EmbeddingIndex.objects.select_for_update()
            .filter(
                activation_requested=True,
                status__in=(IndexStatus.QUEUED, IndexStatus.BUILDING, IndexStatus.READY),
            )
            .exists()
        ):
            raise IndexStateError("Já existe uma publicação em andamento.")
        index.status = IndexStatus.QUEUED
        index.error_code = ""
        index.error_detail = ""
        if actor is not None:
            index.requested_by = actor if getattr(actor, "is_authenticated", False) else None
            index.requested_by_label = actor_label or actor_identity(actor)
        update_fields = ["status", "error_code", "error_detail", "updated_at"]
        if actor is not None:
            update_fields.extend(("requested_by", "requested_by_label"))
        index.save(update_fields=update_fields)
        if index.publication_target_id:
            record_version_event(
                index.publication_target,
                actor=actor or index.requested_by,
                actor_label=(
                    actor_label
                    or (actor_identity(actor) if actor is not None else index.requested_by_label)
                    or "system:publication"
                ),
                details={
                    "operation": "publication_retry",
                    "index_id": str(index.pk),
                    "worker": "system:indexer",
                },
            )
        transaction.on_commit(
            lambda: build_embedding_index.delay(str(index.pk), index.activation_requested)
        )
    return index
