from __future__ import annotations

from io import StringIO

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

RAG = ("rag", "0007_queryrun_related_sources")
BEFORE = [("documents", "0008_alter_document_program"), RAG]
AFTER = [("documents", "0010_remove_documentversion_source_type"), RAG]


@pytest.mark.django_db
def test_models_match_migrations() -> None:
    call_command("makemigrations", "--check", "--dry-run", stdout=StringIO())


@pytest.mark.django_db(transaction=True)
def test_plain_text_versions_are_deleted_and_pdf_versions_kept() -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(BEFORE)
    apps = executor.loader.project_state(BEFORE).apps
    Document = apps.get_model("documents", "Document")
    DocumentVersion = apps.get_model("documents", "DocumentVersion")
    DocumentPage = apps.get_model("documents", "DocumentPage")
    DocumentStatusEvent = apps.get_model("documents", "DocumentStatusEvent")
    EmbeddingIndex = apps.get_model("rag", "EmbeddingIndex")
    ParentChunk = apps.get_model("rag", "ParentChunk")

    def version(document, *, source_type: str, marker: str):  # type: ignore[no-untyped-def]
        name = default_storage.save(f"documents/{marker}", ContentFile(marker.encode()))
        created = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            source_type=source_type,
            original_file=name,
            original_filename=marker,
            checksum_sha256=marker[:1] * 64,
            file_size=len(marker),
            status="active",
            is_active=True,
        )
        DocumentPage.objects.create(version=created, page_number=1, text=marker)
        DocumentStatusEvent.objects.create(
            version=created,
            from_status="",
            to_status="active",
            actor_label="test",
        )
        return created

    text_document = Document.objects.create(title="Resolução HTML", slug="resolucao-html")
    pdf_document = Document.objects.create(title="Regulamento PDF", slug="regulamento-pdf")
    text_version = version(text_document, source_type="plain_text", marker="a-texto.txt")
    pdf_version = version(pdf_document, source_type="pdf", marker="b-regulamento.pdf")
    index = EmbeddingIndex.objects.create(
        version="migration-test",
        provider="fake",
        model="fake-2048",
        dimension=2048,
        metric="cosine",
        config_fingerprint="e" * 64,
        status="active",
        is_active=True,
        publication_target=text_version,
    )
    index.document_versions.set([text_version, pdf_version])
    for position, owner in enumerate((text_version, pdf_version)):
        ParentChunk.objects.create(
            index=index,
            document_version=owner,
            position=position,
            text="trecho",
            token_count=1,
            page_start=1,
            page_end=1,
            source_id=f"fonte-{position}",
        )
    text_file = text_version.original_file.name
    pdf_file = pdf_version.original_file.name

    try:
        executor = MigrationExecutor(connection)
        executor.migrate(AFTER)
        apps = executor.loader.project_state(AFTER).apps
        Document = apps.get_model("documents", "Document")
        DocumentVersion = apps.get_model("documents", "DocumentVersion")
        EmbeddingIndex = apps.get_model("rag", "EmbeddingIndex")
        ParentChunk = apps.get_model("rag", "ParentChunk")

        assert not Document.objects.filter(slug="resolucao-html").exists()
        assert list(DocumentVersion.objects.values_list("pk", flat=True)) == [pdf_version.pk]
        migrated_index = EmbeddingIndex.objects.get(pk=index.pk)
        assert migrated_index.publication_target_id is None
        assert list(migrated_index.document_versions.values_list("pk", flat=True)) == [
            pdf_version.pk
        ]
        assert list(ParentChunk.objects.values_list("document_version_id", flat=True)) == [
            pdf_version.pk
        ]
        assert not default_storage.exists(text_file)
        assert default_storage.exists(pdf_file)
    finally:
        default_storage.delete(pdf_file)
        MigrationExecutor(connection).migrate(
            MigrationExecutor(connection).loader.graph.leaf_nodes()
        )
