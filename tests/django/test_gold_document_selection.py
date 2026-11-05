from datetime import timedelta
from importlib import import_module

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from rag_tcc_django.documents.models import Document, DocumentVersion
from rag_tcc_django.evaluation.documents import document_evidence
from rag_tcc_django.evaluation.forms import GoldQuestionForm
from rag_tcc_django.evaluation.models import EvaluationRun, GoldQuestion
from rag_tcc_django.evaluation.services import execute_evaluation
from rag_tcc_django.rag.contracts import RagOutcome
from rag_tcc_django.rag.models import ChildChunk, EmbeddingIndex, ParentChunk, QueryRun

pytestmark = pytest.mark.django_db


@pytest.fixture
def corpus():
    index = EmbeddingIndex.objects.create(
        version="selection",
        provider="fake",
        model="fake",
        config_fingerprint="a" * 64,
        status="active",
        is_active=True,
    )
    docs, chunks = [], []
    for i, title in enumerate(
        ("Regulamento de defesa", "Regulamento de bolsas", "Documento vencido")
    ):
        doc = Document.objects.create(title=title, slug=f"document-{i}")
        version = DocumentVersion.objects.create(
            document=doc,
            version_number=1,
            original_file=f"{i}.pdf",
            original_filename=f"{i}.pdf",
            checksum_sha256=str(i) * 64,
            file_size=1,
            is_active=True,
            status="active",
        )
        index.document_versions.add(version)
        parent = ParentChunk.objects.create(
            index=index,
            document_version=version,
            position=0,
            text="Artigo",
            token_count=1,
            page_start=1,
            page_end=1,
            source_id=f"{doc.slug}:v1:p1-1:parent0",
            effective_until=timezone.localdate() - timedelta(days=1) if i == 2 else None,
        )
        chunk = ChildChunk.objects.create(
            index=index,
            parent=parent,
            position=0,
            text="Artigo",
            token_count=1,
            page_start=1,
            page_end=1,
            source_id=f"{parent.source_id}:child0",
            embedding=[0.0] * 2048,
        )
        docs.append(doc)
        chunks.append(chunk)
    return docs, chunks


def test_searchable_document_selection_is_permission_checked_and_limited_to_corpus(client, corpus):
    docs, _ = corpus
    user = get_user_model().objects.create_user("operator-docs", is_staff=True)
    user.groups.add(Group.objects.get(name="Operadores"))
    client.force_login(user)
    response = client.get(reverse("admin:evaluation_goldquestion_add"))
    assert response.status_code == 200
    html = response.content.decode()
    assert "admin-autocomplete" in html and "id_expected_documents" in html
    for field in ("category", "respondable", "expected_source_ids"):
        assert f"id_{field}" not in html
    params = {
        "app_label": "evaluation",
        "model_name": "goldquestion",
        "field_name": "expected_documents",
        "term": "Regulamento",
    }
    response = client.get(reverse("admin:autocomplete"), params)
    assert {item["id"] for item in response.json()["results"]} == {str(doc.pk) for doc in docs[:2]}
    params["term"] = "vencido"
    assert client.get(reverse("admin:autocomplete"), params).json()["results"] == []
    params["term"] = "defesa"
    docs[0].is_enabled = False
    docs[0].save()
    assert client.get(reverse("admin:autocomplete"), params).json()["results"] == []
    user.groups.clear()
    assert client.get(reverse("admin:autocomplete"), params).status_code == 403


def test_simple_form_saves_documents_and_rejects_unpublished_selection(client, corpus):
    docs, _ = corpus
    user = get_user_model().objects.create_superuser("gold-editor", password="secret")
    client.force_login(user)
    payload = {
        "code": "defesa",
        "question": "Como defender?",
        "expected_answer": "Com banca.",
        "expected_documents": [str(docs[0].pk), str(docs[1].pk)],
        "split": "test",
        "center": "CTC",
        "is_active": "on",
    }
    response = client.post(reverse("admin:evaluation_goldquestion_add"), payload)
    assert response.status_code == 302
    question = GoldQuestion.objects.get(code="defesa")
    assert set(question.expected_documents.all()) == set(docs[:2])
    assert question.respondable and question.category == "" and question.expected_source_ids == []
    docs[0].is_enabled = False
    docs[0].save()
    existing = GoldQuestionForm(instance=question)
    assert docs[0] in existing.fields["expected_documents"].queryset
    assert "fora do corpus atual" in existing.fields["expected_documents"].label_from_instance(
        docs[0]
    )
    payload["expected_documents"] = [str(docs[2].pk)]
    form = GoldQuestionForm(payload, instance=question)
    assert not form.is_valid()
    assert "expected_documents" in form.errors
    payload.update(expected_documents=[], expected_answer="")
    response = client.post(
        reverse("admin:evaluation_goldquestion_change", args=[question.pk]), payload
    )
    assert response.status_code == 302
    question.refresh_from_db()
    assert not question.respondable and not question.expected_documents.exists()


def test_existing_sources_are_migrated_to_documents_without_changing_old_results(corpus):
    docs, chunks = corpus
    question = GoldQuestion.objects.create(
        code="legacy", question="Defesa?", expected_source_ids=[chunks[0].source_id]
    )
    migration = import_module(
        "rag_tcc_django.evaluation.migrations.0007_goldquestion_expected_documents"
    )
    with connection.schema_editor() as editor:
        migration.migrate_expected_documents(apps, editor)
    question.refresh_from_db()
    assert list(question.expected_documents.all()) == [docs[0]]
    assert question.expected_source_ids == [chunks[0].source_id]


def test_evaluation_scores_documents_and_keeps_expected_documents_out_of_rag_input(corpus):
    docs, chunks = corpus
    question = GoldQuestion.objects.create(
        code="document-score", question="Defesa?", expected_answer="Com banca."
    )
    question.expected_documents.add(docs[0])
    rows = [
        {"source_id": chunks[0].source_id, "document_id": str(docs[0].pk)},
        {"source_id": "another-passage", "document_id": str(docs[0].pk)},
        {"source_id": chunks[1].source_id, "document_id": str(docs[1].pk)},
    ]

    class FakeOrchestrator:
        def run(self, prompt, **kwargs):
            assert prompt == question.question
            assert "expected_documents" not in str(kwargs)
            assert str(docs[0].pk) not in str(kwargs)
            run = QueryRun.objects.create(question=prompt, status="answered", retrieval=rows)
            return RagOutcome(
                run_id=str(run.pk),
                answer="Com banca.",
                citations=["another-passage"],
                sources=[],
                handoff=False,
                duration_ms=1,
            )

    run = execute_evaluation(
        str(EvaluationRun.objects.create().pk), orchestrator=FakeOrchestrator()
    )
    result = run.results.get()
    assert result.citation_match and result.response_decision_match
    assert result.metrics["recall_at_k"] == 1
    assert result.metrics["context_precision"] == 0.5
    assert result.metrics["retrieved_count"] == 2
    assert result.metrics["evaluation_unit"] == "document"
    assert result.question_snapshot["expected_document_ids"] == [str(docs[0].pk)]
    # Older evidence without document_id is resolved using the stored chunk.
    assert document_evidence([{"source_id": chunks[0].source_id}], [chunks[0].source_id]) == (
        [str(docs[0].pk)],
        [str(docs[0].pk)],
    )
