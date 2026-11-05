from datetime import timedelta
from unittest.mock import Mock

import httpx
import pytest
from billiard.exceptions import SoftTimeLimitExceeded
from django.utils import timezone
from openai import AuthenticationError, RateLimitError
from pydantic import ValidationError

from rag_tcc_django.evaluation.models import EvaluationResult, EvaluationRun, GoldQuestion
from rag_tcc_django.evaluation.services import (
    IncompatibleEvaluation,
    dispatch_next,
    execute_evaluation,
    execute_question,
    prepare_evaluation,
    reconcile_evaluations,
)
from rag_tcc_django.rag.contracts import EvidenceAssessment, RagOutcome
from rag_tcc_django.rag.models import QueryRun
from rag_tcc_django.rag.orchestration import RagOrchestrator
from rag_tcc_django.rag.resilience import call_with_retries, safe_error


def rate_limit(retry_after="10"):
    return RateLimitError(
        "secret-provider-payload",
        response=httpx.Response(
            429,
            headers={"Retry-After": retry_after},
            request=httpx.Request("POST", "https://example.org"),
        ),
        body=None,
    )


def test_retries_respect_retry_after_and_attempt_budget(settings, monkeypatch):
    settings.PROVIDER_MAX_ATTEMPTS = 3
    settings.PROVIDER_RETRY_BUDGET_SECONDS = 90
    sleep = Mock()
    monkeypatch.setattr("rag_tcc_django.rag.resilience.time.sleep", sleep)
    call = Mock(side_effect=[rate_limit(), rate_limit(), "ok"])
    assert call_with_retries(call, stage="test") == "ok"
    assert sleep.call_count == 2
    sleep.assert_called_with(10.0)
    call = Mock(side_effect=rate_limit("120"))
    with pytest.raises(RateLimitError):
        call_with_retries(call, stage="test")
    assert call.call_count == 1


def test_cancellation_and_auth_errors_are_not_retried():
    for error in [
        SoftTimeLimitExceeded(),
        AuthenticationError(
            "secret",
            response=httpx.Response(401, request=httpx.Request("POST", "https://example.org")),
            body=None,
        ),
    ]:
        call = Mock(side_effect=error)
        with pytest.raises(type(error)):
            call_with_retries(call, stage="test")
        assert call.call_count == 1


def test_validation_diagnostic_omits_provider_payload():
    with pytest.raises(ValidationError) as exc:
        EvidenceAssessment(sufficient=True, reason="secret" * 100)
    detail = safe_error(exc.value)
    assert "reason:string_too_long" in detail
    assert "secret" not in detail


def make_run(count=2):
    for number in range(count):
        GoldQuestion.objects.create(
            code=f"q-{number}",
            question=f"Pergunta {number}",
            expected_source_ids=["source"],
            category="test",
        )
    return EvaluationRun.objects.create()


class FakeOrchestrator:
    def __init__(self, errors=()):
        self.errors = list(errors)
        self.calls = 0

    def run(self, question, **kwargs):
        self.calls += 1
        code = self.errors.pop(0) if self.errors else ""
        query = QueryRun.objects.create(
            question=question,
            status="failed" if code else "answered",
            error_code=code,
            error_detail=code,
            retrieval=[{"source_id": "source"}],
        )
        return RagOutcome(
            run_id=str(query.pk),
            answer="Resposta",
            citations=[] if code else ["source"],
            sources=[],
            handoff=bool(code),
            duration_ms=2,
        )


@pytest.mark.django_db
def test_failure_suspends_round_and_resume_preserves_successes():
    run = make_run(3)
    fake = FakeOrchestrator(["", "RateLimitError"])
    run = execute_evaluation(str(run.pk), orchestrator=fake)
    assert run.status == "failed"
    assert fake.calls == 2
    success = run.results.get(status="completed")
    assert run.summary["questions"] == 1
    assert run.summary["handoff_rate"] == 0
    assert run.summary["execution_failures"] == 1
    run = execute_evaluation(str(run.pk), orchestrator=fake)
    assert run.status == "completed"
    assert fake.calls == 4  # Only failed + pending questions rerun.
    assert run.results.get(pk=success.pk).query_run_id == success.query_run_id
    retried = run.results.get(question__code="q-1")
    assert retried.attempts[0]["error_detail"] == "RateLimitError"


@pytest.mark.django_db
def test_resume_refuses_changed_configuration_or_dataset(settings):
    run = make_run()
    execute_evaluation(str(run.pk), orchestrator=FakeOrchestrator(["RateLimitError"]))
    settings.CHAT_MODEL = "changed"
    with pytest.raises(IncompatibleEvaluation):
        prepare_evaluation(str(run.pk))


@pytest.mark.django_db
def test_watchdog_recovers_killed_task_and_ignores_late_delivery():
    run = prepare_evaluation(str(make_run().pk))
    query = QueryRun.objects.create(question="Interrupted")
    item = run.results.first()
    item.status = "running"
    item.task_id = "dead-worker"
    item.query_run = query
    item.deadline_at = timezone.now() - timedelta(seconds=1)
    item.save()
    assert reconcile_evaluations() == 1
    assert reconcile_evaluations() == 0
    item.refresh_from_db()
    run.refresh_from_db()
    query.refresh_from_db()
    assert item.status == run.status == query.status == "failed"
    fake = FakeOrchestrator()
    execute_question(str(item.pk), "dead-worker", orchestrator=fake)
    assert fake.calls == 0


@pytest.mark.django_db
def test_only_one_question_queued_across_runs(monkeypatch, django_capture_on_commit_callbacks):
    make_run()
    run1 = EvaluationRun.objects.first()
    run2 = EvaluationRun.objects.create()
    prepare_evaluation(str(run1.pk))
    prepare_evaluation(str(run2.pk))
    submit = Mock()
    monkeypatch.setattr(
        "rag_tcc_django.evaluation.tasks.execute_evaluation_question.apply_async", submit
    )
    with django_capture_on_commit_callbacks(execute=True):
        dispatch_next()
        dispatch_next()
    assert submit.call_count == 1
    assert EvaluationResult.objects.filter(status="queued").count() == 1


@pytest.mark.django_db
def test_soft_timeout_is_persisted_and_propagated(monkeypatch):
    monkeypatch.setattr(
        "rag_tcc_django.rag.orchestration.build_rag_stages",
        Mock(side_effect=SoftTimeLimitExceeded()),
    )
    run = make_run()
    with pytest.raises(SoftTimeLimitExceeded):
        execute_evaluation(str(run.pk))
    run.refresh_from_db()
    assert run.status == "failed"
    assert run.results.filter(status="pending").count() == 1
    query = run.results.get(status="failed").query_run
    assert query.status == "failed"
    assert query.error_code == "SoftTimeLimitExceeded"


@pytest.mark.django_db
def test_validation_failure_continues_but_is_not_a_handoff():
    run = execute_evaluation(str(make_run().pk), orchestrator=FakeOrchestrator(["ValidationError"]))
    assert run.status == "failed"
    assert run.summary["questions"] == 1
    assert run.summary["execution_failures"] == 1
    assert run.summary["handoff_rate"] == 0


@pytest.mark.django_db
def test_orchestrator_setup_failure_is_persisted(monkeypatch):
    monkeypatch.setattr(
        "rag_tcc_django.rag.orchestration.build_rag_stages",
        Mock(side_effect=ValueError("private provider response")),
    )
    outcome = RagOrchestrator().run("Pergunta")
    query = QueryRun.objects.get(pk=outcome.run_id)
    assert query.status == "failed"
    assert "private" not in query.error_detail


@pytest.mark.django_db
def test_soft_timeout_becomes_handoff_when_channel_asks_for_an_answer(monkeypatch):
    from rag_tcc_django.rag.models import QueryRun
    from rag_tcc_django.rag.orchestration import PROCESSING_FAILURE_ANSWER, RagOrchestrator

    monkeypatch.setattr(
        "rag_tcc_django.rag.orchestration.build_rag_pipeline",
        Mock(side_effect=SoftTimeLimitExceeded()),
    )
    outcome = RagOrchestrator(stages=Mock()).run("Pergunta", reraise_timeout=False)

    assert outcome.handoff is True
    assert outcome.handoff_reason == "orchestration_failure"
    assert outcome.answer == PROCESSING_FAILURE_ANSWER
    assert QueryRun.objects.get(pk=outcome.run_id).error_code == "SoftTimeLimitExceeded"


def test_soft_time_limit_wrapped_by_openai_client_is_not_retried(monkeypatch):
    """O cliente da OpenAI embrulha o tempo esgotado do Celery como erro de conexão."""
    from openai import APIConnectionError

    sleeps: list[float] = []
    monkeypatch.setattr("rag_tcc_django.rag.resilience.time.sleep", sleeps.append)
    calls = 0

    def call():
        nonlocal calls
        calls += 1
        try:
            raise SoftTimeLimitExceeded()
        except SoftTimeLimitExceeded as soft:
            raise APIConnectionError(
                request=httpx.Request("POST", "https://openrouter.ai")
            ) from soft

    with pytest.raises(SoftTimeLimitExceeded):
        call_with_retries(call, stage="test")
    assert calls == 1
    assert sleeps == []
