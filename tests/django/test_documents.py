from __future__ import annotations

import hashlib
from datetime import date

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from rag_tcc_django.documents.forms import (
    DocumentSubmissionForm,
)
from rag_tcc_django.documents.models import (
    Document,
    DocumentPage,
    DocumentVersion,
    DocumentVersionStatus,
)
from rag_tcc_django.documents.services import (
    DocumentStateError,
    activate_version,
    approve_version,
    extract_version,
    revise_effective_period,
    submit_document,
    submit_document_version,
    submit_new_document,
)

pytestmark = pytest.mark.django_db


def upload(pdf_bytes: bytes, name: str = "regulamento.pdf") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, pdf_bytes, content_type="application/pdf")


def test_submission_form_rejects_non_pdf_and_duplicate(pdf_bytes: bytes) -> None:
    invalid = DocumentSubmissionForm(
        data={"title": "Documento", "authority": "CTC/UEM"},
        files={"pdf": SimpleUploadedFile("notas.txt", b"texto")},
    )
    assert not invalid.is_valid()
    assert "extensão .pdf" in str(invalid.errors)

    checksum = hashlib.sha256(pdf_bytes).hexdigest()
    document = Document.objects.create(title="Existente", slug="existente")
    DocumentVersion.objects.create(
        document=document,
        version_number=1,
        original_file=upload(pdf_bytes),
        original_filename="regulamento.pdf",
        checksum_sha256=checksum,
        file_size=len(pdf_bytes),
    )
    duplicate = DocumentSubmissionForm(
        data={"title": "Documento", "authority": "CTC/UEM"},
        files={"pdf": upload(pdf_bytes)},
    )
    assert not duplicate.is_valid()
    assert "já foi enviado" in str(duplicate.errors)


def test_unpublished_version_effective_period_is_updated_without_new_version(
    pdf_bytes: bytes,
) -> None:
    document = Document.objects.create(title="Norma ainda não publicada", slug="period-direct")
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        original_file=upload(pdf_bytes),
        original_filename="regulamento.pdf",
        checksum_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
        file_size=len(pdf_bytes),
        status=DocumentVersionStatus.EXTRACTED,
        page_count=1,
        useful_page_count=1,
    )
    DocumentPage.objects.create(
        version=version,
        page_number=1,
        text="Texto já extraído.",
        useful=True,
        diagnostic="useful_text",
    )

    updated = revise_effective_period(
        str(version.pk),
        effective_date=date(2026, 8, 1),
        effective_until=None,
        actor=None,
    )

    assert updated.pk == version.pk
    assert updated.effective_date == date(2026, 8, 1)
    assert document.versions.count() == 1
    event = updated.status_events.get(details__operation="effective_period_updated")
    assert event.details["reused_pdf"] is True


def test_submit_extract_approve_and_activate(
    pdf_bytes: bytes,
    django_capture_on_commit_callbacks,
) -> None:
    form = DocumentSubmissionForm(
        data={
            "title": "Regulamento",
            "slug": "regulamento",
            "authority": "CTC/UEM",
            "institutional_scope": "center",
            "center": "CTC",
            "official_url": "https://www.pcc.uem.br/regulamento.pdf",
        },
        files={"pdf": upload(pdf_bytes)},
    )
    assert form.is_valid(), form.errors
    dispatched: list[str] = []
    with django_capture_on_commit_callbacks(execute=True):
        version = submit_document(
            title=form.cleaned_data["title"],
            slug=form.cleaned_data["slug"],
            description="",
            authority=form.cleaned_data["authority"],
            official_url="",
            effective_date=None,
            uploaded_file=form.cleaned_data["pdf"],
            checksum_sha256=form.cleaned_data["checksum_sha256"],
            actor=None,
            dispatch=dispatched.append,
        )
    assert dispatched == [str(version.pk)]
    assert version.status == DocumentVersionStatus.PENDING

    extracted = extract_version(str(version.pk))
    assert extracted.status == DocumentVersionStatus.EXTRACTED
    assert extracted.page_count == 1
    assert extracted.useful_page_count == 1
    assert extracted.pages.get().diagnostic == "useful_text"
    approve_version(str(version.pk), actor_label="test:curator")
    active = activate_version(str(version.pk), actor_label="test:curator")
    assert active.status == DocumentVersionStatus.ACTIVE
    assert active.is_active
    assert list(active.status_events.values_list("to_status", flat=True)) == [
        "active",
        "approved",
        "extracted",
        "extracting",
        "pending",
    ]


def test_activation_retires_and_can_restore_previous_version(pdf_bytes: bytes) -> None:
    document = Document.objects.create(title="Norma", slug="norma")
    versions = []
    for number in (1, 2):
        content = pdf_bytes + str(number).encode()
        version = DocumentVersion.objects.create(
            document=document,
            version_number=number,
            original_file=upload(pdf_bytes, f"norma-{number}.pdf"),
            original_filename=f"norma-{number}.pdf",
            checksum_sha256=hashlib.sha256(content).hexdigest(),
            file_size=len(pdf_bytes),
            status=DocumentVersionStatus.APPROVED,
            page_count=1,
            useful_page_count=1,
        )
        DocumentPage.objects.create(
            version=version,
            page_number=1,
            text="Texto útil da norma.",
            useful=True,
            diagnostic="useful_text",
        )
        versions.append(version)
    activate_version(str(versions[0].pk), actor_label="test")
    activate_version(str(versions[1].pk), actor_label="test")
    versions[0].refresh_from_db()
    assert versions[0].status == DocumentVersionStatus.RETIRED
    assert not versions[0].is_active
    activate_version(str(versions[0].pk), actor_label="test:rollback")
    versions[0].refresh_from_db()
    versions[1].refresh_from_db()
    assert versions[0].is_active
    assert not versions[1].is_active


def test_curator_can_open_upload_and_protected_download(client, pdf_bytes: bytes) -> None:
    user = get_user_model().objects.create_user("curator", password="secret")
    user.is_staff = True
    user.save(update_fields=("is_staff",))
    user.groups.add(Group.objects.get(name="Curadores"))
    client.force_login(user)
    assert client.get(reverse("admin:documents_document_upload")).status_code == 200

    document = Document.objects.create(title="Baixar", slug="baixar")
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        original_file=upload(pdf_bytes),
        original_filename="regulamento.pdf",
        checksum_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
        file_size=len(pdf_bytes),
    )
    response = client.get(reverse("admin:documents_documentversion_download", args=(version.pk,)))
    assert response.status_code == 200
    assert response["Content-Disposition"].startswith("attachment;")


def test_new_document_collision_is_not_treated_as_a_new_version(
    pdf_bytes: bytes,
) -> None:
    existing = Document.objects.create(title="Norma existente", slug="norma-existente")
    form = DocumentSubmissionForm(
        data={"title": "Norma existente", "authority": "CTC/UEM"},
        files={"pdf": upload(pdf_bytes, "nova.pdf")},
    )
    assert not form.is_valid()
    assert "Enviar nova versão" in str(form.errors)

    with pytest.raises(DocumentStateError, match="Enviar nova versão"):
        submit_new_document(
            title="Norma existente",
            slug=existing.slug,
            description="",
            authority="CTC/UEM",
            official_url="",
            effective_date=None,
            uploaded_file=upload(pdf_bytes, "nova.pdf"),
            checksum_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
            actor=None,
            dispatch=lambda _: None,
        )
    assert existing.versions.count() == 0


def test_explicit_new_version_keeps_the_selected_document(
    pdf_bytes: bytes,
    django_capture_on_commit_callbacks,
) -> None:
    selected = Document.objects.create(title="Norma selecionada", slug="norma-selecionada")
    other = Document.objects.create(title="Outra norma", slug="outra-norma")
    dispatched: list[str] = []

    with django_capture_on_commit_callbacks(execute=True):
        version = submit_document_version(
            document_id=str(selected.pk),
            effective_date=None,
            uploaded_file=upload(pdf_bytes, "versao-1.pdf"),
            checksum_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
            actor=None,
            dispatch=dispatched.append,
        )

    assert version.document_id == selected.pk
    assert version.version_number == 1
    assert dispatched == [str(version.pk)]
    assert other.versions.count() == 0


def test_explicit_new_document_creates_first_version(
    pdf_bytes: bytes,
    django_capture_on_commit_callbacks,
) -> None:
    dispatched: list[str] = []
    with django_capture_on_commit_callbacks(execute=True):
        version = submit_new_document(
            title="Documento explicitamente novo",
            slug="documento-explicitamente-novo",
            description="Descrição",
            authority="CTC/UEM",
            official_url="https://example.edu/documento.pdf",
            effective_date=None,
            uploaded_file=upload(pdf_bytes, "documento-novo.pdf"),
            checksum_sha256=hashlib.sha256(pdf_bytes).hexdigest(),
            actor=None,
            dispatch=dispatched.append,
        )

    assert version.version_number == 1
    assert version.document.slug == "documento-explicitamente-novo"
    assert version.document.official_url == "https://example.edu/documento.pdf"
    assert dispatched == [str(version.pk)]


def test_document_metadata_and_effective_period_are_persisted(
    pdf_bytes: bytes,
) -> None:
    form = DocumentSubmissionForm(
        data={
            "title": "Regulamento do PCC",
            "institutional_scope": "program",
            "center": "CTC",
            "program": "PCC",
            "course": "masters",
            "publication_date": "2026-03-10",
            "effective_date": "2026-04-01",
            "effective_until": "2028-03-31",
            "authority": "CTC/UEM",
            "official_url": "https://www.pcc.uem.br/regulamento-pcc.pdf",
        },
        files={"pdf": upload(pdf_bytes, "regulamento-pcc.pdf")},
    )
    assert form.is_valid(), form.errors

    version = submit_new_document(
        title=form.cleaned_data["title"],
        slug=form.cleaned_data["slug"],
        description="",
        authority=form.cleaned_data["authority"],
        official_url="",
        institutional_scope=form.cleaned_data["institutional_scope"],
        center=form.cleaned_data["center"],
        program=form.cleaned_data["program"],
        course=form.cleaned_data["course"],
        publication_date=form.cleaned_data["publication_date"],
        effective_date=form.cleaned_data["effective_date"],
        effective_until=form.cleaned_data["effective_until"],
        uploaded_file=form.cleaned_data["pdf"],
        checksum_sha256=form.cleaned_data["checksum_sha256"],
        actor=None,
        dispatch=lambda _: None,
    )

    assert version.document.program == "PCC"
    assert version.document.institutional_scope == "program"
    assert version.document.center == "CTC"
    assert version.document.course == "masters"
    assert version.document.publication_date == date(2026, 3, 10)
    assert version.effective_date == date(2026, 4, 1)
    assert version.effective_until == date(2028, 3, 31)

    invalid = DocumentSubmissionForm(
        data={
            "title": "Vigência inválida",
            "authority": "CTC/UEM",
            "institutional_scope": "center",
            "center": "CTC",
            "effective_date": "2027-01-01",
            "effective_until": "2026-12-31",
        },
        files={"pdf": upload(pdf_bytes + b"invalid-period", "invalido.pdf")},
    )
    assert not invalid.is_valid()
    assert "não pode anteceder" in str(invalid.errors)

    version.effective_until = date(2026, 3, 31)
    with pytest.raises(ValidationError, match="não pode anteceder"):
        version.full_clean()


def test_document_rejects_incoherent_institutional_scope() -> None:
    university = Document(
        title="Norma geral",
        slug="norma-geral-invalida",
        institutional_scope="university",
        center="CTC",
    )
    with pytest.raises(ValidationError, match="não podem indicar centro"):
        university.full_clean()

    wrong_program_center = Document(
        title="Norma PCC",
        slug="norma-pcc-centro-invalido",
        institutional_scope="program",
        center="CCE",
        program="PCC",
    )
    with pytest.raises(ValidationError, match="pertence ao centro CTC"):
        wrong_program_center.full_clean()


def test_submission_form_requires_http_official_url(pdf_bytes: bytes) -> None:
    base = {
        "title": "Regulamento sem link",
        "institutional_scope": "center",
        "center": "CTC",
    }
    missing = DocumentSubmissionForm(data=base, files={"pdf": upload(pdf_bytes)})
    assert not missing.is_valid()
    assert "official_url" in missing.errors

    ftp = DocumentSubmissionForm(
        data=base | {"official_url": "ftp://arquivos.uem.br/regulamento.pdf"},
        files={"pdf": upload(pdf_bytes)},
    )
    assert not ftp.is_valid()
    assert "http://" in str(ftp.errors["official_url"])
