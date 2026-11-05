from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.urls import NoReverseMatch, reverse

from rag_tcc_django.evaluation.models import (
    EvaluationResult,
    EvaluationRun,
    EvaluationRunStatus,
    GoldQuestion,
    GoldSplit,
    HumanEvaluation,
)
from rag_tcc_django.evaluation.services import execute_evaluation
from rag_tcc_django.rag.contracts import RagOutcome
from rag_tcc_django.rag.models import QueryRun, QueryRunStatus

pytestmark = pytest.mark.django_db


def test_role_groups_follow_least_privilege() -> None:
    curator = Group.objects.get(name="Curadores")
    secretary = Group.objects.get(name="Secretaria")
    operator = Group.objects.get(name="Operadores")
    assert curator.permissions.filter(codename="publish_document").exists()
    assert not curator.permissions.filter(codename="manage_handoff").exists()
    assert secretary.permissions.filter(codename="manage_handoff").exists()
    assert secretary.permissions.filter(codename="add_humanevaluation").exists()
    assert not secretary.permissions.filter(codename="publish_document").exists()
    assert operator.permissions.filter(codename="run_evaluation").exists()
    assert operator.permissions.filter(codename="add_humanevaluation").exists()


def test_health_and_admin_authentication(client) -> None:
    assert client.get("/health/live").json() == {"status": "alive"}
    assert client.get("/health/ready").json() == {"status": "ready"}
    assert client.get("/api/docs").status_code == 200
    response = client.get("/admin/")
    assert response.status_code == 302
    assert "/admin/login/" in response.url


def test_gold_set_execution_persists_summary(settings) -> None:
    settings.CHAT_MODEL = "fake-chat"
    settings.EMBEDDING_MODEL = "fake-embed"
    settings.EMBEDDING_INDEX_VERSION = "fake-index"
    question = GoldQuestion.objects.create(
        code="prazo-qualificacao",
        question="Qual é o prazo?",
        expected_source_ids=["fonte-1"],
    )
    run = EvaluationRun.objects.create()

    class FakeOrchestrator:
        def run(self, prompt, **kwargs):  # type: ignore[no-untyped-def]
            query_run = QueryRun.objects.create(
                question=prompt,
                status=QueryRunStatus.ANSWERED,
                answer="Trinta dias.",
                retrieval=[{"source_id": "fonte-1"}],
            )
            return RagOutcome(
                run_id=str(query_run.pk),
                answer="Trinta dias.",
                citations=["fonte-1"],
                sources=[{"source_id": "fonte-1"}],
                handoff=False,
                duration_ms=4,
            )

    completed = execute_evaluation(
        str(run.pk),
        orchestrator=FakeOrchestrator(),  # type: ignore[arg-type]
    )
    assert completed.status == EvaluationRunStatus.COMPLETED
    assert completed.summary["questions"] == 1
    assert completed.summary["answer_rate"] == 1.0
    assert completed.summary["handoff_rate"] == 0.0
    assert completed.summary["grounded_rate"] == 1.0
    assert completed.summary["citation_match_rate"] == 1.0
    assert completed.summary["mean_recall_at_k"] == 1.0
    assert completed.summary["mean_context_precision"] == 1.0
    assert completed.summary["mean_first_relevant_rank"] == 1.0
    assert completed.summary["mean_reciprocal_rank"] == 1.0
    assert completed.summary["latency_p50_ms"] == 4
    assert completed.summary["latency_p95_ms"] == 4
    assert completed.summary["by_split"]["calibration"]["questions"] == 1
    result = completed.results.get(question=question)
    assert result.citation_match


def test_rag_test_page_is_not_registered(client) -> None:
    user = get_user_model().objects.create_superuser("no-test-page", password="secret")
    client.force_login(user)
    with pytest.raises(NoReverseMatch):
        reverse("admin:rag_queryrun_test")
    response = client.get(reverse("admin:rag_queryrun_changelist"))
    assert response.status_code == 200
    assert "Testar o RAG" not in response.content.decode()
    assert "test-rag/" not in response.content.decode()


def test_human_evaluation_is_removed_from_panel_and_preserves_records(client) -> None:
    user = get_user_model().objects.create_superuser("review-admin", password="secret")
    question = GoldQuestion.objects.create(code="old-review", question="Qual é o prazo?")
    result = EvaluationResult.objects.create(run=EvaluationRun.objects.create(), question=question)
    evaluation = HumanEvaluation.objects.create(
        result=result,
        evaluator=user,
        faithfulness=5,
        relevance=5,
        clarity=5,
        completeness=5,
        utility=5,
        trust=5,
    )
    client.force_login(user)
    for path in ("/admin/evaluation/humanevaluation/", "/admin/evaluation/humanevaluation/add/"):
        assert client.get(path).status_code == 404
    response = client.get(reverse("admin:evaluation_evaluationresult_changelist"))
    assert response.status_code == 200
    assert "Registrar notas" not in response.content.decode()
    assert "Avaliações humanas" not in response.content.decode()
    response = client.get(reverse("admin:logs_feed"))
    assert "human" not in dict(response.context["form"].fields["source"].choices)
    assert HumanEvaluation.objects.filter(pk=evaluation.pk).exists()


def test_test_split_uses_question_context_and_persists_full_configuration(settings) -> None:
    settings.CHAT_MODEL = "fake-chat"
    settings.EMBEDDING_MODEL = "fake-embed"
    GoldQuestion.objects.create(
        code="calibration-only",
        question="Pergunta de calibração",
        expected_answer="Resposta.",
        expected_source_ids=["calibration-source"],
        category="calibração",
        split=GoldSplit.CALIBRATION,
    )
    target = GoldQuestion.objects.create(
        code="test-only",
        question="Pergunta final",
        expected_answer="Resposta final.",
        expected_source_ids=["target-source"],
        category="procedimentos",
        split=GoldSplit.TEST,
        program="PCC",
        course="masters",
    )
    run = EvaluationRun.objects.create(dataset_split=GoldSplit.TEST)
    calls: list[dict[str, object]] = []

    class FakeOrchestrator:
        def run(self, prompt, **kwargs):  # type: ignore[no-untyped-def]
            calls.append({"prompt": prompt, **kwargs})
            query_run = QueryRun.objects.create(
                question=prompt,
                status=QueryRunStatus.ANSWERED,
                answer="Resposta final.",
                retrieval=[
                    {"source_id": "noise-source"},
                    {"source_id": "target-source"},
                ],
            )
            return RagOutcome(
                run_id=str(query_run.pk),
                answer="Resposta final.",
                citations=["target-source"],
                sources=[{"source_id": "target-source"}],
                handoff=False,
                duration_ms=25,
            )

    completed = execute_evaluation(
        str(run.pk),
        orchestrator=FakeOrchestrator(),  # type: ignore[arg-type]
    )

    assert list(completed.results.values_list("question_id", flat=True)) == [target.pk]
    assert calls == [
        {
            "prompt": "Pergunta final",
            "context": {
                "triage": {
                    "center": "CTC",
                    "program": "PCC",
                    "course": "masters",
                    "complete": True,
                },
                "evaluation": {
                    "question_code": "test-only",
                    "split": "test",
                    "category": "procedimentos",
                },
            },
            "clarifications_remaining": 2,
        }
    ]
    result = completed.results.get()
    assert result.metrics["expected_decision"] == "answer"
    assert result.metrics["observed_decision"] == "answer"
    assert result.response_decision_match
    assert completed.summary["decision_matrix"] == {"answer": {"answer": 1}}
    assert completed.summary["clarification_rate"] == 0.0
    assert result.metrics["recall_at_k"] == 1.0
    assert result.metrics["context_precision"] == 0.5
    assert result.metrics["first_relevant_rank"] == 2
    assert result.metrics["reciprocal_rank"] == 0.5
    assert completed.summary["by_split"]["test"]["questions"] == 1
    assert completed.summary["mean_first_relevant_rank"] == 2.0
    assert completed.summary["by_category"]["procedimentos"]["questions"] == 1
    assert completed.configuration["retrieval_strategy"] == ("postgres_hierarchical_hybrid_rrf_v3")
    assert completed.configuration["prompt_fingerprint"]
    assert "rrf_k" in completed.configuration
