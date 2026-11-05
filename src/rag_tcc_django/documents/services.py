"""Transições transacionais de documentos usadas pelo Admin e pelo Celery."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from rag_tcc_django.documents.models import (
    Document,
    DocumentPage,
    DocumentStatusEvent,
    DocumentVersion,
    DocumentVersionStatus,
)
from rag_tcc_django.documents.pdf import PdfValidationError, extract_pdf
from rag_tcc_django.taxonomy import (
    INSTITUTIONAL_SCOPE_CENTER,
    INSTITUTIONAL_SCOPE_PROGRAM,
    center_for_program,
    normalize_course,
    normalize_program,
    resolve_institutional_scope,
)


class DocumentStateError(ValueError):
    """Indica que a transição solicitada não é válida no estado atual do documento."""


def _submission_scope(
    *,
    institutional_scope: str | None,
    center: str | None,
    program: str | None,
) -> tuple[str, str, str]:
    normalized_program = normalize_program(program)
    if institutional_scope is None:
        institutional_scope = (
            INSTITUTIONAL_SCOPE_PROGRAM if normalized_program else INSTITUTIONAL_SCOPE_CENTER
        )
    if center is None:
        center = center_for_program(normalized_program) or "CTC"
    try:
        return resolve_institutional_scope(institutional_scope, center, normalized_program)
    except ValueError as exc:
        raise DocumentStateError(str(exc)) from exc


def actor_identity(actor: AbstractBaseUser | None, fallback: str = "system") -> str:
    if actor is None:
        return fallback
    getter = getattr(actor, "get_username", None)
    username = getter() if callable(getter) else str(actor)
    return str(username)[:150] or fallback


def submit_document(
    *,
    title: str,
    slug: str,
    description: str,
    authority: str,
    official_url: str,
    effective_date: Any,
    uploaded_file: UploadedFile,
    checksum_sha256: str,
    actor: AbstractBaseUser | None,
    institutional_scope: str | None = None,
    center: str | None = None,
    program: str | None = None,
    course: str | None = None,
    publication_date: Any = None,
    effective_until: Any = None,
    dispatch: Callable[[str], object] | None = None,
) -> DocumentVersion:
    """Ponto de compatibilidade; a interface guiada usa os serviços explícitos de envio."""
    from rag_tcc_django.documents.tasks import extract_document_version

    dispatch = dispatch or extract_document_version.delay
    scope_values = _submission_scope(
        institutional_scope=institutional_scope,
        center=center,
        program=program,
    )
    with transaction.atomic():
        document, created = Document.objects.get_or_create(
            slug=slug,
            defaults={
                "title": title.strip(),
                "description": description.strip(),
                "authority": authority.strip(),
                "official_url": official_url.strip(),
                "institutional_scope": scope_values[0],
                "center": scope_values[1],
                "program": scope_values[2],
                "course": normalize_course(course),
                "publication_date": publication_date,
            },
        )
        document = Document.objects.select_for_update().get(pk=document.pk)
        if not created:
            document.title = title.strip()
            document.description = description.strip()
            document.authority = authority.strip()
            document.official_url = official_url.strip()
            if any(value is not None for value in (institutional_scope, center, program)):
                document.institutional_scope = scope_values[0]
                document.center = scope_values[1]
                document.program = scope_values[2]
            if course is not None:
                document.course = normalize_course(course)
            if publication_date is not None:
                document.publication_date = publication_date
            document.save(
                update_fields=(
                    "title",
                    "description",
                    "authority",
                    "official_url",
                    "institutional_scope",
                    "center",
                    "program",
                    "course",
                    "publication_date",
                    "updated_at",
                )
            )
        version = _create_version(
            document=document,
            effective_date=effective_date,
            effective_until=effective_until,
            uploaded_file=uploaded_file,
            checksum_sha256=checksum_sha256,
            actor=actor,
            dispatch=dispatch,
        )
    return version


def submit_new_document(
    *,
    title: str,
    slug: str,
    description: str,
    authority: str,
    official_url: str,
    effective_date: Any,
    uploaded_file: UploadedFile,
    checksum_sha256: str,
    actor: AbstractBaseUser | None,
    institutional_scope: str | None = None,
    center: str | None = None,
    program: str = "",
    course: str = "",
    publication_date: Any = None,
    effective_until: Any = None,
    dispatch: Callable[[str], object] | None = None,
) -> DocumentVersion:
    """Cria um documento sem tratar uma colisão de slug como nova versão."""
    from rag_tcc_django.documents.tasks import extract_document_version

    dispatch = dispatch or extract_document_version.delay
    scope_values = _submission_scope(
        institutional_scope=institutional_scope,
        center=center,
        program=program,
    )
    with transaction.atomic():
        if Document.objects.select_for_update().filter(slug=slug).exists():
            raise DocumentStateError(
                "Já existe um documento com este identificador. "
                "Use 'Enviar nova versão' no documento existente."
            )
        document = Document.objects.create(
            title=title.strip(),
            slug=slug,
            description=description.strip(),
            authority=authority.strip(),
            official_url=official_url.strip(),
            institutional_scope=scope_values[0],
            center=scope_values[1],
            program=scope_values[2],
            course=normalize_course(course),
            publication_date=publication_date,
        )
        return _create_version(
            document=document,
            effective_date=effective_date,
            effective_until=effective_until,
            uploaded_file=uploaded_file,
            checksum_sha256=checksum_sha256,
            actor=actor,
            dispatch=dispatch,
        )


def submit_document_version(
    *,
    document_id: str,
    effective_date: Any,
    uploaded_file: UploadedFile,
    checksum_sha256: str,
    actor: AbstractBaseUser | None,
    effective_until: Any = None,
    dispatch: Callable[[str], object] | None = None,
) -> DocumentVersion:
    """Cria uma versão para um documento selecionado explicitamente."""
    from rag_tcc_django.documents.tasks import extract_document_version

    dispatch = dispatch or extract_document_version.delay
    with transaction.atomic():
        document = Document.objects.select_for_update().get(pk=document_id)
        return _create_version(
            document=document,
            effective_date=effective_date,
            effective_until=effective_until,
            uploaded_file=uploaded_file,
            checksum_sha256=checksum_sha256,
            actor=actor,
            dispatch=dispatch,
        )


def _create_version(
    *,
    document: Document,
    effective_date: Any,
    effective_until: Any,
    uploaded_file: UploadedFile,
    checksum_sha256: str,
    actor: AbstractBaseUser | None,
    dispatch: Callable[[str], object],
) -> DocumentVersion:
    current = document.versions.aggregate(value=Max("version_number"))["value"] or 0
    next_version_number = current + 1
    version = DocumentVersion(
        document=document,
        version_number=next_version_number,
        original_filename=Path(uploaded_file.name).name[:255],
        checksum_sha256=checksum_sha256,
        file_size=uploaded_file.size,
        effective_date=effective_date,
        effective_until=effective_until,
        status=DocumentVersionStatus.PENDING,
    )
    version.original_file = uploaded_file
    version.full_clean(exclude=("original_file",))
    version.save()
    DocumentStatusEvent.objects.create(
        version=version,
        from_status="",
        to_status=DocumentVersionStatus.PENDING,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        actor_label=actor_identity(actor, "system:submission"),
        details={"filename": version.original_filename},
    )
    transaction.on_commit(lambda: dispatch(str(version.pk)))
    return version


def revise_effective_period(
    version_id: str,
    *,
    effective_date: Any,
    effective_until: Any,
    actor: AbstractBaseUser | None,
) -> DocumentVersion:
    """Altera a vigência sem novo envio e preserva o índice ativo."""
    from rag_tcc_django.rag.models import EmbeddingIndex

    with transaction.atomic():
        version = (
            DocumentVersion.objects.select_for_update()
            .select_related("document")
            .get(pk=version_id)
        )
        previous_period = {
            "effective_date": (
                version.effective_date.isoformat() if version.effective_date else None
            ),
            "effective_until": (
                version.effective_until.isoformat() if version.effective_until else None
            ),
        }
        next_period = {
            "effective_date": effective_date.isoformat() if effective_date else None,
            "effective_until": effective_until.isoformat() if effective_until else None,
        }
        if previous_period == next_period:
            return version

        belongs_to_immutable_index = EmbeddingIndex.objects.filter(
            document_versions=version
        ).exists()
        if not belongs_to_immutable_index:
            version.effective_date = effective_date
            version.effective_until = effective_until
            version.full_clean(exclude=("original_file",))
            version.save(update_fields=("effective_date", "effective_until", "updated_at"))
            record_version_event(
                version,
                actor=actor,
                details={
                    "operation": "effective_period_updated",
                    "previous_period": previous_period,
                    "effective_period": next_period,
                    "reused_content": True,
                    "reused_pdf": True,
                },
            )
            return version

        document = Document.objects.select_for_update().get(pk=version.document_id)
        next_number = (document.versions.aggregate(value=Max("version_number"))["value"] or 0) + 1
        content_source = version.content_source or version
        revised = DocumentVersion(
            document=document,
            version_number=next_number,
            original_file=version.original_file.name,
            original_filename=version.original_filename,
            checksum_sha256=version.checksum_sha256,
            content_source=content_source,
            file_size=version.file_size,
            effective_date=effective_date,
            effective_until=effective_until,
            status=DocumentVersionStatus.EXTRACTED,
            page_count=version.page_count,
            useful_page_count=version.useful_page_count,
            extraction_started_at=version.extraction_started_at,
            extraction_finished_at=version.extraction_finished_at,
        )
        revised.full_clean(exclude=("original_file",))
        revised.save()
        DocumentPage.objects.bulk_create(
            [
                DocumentPage(
                    version=revised,
                    page_number=page.page_number,
                    text=page.text,
                    character_count=page.character_count,
                    word_count=page.word_count,
                    useful=page.useful,
                    diagnostic=page.diagnostic,
                )
                for page in version.pages.all()
            ]
        )
        DocumentStatusEvent.objects.create(
            version=revised,
            from_status="",
            to_status=DocumentVersionStatus.EXTRACTED,
            actor=actor if getattr(actor, "is_authenticated", False) else None,
            actor_label=actor_identity(actor, "system:effective-period"),
            details={
                "operation": "effective_period_revision_created",
                "source_version_id": str(version.pk),
                "previous_period": previous_period,
                "effective_period": next_period,
                "reused_content": True,
                "reused_pdf": True,
                "reused_extraction": True,
            },
        )
        return revised


def transition_version(
    version_id: str,
    *,
    expected: set[str],
    target: str,
    actor: AbstractBaseUser | None = None,
    actor_label: str | None = None,
    details: dict[str, object] | None = None,
) -> DocumentVersion:
    with transaction.atomic():
        version = DocumentVersion.objects.select_for_update().get(pk=version_id)
        if version.status not in expected:
            raise DocumentStateError(
                f"A versão está em '{version.get_status_display()}' e não pode ir para '{target}'."
            )
        previous = version.status
        version.status = target
        fields = ["status", "updated_at"]
        if target == DocumentVersionStatus.APPROVED:
            version.approved_at = timezone.now()
            version.approved_by = actor if getattr(actor, "is_authenticated", False) else None
            fields.extend(("approved_at", "approved_by"))
        version.save(update_fields=fields)
        DocumentStatusEvent.objects.create(
            version=version,
            from_status=previous,
            to_status=target,
            actor=actor if getattr(actor, "is_authenticated", False) else None,
            actor_label=actor_label or actor_identity(actor),
            details=details or {},
        )
    return version


def approve_version(
    version_id: str,
    *,
    actor: AbstractBaseUser | None = None,
    actor_label: str | None = None,
    details: dict[str, object] | None = None,
) -> DocumentVersion:
    return transition_version(
        version_id,
        expected={DocumentVersionStatus.EXTRACTED},
        target=DocumentVersionStatus.APPROVED,
        actor=actor,
        actor_label=actor_label,
        details=details,
    )


def activate_version(
    version_id: str,
    *,
    actor: AbstractBaseUser | None = None,
    actor_label: str | None = None,
    details: dict[str, object] | None = None,
) -> DocumentVersion:
    with transaction.atomic():
        version = (
            DocumentVersion.objects.select_for_update()
            .select_related("document")
            .get(pk=version_id)
        )
        if (
            version.status
            not in {
                DocumentVersionStatus.APPROVED,
                DocumentVersionStatus.RETIRED,
            }
            or version.useful_page_count < 1
        ):
            raise DocumentStateError(
                "Somente uma versão aprovada e com texto útil pode ser ativada."
            )
        previous_active = list(
            DocumentVersion.objects.select_for_update().filter(
                document=version.document,
                is_active=True,
            )
        )
        now = timezone.now()
        label = actor_label or actor_identity(actor)
        event_details = details or {}
        for old in previous_active:
            old_status = old.status
            old.status = DocumentVersionStatus.RETIRED
            old.is_active = False
            old.save(update_fields=("status", "is_active", "updated_at"))
            DocumentStatusEvent.objects.create(
                version=old,
                from_status=old_status,
                to_status=DocumentVersionStatus.RETIRED,
                actor=actor if getattr(actor, "is_authenticated", False) else None,
                actor_label=label,
                details={"replaced_by": str(version.pk), **event_details},
            )
        previous = version.status
        version.status = DocumentVersionStatus.ACTIVE
        version.is_active = True
        version.activated_at = now
        version.save(update_fields=("status", "is_active", "activated_at", "updated_at"))
        DocumentStatusEvent.objects.create(
            version=version,
            from_status=previous,
            to_status=DocumentVersionStatus.ACTIVE,
            actor=actor if getattr(actor, "is_authenticated", False) else None,
            actor_label=label,
            details=event_details,
        )
    return version


def record_version_event(
    version: DocumentVersion,
    *,
    actor: AbstractBaseUser | None = None,
    actor_label: str | None = None,
    details: dict[str, object],
) -> DocumentStatusEvent:
    """Registra uma operação auditável que não altera o estado do documento."""
    return DocumentStatusEvent.objects.create(
        version=version,
        from_status=version.status,
        to_status=version.status,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        actor_label=actor_label or actor_identity(actor),
        details=details,
    )


def reset_failed_extraction(version_id: str, *, actor: AbstractBaseUser) -> DocumentVersion:
    from rag_tcc_django.documents.tasks import extract_document_version

    version = transition_version(
        version_id,
        expected={DocumentVersionStatus.FAILED},
        target=DocumentVersionStatus.PENDING,
        actor=actor,
        details={"operation": "retry_extraction"},
    )
    transaction.on_commit(lambda: extract_document_version.delay(str(version.pk)))
    return version


def extract_version(version_id: str) -> DocumentVersion:
    with transaction.atomic():
        version = DocumentVersion.objects.select_for_update().get(pk=version_id)
        if version.status in {
            DocumentVersionStatus.EXTRACTED,
            DocumentVersionStatus.APPROVED,
            DocumentVersionStatus.ACTIVE,
            DocumentVersionStatus.RETIRED,
        }:
            return version
        if version.status != DocumentVersionStatus.PENDING:
            raise DocumentStateError("A extração não está pendente.")
        previous = version.status
        version.status = DocumentVersionStatus.EXTRACTING
        version.extraction_started_at = timezone.now()
        version.extraction_error = ""
        version.save(
            update_fields=("status", "extraction_started_at", "extraction_error", "updated_at")
        )
        DocumentStatusEvent.objects.create(
            version=version,
            from_status=previous,
            to_status=DocumentVersionStatus.EXTRACTING,
            actor_label="system:extractor",
        )
        file_name = version.original_file.name

    try:
        with version.original_file.storage.open(file_name, "rb") as source:
            content = source.read()
        pages = extract_pdf(
            content,
            max_pages=settings.MAX_PDF_PAGES,
            minimum_characters=settings.MINIMUM_USEFUL_CHARACTERS,
            minimum_words=settings.MINIMUM_USEFUL_WORDS,
        )
        useful_count = sum(page.useful for page in pages)
        if useful_count < 1:
            raise PdfValidationError("O PDF não contém páginas com texto útil para o RAG.")
    except Exception as exc:
        with transaction.atomic():
            failed = DocumentVersion.objects.select_for_update().get(pk=version_id)
            failed.status = DocumentVersionStatus.FAILED
            failed.extraction_error = type(exc).__name__[:300]
            failed.extraction_finished_at = timezone.now()
            failed.save(
                update_fields=(
                    "status",
                    "extraction_error",
                    "extraction_finished_at",
                    "updated_at",
                )
            )
            DocumentStatusEvent.objects.create(
                version=failed,
                from_status=DocumentVersionStatus.EXTRACTING,
                to_status=DocumentVersionStatus.FAILED,
                actor_label="system:extractor",
                details={"failure": type(exc).__name__},
            )
        raise

    with transaction.atomic():
        extracted = DocumentVersion.objects.select_for_update().get(pk=version_id)
        if extracted.status != DocumentVersionStatus.EXTRACTING:
            raise DocumentStateError("O estado da versão mudou durante a extração.")
        DocumentPage.objects.filter(version=extracted).delete()
        DocumentPage.objects.bulk_create(
            [
                DocumentPage(
                    version=extracted,
                    page_number=page.page_number,
                    text=page.text,
                    character_count=page.character_count,
                    word_count=page.word_count,
                    useful=page.useful,
                    diagnostic=page.diagnostic,
                )
                for page in pages
            ]
        )
        extracted.status = DocumentVersionStatus.EXTRACTED
        extracted.page_count = len(pages)
        extracted.useful_page_count = useful_count
        extracted.extraction_finished_at = timezone.now()
        extracted.extraction_error = ""
        extracted.save(
            update_fields=(
                "status",
                "page_count",
                "useful_page_count",
                "extraction_finished_at",
                "extraction_error",
                "updated_at",
            )
        )
        DocumentStatusEvent.objects.create(
            version=extracted,
            from_status=DocumentVersionStatus.EXTRACTING,
            to_status=DocumentVersionStatus.EXTRACTED,
            actor_label="system:extractor",
            details={
                "pages": len(pages),
                "useful_pages": useful_count,
            },
        )
    return extracted


def auto_publish_version(version_id: str) -> None:
    if not settings.AUTO_PUBLISH_DOCUMENTS:
        return
    from rag_tcc_django.rag.indexing import queue_corpus_publication

    queue_corpus_publication(version_id, actor_label="system:auto-publish")
