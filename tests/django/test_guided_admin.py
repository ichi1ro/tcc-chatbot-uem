from __future__ import annotations

import hashlib
from datetime import date, timedelta

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from rag_tcc_django.admin_site import ADMIN_MODE_SESSION_KEY
from rag_tcc_django.documents.models import (
    Document,
    DocumentPage,
    DocumentVersion,
    DocumentVersionStatus,
)
from rag_tcc_django.rag.corpus import get_corpus_dashboard
from rag_tcc_django.rag.models import EmbeddingIndex, IndexStatus

pytestmark = pytest.mark.django_db


def _staff_user(username: str, group: str):  # type: ignore[no-untyped-def]
    user = get_user_model().objects.create_user(username, password="secret")
    user.is_staff = True
    user.save(update_fields=("is_staff",))
    user.groups.add(Group.objects.get(name=group))
    return user


def _version(
    document: Document,
    *,
    number: int,
    status: str,
    marker: str,
    active: bool = False,
    effective_date: date | None = None,
    effective_until: date | None = None,
) -> DocumentVersion:
    content = f"%PDF-{marker}".encode()
    version = DocumentVersion.objects.create(
        document=document,
        version_number=number,
        original_file=SimpleUploadedFile(f"{marker}.pdf", content),
        original_filename=f"{marker}.pdf",
        checksum_sha256=hashlib.sha256(content).hexdigest(),
        file_size=len(content),
        status=status,
        is_active=active,
        effective_date=effective_date,
        effective_until=effective_until,
        page_count=1,
        useful_page_count=1,
    )
    DocumentPage.objects.create(
        version=version,
        page_number=1,
        text=f"Texto extraído e útil da versão {marker}. " * 8,
        character_count=320,
        word_count=55,
        useful=True,
        diagnostic="useful_text",
    )
    return version


def _active_index(*versions: DocumentVersion) -> EmbeddingIndex:
    index = EmbeddingIndex.objects.create(
        version="admin-test-v1",
        provider="fake",
        model="fake-2048",
        dimension=2048,
        metric="cosine",
        config_fingerprint="d" * 64,
        status=IndexStatus.ACTIVE,
        is_active=True,
        document_count=len(versions),
        activated_at=versions[0].created_at,
    )
    index.document_versions.set(versions)
    return index


def test_dashboard_uses_exact_indexed_version_for_publication_state() -> None:
    document = Document.objects.create(title="Regulamento", slug="regulamento-guided")
    published = _version(
        document,
        number=1,
        status=DocumentVersionStatus.ACTIVE,
        marker="published-v1",
        active=True,
    )
    latest = _version(
        document,
        number=2,
        status=DocumentVersionStatus.APPROVED,
        marker="approved-v2",
    )
    _active_index(published)

    dashboard = get_corpus_dashboard()
    state = dashboard.documents[0]
    assert state.latest_version == latest
    assert state.indexed_version == published
    assert state.code == "approved"
    assert state.label == "Aprovado, ainda fora do assistente"
    assert "a v2 não foi publicada" in state.detail

    publication = EmbeddingIndex.objects.create(
        version="admin-test-v2",
        provider="fake",
        model="fake-2048",
        dimension=2048,
        metric="cosine",
        config_fingerprint="e" * 64,
        status=IndexStatus.QUEUED,
        activation_requested=True,
        publication_target=latest,
    )
    publication.document_versions.set((published, latest))
    state = get_corpus_dashboard().documents[0]
    assert state.code == "publishing"
    assert state.label == "Publicando"

    publication.status = IndexStatus.FAILED
    publication.save(update_fields=("status", "updated_at"))
    state = get_corpus_dashboard().documents[0]
    assert state.code == "publication_failed"


def test_curator_gets_guided_home_and_can_switch_to_advanced(client) -> None:  # type: ignore[no-untyped-def]
    curator = _staff_user("guided-curator", "Curadores")
    client.force_login(curator)

    guided = client.get(reverse("admin:index"))
    assert guided.status_code == 200
    assert "Corpus do assistente" in guided.content.decode()
    assert "Adicionar documento" in guided.content.decode()

    switched = client.post(
        reverse("admin:set_mode", args=("advanced",)),
        {"next": reverse("admin:index")},
        follow=True,
    )
    assert switched.status_code == 200
    assert client.session[ADMIN_MODE_SESSION_KEY] == "advanced"
    assert "índices vetoriais" in switched.content.decode().lower()

    restored = client.post(reverse("admin:set_mode", args=("guided",)), follow=True)
    assert restored.status_code == 200
    assert client.session[ADMIN_MODE_SESSION_KEY] == "guided"
    assert "Corpus do assistente" in restored.content.decode()
    assert client.get(reverse("admin:set_mode", args=("advanced",))).status_code == 405


def test_guided_navigation_moves_global_areas_home_and_keeps_sidebar_contextual(
    client,
) -> None:  # type: ignore[no-untyped-def]
    administrator = get_user_model().objects.create_superuser(
        username="contextual-admin",
        password="secret",
    )
    document = Document.objects.create(
        title="Regulamento contextual",
        slug="regulamento-contextual",
    )
    version = _version(
        document,
        number=1,
        status=DocumentVersionStatus.EXTRACTED,
        marker="contextual-sidebar",
    )
    client.force_login(administrator)

    home = client.get(reverse("admin:index"))
    home_labels = {app["app_label"] for app in home.context["guided_home_apps"]}
    assert home.status_code == 200
    assert {"auth", "rag_channels", "evaluation"}.issubset(home_labels)
    assert "Outras áreas do painel" in home.content.decode()

    period = client.get(
        reverse(
            "admin:documents_documentversion_effective_period",
            args=(version.pk,),
        )
    )
    period_body = period.content.decode()
    assert period.status_code == 200
    assert [app["app_label"] for app in period.context["available_apps"]] == ["documents"]
    assert 'aria-label="Navegação contextual"' in period_body
    assert 'aria-current="page">Alterar vigência</a>' in period_body
    assert "Regulamento contextual" in period_body
    assert "Atendimento" not in period_body
    assert "Autenticação" not in period_body

    conversations = client.get(reverse("admin:rag_channels_conversation_changelist"))
    assert conversations.status_code == 200
    assert [app["app_label"] for app in conversations.context["available_apps"]] == ["rag_channels"]

    client.post(reverse("admin:set_mode", args=("advanced",)))
    advanced_period = client.get(
        reverse(
            "admin:documents_documentversion_effective_period",
            args=(version.pk,),
        )
    )
    advanced_labels = {app["app_label"] for app in advanced_period.context["available_apps"]}
    assert advanced_period.context["admin_mode"] == "advanced"
    assert {"auth", "documents", "rag_channels"}.issubset(advanced_labels)

    advanced_detail = client.get(
        reverse("admin:documents_documentversion_change", args=(version.pk,))
    )
    advanced_body = advanced_detail.content.decode()
    assert advanced_detail.status_code == 200
    assert '<html lang="pt-br"' in advanced_body
    assert "Alterar vigência" in advanced_body
    assert (
        reverse(
            "admin:documents_documentversion_effective_period",
            args=(version.pk,),
        )
        in advanced_body
    )
    assert "Número da versão" in advanced_body
    assert "Version number" not in advanced_body


def test_guided_review_is_read_only_without_publish_permission(client) -> None:  # type: ignore[no-untyped-def]
    operator = _staff_user("guided-operator", "Operadores")
    document = Document.objects.create(title="Somente leitura", slug="somente-leitura")
    version = _version(
        document,
        number=1,
        status=DocumentVersionStatus.EXTRACTED,
        marker="readonly",
    )
    client.force_login(operator)

    review = client.get(reverse("admin:documents_documentversion_review", args=(version.pk,)))
    assert review.status_code == 200
    assert "Texto extraído e útil" in review.content.decode()
    assert "Aprovar e publicar" not in review.content.decode()
    forbidden = client.post(
        reverse("admin:documents_documentversion_publish", args=(version.pk,)),
        {"fingerprint": "irrelevant"},
    )
    assert forbidden.status_code == 403


def test_publish_confirmation_lists_approved_document_outside_snapshot(client) -> None:  # type: ignore[no-untyped-def]
    curator = _staff_user("snapshot-curator", "Curadores")
    target_document = Document.objects.create(title="Documento alvo", slug="snapshot-target")
    target = _version(
        target_document,
        number=1,
        status=DocumentVersionStatus.EXTRACTED,
        marker="snapshot-target",
    )
    excluded_document = Document.objects.create(
        title="Documento aprovado pendente",
        slug="snapshot-excluded",
    )
    _version(
        excluded_document,
        number=1,
        status=DocumentVersionStatus.APPROVED,
        marker="snapshot-excluded",
    )
    client.force_login(curator)

    confirmation = client.get(reverse("admin:documents_documentversion_publish", args=(target.pk,)))
    body = confirmation.content.decode()
    assert confirmation.status_code == 200
    assert "Entrará no assistente" in body
    assert "Documento aprovado pendente" in body
    assert "ainda não selecionada para publicação" in body

    advanced = client.get(reverse("admin:rag_embeddingindex_build"))
    assert advanced.status_code == 200
    assert "Documento aprovado pendente" in advanced.content.decode()


def test_publish_confirmation_rejects_post_without_csrf() -> None:
    curator = _staff_user("csrf-curator", "Curadores")
    document = Document.objects.create(title="Protegido por CSRF", slug="csrf-document")
    version = _version(
        document,
        number=1,
        status=DocumentVersionStatus.EXTRACTED,
        marker="csrf",
    )
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(curator)

    response = csrf_client.post(
        reverse("admin:documents_documentversion_publish", args=(version.pk,)),
        {"fingerprint": "invalid"},
    )
    assert response.status_code == 403


def test_new_version_admin_route_keeps_document_fixed(client, pdf_bytes: bytes) -> None:  # type: ignore[no-untyped-def]
    curator = _staff_user("version-curator", "Curadores")
    selected = Document.objects.create(title="Documento selecionado", slug="selected-admin")
    other = Document.objects.create(title="Outro documento", slug="other-admin")
    client.force_login(curator)

    page = client.get(reverse("admin:documents_document_upload_version", args=(selected.pk,)))
    assert page.status_code == 200
    assert "Documento selecionado" in page.content.decode()

    response = client.post(
        reverse("admin:documents_document_upload_version", args=(selected.pk,)),
        {"pdf": SimpleUploadedFile("nova-versao.pdf", pdf_bytes)},
    )
    assert response.status_code == 302
    assert selected.versions.count() == 1
    assert other.versions.count() == 0
    assert "/review/" in response["Location"]


def test_guided_upload_distinguishes_publication_from_effective_period(client) -> None:  # type: ignore[no-untyped-def]
    curator = _staff_user("date-guidance-curator", "Curadores")
    document = Document.objects.create(title="Resolução existente", slug="date-guidance")
    client.force_login(curator)

    new_document = client.get(reverse("admin:documents_document_upload"))
    new_body = new_document.content.decode()
    assert new_document.status_code == 200
    assert "Não confunda publicação com vigência" in new_body
    assert "não define quando o bot pode usar o conteúdo" in new_body
    assert "ficará indisponível para as respostas até a data informada" in new_body

    new_version = client.get(
        reverse("admin:documents_document_upload_version", args=(document.pk,))
    )
    version_body = new_version.content.decode()
    assert new_version.status_code == 200
    assert "A vigência controla as respostas do bot" in version_body
    assert "o bot só poderá usá-la a partir do dia informado" in version_body


def test_guided_mode_warns_when_indexed_version_starts_in_future(
    client,
    django_capture_on_commit_callbacks,
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    curator = _staff_user("future-date-curator", "Curadores")
    future_date = timezone.localdate() + timedelta(days=23)
    document = Document.objects.create(
        title="Resolução com vigência futura",
        slug="future-effective-date",
        publication_date=timezone.localdate(),
    )
    version = _version(
        document,
        number=1,
        status=DocumentVersionStatus.ACTIVE,
        marker="future-effective-date",
        active=True,
        effective_date=future_date,
    )
    _active_index(version)
    client.force_login(curator)
    formatted_date = future_date.strftime("%d/%m/%Y")

    dashboard = client.get(reverse("admin:index"))
    dashboard_body = dashboard.content.decode()
    assert dashboard.status_code == 200
    assert "Publicado no assistente" in dashboard_body
    assert "Está no índice, mas ainda não responde" in dashboard_body
    assert formatted_date in dashboard_body

    review = client.get(reverse("admin:documents_documentversion_review", args=(version.pk,)))
    review_body = review.content.decode()
    assert review.status_code == 200
    assert "Publicação oficial (informativa)" in review_body
    assert "Vigência nas respostas do bot" in review_body
    assert "Ainda não disponível para respostas" in review_body
    assert formatted_date in review_body

    confirmation = client.get(
        reverse("admin:documents_documentversion_publish", args=(version.pk,))
    )
    confirmation_body = confirmation.content.decode()
    assert confirmation.status_code == 200
    assert "publicar no índice não antecipa a vigência" in confirmation_body
    assert f"A partir de {formatted_date}" in confirmation_body

    period_url = reverse(
        "admin:documents_documentversion_effective_period",
        args=(version.pk,),
    )
    period_page = client.get(period_url)
    period_body = period_page.content.decode()
    assert period_page.status_code == 200
    assert "O conteúdo original e o texto já processado serão reutilizados" in period_body
    assert "Salvar vigência e republicar" in period_body
    assert 'type="file"' not in period_body

    dispatched: list[tuple[str, bool]] = []
    monkeypatch.setattr(
        "rag_tcc_django.rag.tasks.build_embedding_index.delay",
        lambda index_id, activate=False: dispatched.append((index_id, activate)),
    )
    updated_date = timezone.localdate() - timedelta(days=7)
    with django_capture_on_commit_callbacks(execute=True):
        updated = client.post(
            period_url,
            {"effective_date": updated_date.isoformat(), "effective_until": ""},
        )
    assert updated.status_code == 302
    revised = document.versions.order_by("-version_number").first()
    assert revised is not None
    assert revised.pk != version.pk
    assert revised.content_source_id == version.pk
    assert revised.original_file.name == version.original_file.name
    assert revised.pages.count() == version.pages.count()
    assert revised.effective_date == updated_date
    version.refresh_from_db()
    assert version.effective_date == future_date
    publication = EmbeddingIndex.objects.get(publication_target=revised)
    assert publication.status == IndexStatus.QUEUED
    assert publication.activation_requested
    assert dispatched == [(str(publication.pk), False)]


def test_effective_period_route_requires_publish_permission(client) -> None:  # type: ignore[no-untyped-def]
    operator = _staff_user("period-operator", "Operadores")
    document = Document.objects.create(title="Vigência protegida", slug="period-protected")
    version = _version(
        document,
        number=1,
        status=DocumentVersionStatus.EXTRACTED,
        marker="period-protected",
    )
    client.force_login(operator)

    response = client.get(
        reverse(
            "admin:documents_documentversion_effective_period",
            args=(version.pk,),
        )
    )

    assert response.status_code == 403
    technical_detail = client.get(
        reverse("admin:documents_documentversion_change", args=(version.pk,))
    )
    assert technical_detail.status_code == 200
    assert "Alterar vigência" not in technical_detail.content.decode()


def test_effective_period_update_rejects_post_without_csrf() -> None:
    curator = _staff_user("period-csrf-curator", "Curadores")
    document = Document.objects.create(title="Vigência com CSRF", slug="period-csrf")
    version = _version(
        document,
        number=1,
        status=DocumentVersionStatus.EXTRACTED,
        marker="period-csrf",
    )
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(curator)

    response = csrf_client.post(
        reverse(
            "admin:documents_documentversion_effective_period",
            args=(version.pk,),
        ),
        {"effective_date": "2026-08-01", "effective_until": ""},
    )

    assert response.status_code == 403
    version.refresh_from_db()
    assert version.effective_date is None


def test_advanced_areas_preserve_labels_permissions_and_active_secondary_links(client):
    for group in ("Curadores", "Operadores", "Secretaria"):
        user = _staff_user(f"grouped-{group}", group)
        client.force_login(user)
        session = client.session
        session[ADMIN_MODE_SESSION_KEY] = "advanced"
        session.save()
        response = client.get(reverse("admin:index"))
        assert response.status_code == 200
        areas = response.context["advanced_areas"]
        expected = {
            (app["app_label"], model["object_name"]): (
                app["name"],
                model["name"],
                model["admin_url"],
            )
            for app in response.context["available_apps"]
            for model in app["models"]
        }
        grouped = {
            (area["app_label"], model["object_name"]): (
                area["name"],
                model["name"],
                model["admin_url"],
            )
            for area in areas
            for model in [*area["primary_models"], *area["additional_models"]]
        }
        assert grouped == expected
        assert 'class="advanced-areas"' in response.content.decode()
        if group == "Secretaria":
            assert "auth" not in {area["app_label"] for area in areas}
            assert client.get(reverse("admin:auth_user_changelist")).status_code == 403

    user = get_user_model().objects.create_superuser("grouped-admin", password="secret")
    client.force_login(user)
    session = client.session
    session[ADMIN_MODE_SESSION_KEY] = "advanced"
    session.save()
    response = client.get(reverse("admin:rag_childchunk_changelist"))
    areas = response.context["advanced_areas"]
    assert [area["app_label"] for area in areas if area["current"]] == ["rag"]
    rag = next(area for area in areas if area["app_label"] == "rag")
    assert rag["additional_current"]
    assert [model["object_name"] for model in rag["additional_models"] if model["current"]] == [
        "ChildChunk"
    ]
    assert 'data-current="true" open' in response.content.decode()


def test_advanced_record_sections_keep_all_fields_and_preserve_guided_layout(client):
    from django.contrib import admin

    from rag_tcc_django.channels.models import Conversation
    from rag_tcc_django.evaluation.models import EvaluationResult, EvaluationRun, GoldQuestion
    from rag_tcc_django.rag.models import QueryRun

    user = get_user_model().objects.create_superuser("details-admin", password="secret")
    client.force_login(user)
    session = client.session
    session[ADMIN_MODE_SESSION_KEY] = "advanced"
    session.save()
    run = EvaluationRun.objects.create()
    question = GoldQuestion.objects.create(code="sections", question="Pergunta")
    records = [
        QueryRun.objects.create(question="Pergunta"),
        run,
        EvaluationResult.objects.create(run=run, question=question),
        Conversation.objects.create(account_id="1", inbox_id="1", external_id="section-test"),
    ]
    for record in records:
        opts = record._meta
        response = client.get(
            reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[record.pk])
        )
        assert response.status_code == 200
        sections = response.context["adminform"].fieldsets
        assert sections[0][0] is None
        assert sections[1][0] == "Detalhes técnicos"
        assert sections[1][1]["classes"] == ("collapse",)
        fields = [field for _, section in sections for field in section["fields"]]
        assert len(fields) == len(set(fields))
        assert set(fields) == set(admin.site._registry[type(record)].readonly_fields)

    client.post(reverse("admin:set_mode", args=["guided"]))
    response = client.get(reverse("admin:evaluation_evaluationrun_change", args=[run.pk]))
    assert len(response.context["adminform"].fieldsets) == 1


def test_retrieved_evidence_is_readable_in_technical_details_and_escapes_content(client):
    from rag_tcc_django.rag.models import QueryRun

    user = get_user_model().objects.create_superuser("evidence-admin", password="secret")
    client.force_login(user)
    session = client.session
    session[ADMIN_MODE_SESSION_KEY] = "advanced"
    session.save()
    evidence = [
        {
            "document_title": "Regulamento <script>alert(1)</script>",
            "document_version": 2,
            "page_start": 3,
            "page_end": 5,
            "child_text": "Primeiro parágrafo.\nSegundo parágrafo <img src=x onerror=alert(1)>.",
            "parent_text": "Contexto completo da norma.",
            "official_url": "javascript:alert(1)",
            "source_id": "source-1",
            "similarity": 0.85,
        },
        {
            "document_title": "Fonte institucional",
            "page_start": 7,
            "page_end": 7,
            "child_text": "Outro trecho.",
            "official_url": "https://www.uem.br/norma?versao=2&tipo=pdf",
        },
    ]
    run = QueryRun.objects.create(question="Pergunta", retrieval=evidence)
    response = client.get(reverse("admin:rag_queryrun_change", args=[run.pk]))
    assert response.status_code == 200
    body = response.content.decode()
    assert 'class="evidence-card"' in body
    assert "Páginas 3 a 5" in body and "Página 7" in body and "Versão 2" in body
    assert "Primeiro parágrafo.\nSegundo parágrafo" in body
    assert "&lt;script&gt;" in body and "&lt;img" in body
    assert "<script>alert(1)</script>" not in body
    assert "<img src=x" not in body
    assert 'href="javascript:' not in body
    assert 'href="https://www.uem.br/norma?versao=2&amp;tipo=pdf"' in body
    sections = response.context["adminform"].fieldsets
    assert "retrieval_display" not in sections[0][1]["fields"]
    assert sections[1][0] == "Detalhes técnicos"
    assert "retrieval_display" in sections[1][1]["fields"]
    assert "collapse" in sections[1][1]["classes"]
    run.refresh_from_db()
    assert run.retrieval == evidence

    run.retrieval = []
    run.save(update_fields=["retrieval"])
    response = client.get(reverse("admin:rag_queryrun_change", args=[run.pk]))
    assert "Nenhuma evidência recuperada nesta execução." in response.content.decode()


def test_effective_period_revision_of_published_version_reuses_pdf_and_pages(
    client,
    django_capture_on_commit_callbacks,
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    curator = _staff_user("pdf-period-curator", "Curadores")
    document = Document.objects.create(title="Norma com vigência", slug="norma-vigencia")
    version = _version(
        document,
        number=1,
        status=DocumentVersionStatus.ACTIVE,
        marker="vigencia-v1",
        active=True,
    )
    _active_index(version)
    client.force_login(curator)
    dispatched: list[tuple[str, bool]] = []
    monkeypatch.setattr(
        "rag_tcc_django.rag.tasks.build_embedding_index.delay",
        lambda index_id, activate=False: dispatched.append((index_id, activate)),
    )

    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(
            reverse(
                "admin:documents_documentversion_effective_period",
                args=(version.pk,),
            ),
            {"effective_date": "2026-08-01", "effective_until": ""},
        )

    assert response.status_code == 302
    revised = document.versions.order_by("-version_number").first()
    assert revised is not None
    assert revised.pk != version.pk
    assert revised.original_file.name == version.original_file.name
    assert revised.checksum_sha256 == version.checksum_sha256
    assert revised.content_source_id == version.pk
    assert revised.pages.get().text == version.pages.get().text
    event = revised.status_events.get(details__operation="effective_period_revision_created")
    assert event.details["reused_content"] is True
    assert event.details["reused_pdf"] is True
    assert dispatched


def test_read_only_records_have_no_save_buttons_and_ignore_change_form_posts(client):
    from rag_tcc_django.channels.models import Conversation
    from rag_tcc_django.evaluation.models import EvaluationRun, GoldQuestion

    user = get_user_model().objects.create_superuser("read-only-admin", password="secret")
    client.force_login(user)
    session = client.session
    session[ADMIN_MODE_SESSION_KEY] = "advanced"
    session.save()
    document = Document.objects.create(title="Regulamento", slug="regulamento-read-only")
    version = _version(document, number=1, status=DocumentVersionStatus.ACTIVE, marker="ro")
    index = _active_index(version)
    EmbeddingIndex.objects.filter(pk=index.pk).update(status=IndexStatus.READY, is_active=False)
    records = [
        index,
        version,
        EvaluationRun.objects.create(),
        Conversation.objects.create(account_id="1", inbox_id="1", external_id="read-only"),
    ]
    for record in records:
        opts = record._meta
        url = reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[record.pk])
        response = client.get(url)
        assert response.status_code == 200
        assert 'name="_save"' not in response.text
        assert 'name="_continue"' not in response.text
        assert client.post(url, {"_save": "1"}).status_code == 302

    # Uma página aberta durante a construção não pode devolver o índice a "Construindo".
    index.refresh_from_db()
    assert index.status == IndexStatus.READY
    assert index.document_count == 1

    for record in (document, GoldQuestion.objects.create(code="editavel", question="Pergunta")):
        opts = record._meta
        url = reverse(f"admin:{opts.app_label}_{opts.model_name}_change", args=[record.pk])
        assert 'name="_save"' in client.get(url).text
