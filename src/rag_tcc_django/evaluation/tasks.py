from __future__ import annotations

from celery import shared_task
from django.conf import settings

from rag_tcc_django.evaluation.models import EvaluationRun, EvaluationRunStatus
from rag_tcc_django.evaluation.services import (
    IncompatibleEvaluation,
    dispatch_next,
    execute_question,
    prepare_evaluation,
    reconcile_evaluations,
)


@shared_task(bind=True, max_retries=0, name="rag_tcc_django.evaluation.execute")
def execute_evaluation_run(self, run_id: str) -> str:  # type: ignore[no-untyped-def]
    try:
        prepare_evaluation(run_id)
    except IncompatibleEvaluation:
        return "incompatible"
    dispatch_next()
    return run_id


@shared_task(
    bind=True,
    max_retries=0,
    name="rag_tcc_django.evaluation.question",
    soft_time_limit=settings.EVALUATION_QUESTION_SOFT_TIME_LIMIT,
    time_limit=settings.EVALUATION_QUESTION_TIME_LIMIT,
)
def execute_evaluation_question(self, result_id: str) -> str:  # type: ignore[no-untyped-def]
    execute_question(result_id, self.request.id)
    reconcile_evaluation_runs.apply_async(countdown=settings.EVALUATION_PAUSE_SECONDS)
    return result_id


@shared_task(name="rag_tcc_django.evaluation.reconcile", max_retries=0)
def reconcile_evaluation_runs() -> int:
    count = reconcile_evaluations()
    for run_id in EvaluationRun.objects.filter(status=EvaluationRunStatus.PENDING).values_list(
        "pk", flat=True
    ):
        prepare_evaluation(str(run_id))
    dispatch_next()
    return count
