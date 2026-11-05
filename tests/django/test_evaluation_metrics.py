from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from rag_tcc_django.evaluation.metrics import (
    mean_present,
    nearest_rank_percentile,
    observed_decision,
    retrieval_metrics,
)
from rag_tcc_django.evaluation.models import (
    EvaluationResult,
    EvaluationRun,
    ExpectedDecision,
    GoldQuestion,
    HumanEvaluation,
)


def test_retrieval_metrics_preserve_rank_and_ignore_missing_gold_sources() -> None:
    metrics = retrieval_metrics(
        ["noise-1", "noise-2", "expected", "expected"],
        ["expected", "missing"],
    )
    assert metrics == {
        "recall_at_k": 0.5,
        "context_precision": pytest.approx(1 / 3),
        "first_relevant_rank": 3,
        "reciprocal_rank": pytest.approx(1 / 3),
    }
    assert retrieval_metrics(["noise"], []) == {
        "recall_at_k": None,
        "context_precision": None,
        "first_relevant_rank": None,
        "reciprocal_rank": None,
    }
    assert mean_present([None, 0.5, 1]) == 0.75
    assert nearest_rank_percentile([100, 10, 40, 20], 0.50) == 20
    assert nearest_rank_percentile([100, 10, 40, 20], 0.95) == 100


@pytest.mark.django_db
def test_gold_question_and_human_scores_are_structurally_validated() -> None:
    incomplete = GoldQuestion(
        code="incomplete",
        question="Qual é o prazo?",
        category="prazos",
        respondable=True,
    )
    with pytest.raises(ValidationError) as error:
        incomplete.full_clean()
    assert "expected_answer" in error.value.message_dict
    assert "category" not in error.value.message_dict

    question = GoldQuestion.objects.create(
        code="complete",
        question="Qual é o prazo?",
        expected_answer="Trinta dias.",
        expected_source_ids=["fonte-1"],
        category="prazos",
    )
    result = EvaluationResult.objects.create(
        run=EvaluationRun.objects.create(),
        question=question,
    )
    evaluator = get_user_model().objects.create_user("avaliador")
    score = HumanEvaluation(
        result=result,
        evaluator=evaluator,
        faithfulness=5,
        relevance=4,
        clarity=5,
        completeness=4,
        utility=5,
        trust=5,
        notes="Resposta sustentada pela fonte.",
    )
    score.full_clean()
    score.save()

    invalid = HumanEvaluation(
        result=result,
        evaluator=get_user_model().objects.create_user("outro-avaliador"),
        faithfulness=6,
        relevance=4,
        clarity=5,
        completeness=4,
        utility=5,
        trust=5,
    )
    with pytest.raises(ValidationError, match="menor ou igual a 5"):
        invalid.full_clean()

    duplicate = HumanEvaluation(
        result=result,
        evaluator=evaluator,
        faithfulness=4,
        relevance=4,
        clarity=4,
        completeness=4,
        utility=4,
        trust=4,
    )
    with pytest.raises(ValidationError):
        duplicate.full_clean()


@pytest.mark.parametrize(
    ("needs_clarification", "handoff", "citations", "route", "expected"),
    (
        (False, False, ["fonte"], "rag", "answer"),
        (True, False, [], "clarify", "clarify"),
        (True, False, [], "rag", "clarify"),
        (False, True, [], "rag", "handoff"),
        (False, True, [], "human", "handoff"),
        (False, False, [], "reject", "reject"),
        (False, False, [], "smalltalk", "smalltalk"),
    ),
)
def test_observed_decision_separates_refusal_and_smalltalk_from_answers(
    needs_clarification: bool,
    handoff: bool,
    citations: list[str],
    route: str,
    expected: str,
) -> None:
    assert (
        observed_decision(
            needs_clarification=needs_clarification,
            handoff=handoff,
            citations=citations,
            route=route,
        )
        == expected
    )


def test_gold_question_decision_defaults_to_respondability() -> None:
    assert GoldQuestion(respondable=True).decision == ExpectedDecision.ANSWER
    assert GoldQuestion(respondable=False).decision == ExpectedDecision.HANDOFF
    explicit = GoldQuestion(respondable=False, expected_decision=ExpectedDecision.REJECT)
    assert explicit.decision == ExpectedDecision.REJECT
