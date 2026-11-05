"""Execução reproduzível do conjunto de referência com o orquestrador RAG principal."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

from billiard.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from rag_tcc_django.evaluation.documents import document_evidence
from rag_tcc_django.evaluation.metrics import (
    mean_present,
    nearest_rank_percentile,
    observed_decision,
    retrieval_metrics,
)
from rag_tcc_django.evaluation.models import (
    EvaluationDatasetSplit,
    EvaluationItemStatus,
    EvaluationResult,
    EvaluationRun,
    EvaluationRunStatus,
    GoldQuestion,
)
from rag_tcc_django.rag.chunking import SPLITTER_VERSION
from rag_tcc_django.rag.models import EmbeddingIndex, QueryRun, QueryRunStatus
from rag_tcc_django.rag.orchestration import RagOrchestrator
from rag_tcc_django.rag.prompts import (
    ANALYSIS_PROMPT,
    ANSWER_PROMPT,
    ASSESSMENT_PROMPT,
    INTENT_ROUTER_PROMPT,
)
from rag_tcc_django.rag.resilience import safe_error
from rag_tcc_django.taxonomy import center_for_program, normalize_center


def _prompt_fingerprint() -> str:
    serialized = "\n".join(
        str(prompt.messages)
        for prompt in (
            INTENT_ROUTER_PROMPT,
            ANALYSIS_PROMPT,
            ASSESSMENT_PROMPT,
            ANSWER_PROMPT,
        )
    )
    return hashlib.sha256(serialized.encode()).hexdigest()


def _configuration() -> dict[str, object]:
    active = EmbeddingIndex.objects.filter(is_active=True).first()
    return {
        "execution_version": 3,
        "code_fingerprint": hashlib.sha256(
            b"".join(
                (Path(__file__).parents[1] / "rag" / filename).read_bytes()
                for filename in (
                    "pipeline.py",
                    "contracts.py",
                    "retrieval.py",
                    "langchain.py",
                    "resilience.py",
                    "orchestration.py",
                    "embeddings.py",
                )
            )
        ).hexdigest(),
        "runtime": {
            name: getattr(settings, name)
            for name in (
                "CHAT_PROVIDER",
                "CHAT_TEMPERATURE",
                "CHAT_MAX_OUTPUT_TOKENS",
                "CHAT_REASONING_EFFORT",
                "OPENROUTER_BASE_URL",
                "OPENROUTER_TIMEOUT_SECONDS",
                "PROVIDER_MAX_ATTEMPTS",
                "PROVIDER_RETRY_BASE_SECONDS",
                "PROVIDER_RETRY_BUDGET_SECONDS",
                "EVALUATION_QUESTION_TIME_LIMIT",
                "EVALUATION_PAUSE_SECONDS",
                "RAG_MAX_CLARIFICATIONS",
            )
        },
        "chat_model": settings.CHAT_MODEL,
        "embedding_provider": settings.EMBEDDING_PROVIDER,
        "embedding_model": settings.EMBEDDING_MODEL,
        "embedding_dimension": settings.EMBEDDING_DIMENSION,
        "index_version": settings.EMBEDDING_INDEX_VERSION,
        "active_index_id": str(active.pk) if active else None,
        "active_index_fingerprint": active.config_fingerprint if active else None,
        "splitter": SPLITTER_VERSION,
        "parent_chunk_tokens": settings.PARENT_CHUNK_TOKENS,
        "child_chunk_tokens": settings.CHILD_CHUNK_TOKENS,
        "chunk_overlap_tokens": settings.CHUNK_OVERLAP_TOKENS,
        "top_k": settings.RETRIEVAL_TOP_K,
        "max_parents": settings.RETRIEVAL_MAX_PARENTS,
        "retrieval_strategy": "postgres_hierarchical_hybrid_rrf_v3",
        "lexical_config": settings.RETRIEVAL_LEXICAL_CONFIG,
        "rrf_k": settings.RETRIEVAL_RRF_K,
        "semantic_weight": settings.RETRIEVAL_SEMANTIC_WEIGHT,
        "lexical_weight": settings.RETRIEVAL_LEXICAL_WEIGHT,
        "candidate_factor": settings.RETRIEVAL_CANDIDATE_FACTOR,
        "max_candidates": settings.RETRIEVAL_MAX_CANDIDATES,
        "prompt_fingerprint": _prompt_fingerprint(),
    }


def _question_context(question: GoldQuestion) -> dict[str, object]:
    return {
        "triage": {
            "center": normalize_center(question.center)
            or center_for_program(question.program)
            or "CTC",
            "program": question.program,
            "course": question.course,
            "complete": True,
        },
        "evaluation": {
            "question_code": question.code,
            "split": question.split,
            "category": question.category,
        },
    }


def _summary_for(results: list[EvaluationResult]) -> dict[str, object]:
    failures = sum(item.status == EvaluationItemStatus.FAILED for item in results)
    total_items = len(results)
    results = [item for item in results if item.status == EvaluationItemStatus.COMPLETED]
    total = len(results)
    durations = [
        int(item.metrics["duration_ms"])
        for item in results
        if item.metrics.get("duration_ms") is not None
    ]
    return {
        "questions": total,
        "total_questions": total_items,
        "execution_failures": failures,
        "pending_questions": total_items - total - failures,
        "answer_rate": sum(item.answered for item in results) / total if total else 0.0,
        "handoff_rate": sum(item.handoff for item in results) / total if total else 0.0,
        "clarification_rate": (
            sum(bool(item.metrics.get("needs_clarification")) for item in results) / total
            if total
            else 0.0
        ),
        "decision_matrix": _decision_matrix(results),
        "grounded_rate": sum(item.grounded for item in results) / total if total else 0.0,
        "citation_match_rate": (
            sum(item.citation_match for item in results) / total if total else 0.0
        ),
        "response_decision_accuracy": (
            sum(item.response_decision_match for item in results) / total if total else 0.0
        ),
        "mean_recall_at_k": mean_present(item.metrics.get("recall_at_k") for item in results),
        "mean_context_precision": mean_present(
            item.metrics.get("context_precision") for item in results
        ),
        "mean_first_relevant_rank": mean_present(
            item.metrics.get("first_relevant_rank") for item in results
        ),
        "mean_reciprocal_rank": mean_present(
            item.metrics.get("reciprocal_rank") for item in results
        ),
        "latency_p50_ms": nearest_rank_percentile(durations, 0.50),
        "latency_p95_ms": nearest_rank_percentile(durations, 0.95),
    }


def _decision_matrix(results: list[EvaluationResult]) -> dict[str, dict[str, int]]:
    """Conta, por decisão esperada, quantas vezes cada decisão foi observada."""
    matrix: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for item in results:
        expected = item.metrics.get("expected_decision")
        observed = item.metrics.get("observed_decision")
        if expected and observed:
            matrix[expected][observed] += 1
    return {expected: dict(row) for expected, row in sorted(matrix.items())}


def build_run_summary(results: list[EvaluationResult]) -> dict[str, object]:
    summary = _summary_for(results)
    by_category: dict[str, list[EvaluationResult]] = defaultdict(list)
    by_split: dict[str, list[EvaluationResult]] = defaultdict(list)
    for result in results:
        by_category[
            result.question_snapshot.get("category", result.question.category) or "sem_categoria"
        ].append(result)
        by_split[result.question_snapshot.get("split", result.question.split)].append(result)
    summary["by_category"] = {
        key: _summary_for(items) for key, items in sorted(by_category.items())
    }
    summary["by_split"] = {key: _summary_for(items) for key, items in sorted(by_split.items())}
    return summary


class IncompatibleEvaluation(ValueError):
    pass


def _questions(run: EvaluationRun) -> list[GoldQuestion]:
    query = GoldQuestion.objects.filter(is_active=True).order_by("code")
    if run.dataset_split != EvaluationDatasetSplit.ALL:
        query = query.filter(split=run.dataset_split)
    if run.selected_question_ids:
        query = query.filter(pk__in=run.selected_question_ids)
    return list(query.prefetch_related("expected_documents"))


def _snapshot(question: GoldQuestion) -> dict[str, object]:
    return {
        name: getattr(question, name)
        for name in (
            "code",
            "question",
            "expected_answer",
            "expected_source_ids",
            "category",
            "split",
            "center",
            "program",
            "course",
            "respondable",
        )
    } | {
        "id": str(question.pk),
        "expected_decision": question.decision,
        "expected_document_ids": sorted(
            str(document.pk) for document in question.expected_documents.all()
        ),
        "evaluation_unit": (
            "document"
            if question.expected_documents.exists() or not question.expected_source_ids
            else "passage"
        ),
    }


def _configuration_for(run: EvaluationRun) -> dict[str, object]:
    snapshots = [_snapshot(question) for question in _questions(run)]
    return _configuration() | {
        "dataset_fingerprint": hashlib.sha256(
            json.dumps(snapshots, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
    }


def _refresh_summary(run_id: str, *, finish: bool = False) -> None:
    results = list(EvaluationResult.objects.filter(run_id=run_id).select_related("question"))
    updates: dict[str, object] = {
        "summary": build_run_summary(results),
        "updated_at": timezone.now(),
    }
    if finish:
        failed = any(item.status == EvaluationItemStatus.FAILED for item in results)
        updates.update(
            status=EvaluationRunStatus.FAILED if failed else EvaluationRunStatus.COMPLETED,
            finished_at=timezone.now(),
            error_detail="Há perguntas com falha de execução; veja os resultados."
            if failed
            else "",
        )
    EvaluationRun.objects.filter(pk=run_id).update(**updates)


def prepare_evaluation(run_id: str) -> EvaluationRun:
    """Snapshot once; resume only the same experiment, preserving successful items."""
    with transaction.atomic():
        run = EvaluationRun.objects.select_for_update().get(pk=run_id)
        if run.status in {EvaluationRunStatus.RUNNING, EvaluationRunStatus.COMPLETED}:
            return run
        configuration = _configuration_for(run)
        if run.configuration and run.configuration != configuration:
            raise IncompatibleEvaluation(
                "Configuração ou perguntas mudaram. Crie uma nova avaliação; "
                "os resultados anteriores foram preservados."
            )
        if not run.configuration:
            run.configuration = configuration
            EvaluationResult.objects.bulk_create(
                [
                    EvaluationResult(
                        run=run, question=question, question_snapshot=_snapshot(question)
                    )
                    for question in _questions(run)
                ]
            )
        else:
            failed = run.results.filter(status=EvaluationItemStatus.FAILED)
            if failed.filter(human_evaluations__isnull=False).exists():
                raise IncompatibleEvaluation(
                    "Há revisão humana em uma tentativa com falha. Crie uma nova avaliação."
                )
            for item in failed:
                item.attempts.append(
                    {
                        "query_run_id": str(item.query_run_id) if item.query_run_id else None,
                        "task_id": item.task_id,
                        "error_detail": item.error_detail,
                        "metrics": item.metrics,
                        "answer": item.answer,
                        "started_at": item.started_at.isoformat() if item.started_at else None,
                        "finished_at": item.finished_at.isoformat() if item.finished_at else None,
                    }
                )
                item.status = EvaluationItemStatus.PENDING
                item.task_id = ""
                item.query_run = None
                item.answer = item.error_detail = ""
                item.metrics = {}
                item.started_at = item.finished_at = item.deadline_at = None
                item.answered = item.handoff = item.grounded = False
                item.response_decision_match = item.citation_match = False
                item.save()
        run.status = EvaluationRunStatus.RUNNING
        run.started_at = run.started_at or timezone.now()
        run.finished_at = None
        run.error_detail = ""
        run.save()
        _refresh_summary(str(run.pk), finish=not run.results.exists())
    run.refresh_from_db()
    return run


def _stop_run(run_id: str, detail: str) -> None:
    EvaluationRun.objects.filter(pk=run_id).update(
        status=EvaluationRunStatus.FAILED,
        error_detail=detail[:300],
        finished_at=timezone.now(),
        updated_at=timezone.now(),
    )
    _refresh_summary(run_id)


def _fail_item(item: EvaluationResult, detail: str) -> None:
    item.status = EvaluationItemStatus.FAILED
    item.error_detail = detail[:300]
    item.finished_at = timezone.now()
    item.deadline_at = None
    item.save(update_fields=("status", "error_detail", "finished_at", "deadline_at", "updated_at"))
    if item.query_run_id:
        QueryRun.objects.filter(pk=item.query_run_id, status=QueryRunStatus.RUNNING).update(
            status=QueryRunStatus.FAILED,
            error_code="EvaluationInterrupted",
            error_detail=detail[:300],
            finished_at=timezone.now(),
        )


def reconcile_evaluations() -> int:
    """Independent of the killed child process. Leases also cover lost queued tasks."""
    count = 0
    with transaction.atomic():
        expired = EvaluationResult.objects.select_for_update().filter(
            status__in=[EvaluationItemStatus.QUEUED, EvaluationItemStatus.RUNNING],
            deadline_at__lt=timezone.now(),
        )
        for item in expired:
            _fail_item(item, "Execução interrompida ou tarefa não iniciada dentro do prazo.")
            _stop_run(str(item.run_id), item.error_detail)
            count += 1
    # Legacy runs shared the global Celery limit and had no per-question lease.
    for run in EvaluationRun.objects.filter(
        status=EvaluationRunStatus.RUNNING,
        started_at__lt=timezone.now() - timedelta(seconds=settings.CELERY_TASK_TIME_LIMIT + 30),
    ):
        if not run.configuration.get("execution_version"):
            _stop_run(
                str(run.pk),
                "Avaliação legada interrompida; resultados parciais preservados. "
                "Crie nova avaliação.",
            )
            count += 1
    return count


def dispatch_next() -> None:
    """One outstanding evaluation question globally, including across multiple workers."""
    from rag_tcc_django.evaluation.tasks import execute_evaluation_question

    with transaction.atomic():
        # Stable application-specific advisory lock; never held across network/model work.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(71422026)")
        if EvaluationResult.objects.filter(
            status__in=[EvaluationItemStatus.QUEUED, EvaluationItemStatus.RUNNING]
        ).exists():
            return
        last = (
            EvaluationResult.objects.order_by("-finished_at")
            .filter(finished_at__isnull=False)
            .first()
        )
        if (
            last
            and (timezone.now() - last.finished_at).total_seconds()
            < settings.EVALUATION_PAUSE_SECONDS
        ):
            return
        item = (
            EvaluationResult.objects.select_for_update()
            .filter(
                run__status=EvaluationRunStatus.RUNNING,
                status=EvaluationItemStatus.PENDING,
            )
            .order_by("run__created_at", "question__code")
            .first()
        )
        if item is None:
            return
        item.status = EvaluationItemStatus.QUEUED
        item.task_id = str(uuid4())
        item.deadline_at = timezone.now() + timedelta(
            seconds=settings.EVALUATION_QUEUE_TIMEOUT_SECONDS
        )
        item.save(update_fields=("status", "task_id", "deadline_at", "updated_at"))
        transaction.on_commit(
            lambda: execute_evaluation_question.apply_async(
                args=[str(item.pk)],
                task_id=item.task_id,
            )
        )


def execute_question(result_id: str, task_id: str, *, orchestrator=None) -> None:  # type: ignore[no-untyped-def]
    with transaction.atomic():
        item = (
            EvaluationResult.objects.select_for_update()
            .select_related("run", "question")
            .get(pk=result_id)
        )
        if item.task_id != task_id or item.status != EvaluationItemStatus.QUEUED:
            return  # A duplicate/late delivery must never repeat an inference.
        if item.run.status != EvaluationRunStatus.RUNNING:
            return
        if item.run.configuration != _configuration_for(item.run):
            _fail_item(
                item, "Configuração ou conjunto alterado durante a execução; crie nova avaliação."
            )
            _stop_run(str(item.run_id), item.error_detail)
            return
        item.status = EvaluationItemStatus.RUNNING
        item.started_at = timezone.now()
        item.deadline_at = timezone.now() + timedelta(
            seconds=settings.EVALUATION_QUESTION_TIME_LIMIT + 30
        )
        item.save()

    def link_query(query: QueryRun) -> None:
        if not EvaluationResult.objects.filter(
            pk=item.pk, task_id=task_id, status=EvaluationItemStatus.RUNNING
        ).update(query_run=query):
            raise RuntimeError("Evaluation lease expired")

    service = orchestrator or RagOrchestrator(on_query_started=link_query)
    try:
        outcome = service.run(
            item.question_snapshot["question"],
            context=_question_context(item.question),
            # Mesmo orçamento da produção, para que a rota clarify possa ser observada.
            clarifications_remaining=settings.RAG_MAX_CLARIFICATIONS,
        )
        query = QueryRun.objects.get(pk=outcome.run_id)
        with transaction.atomic():
            item = EvaluationResult.objects.select_for_update().get(pk=result_id)
            if item.task_id != task_id or item.status != EvaluationItemStatus.RUNNING:
                return
            item.query_run = query
            item.answer = outcome.answer
            item.finished_at = timezone.now()
            item.deadline_at = None
            if query.status == QueryRunStatus.FAILED:
                item.status = EvaluationItemStatus.FAILED
                item.error_detail = query.error_detail or query.error_code
                item.metrics = {"duration_ms": outcome.duration_ms, "error_code": query.error_code}
            else:
                retrieved = [
                    str(row["source_id"]) for row in query.retrieval if row.get("source_id")
                ]
                expected = item.question_snapshot["expected_source_ids"]
                cited = outcome.citations
                unit = item.question_snapshot.get("evaluation_unit", "passage")
                if unit == "document":
                    expected = item.question_snapshot["expected_document_ids"]
                    retrieved, cited = document_evidence(query.retrieval, outcome.citations)
                route = (query.analysis.get("intent_router") or {}).get("route")
                observed = observed_decision(
                    needs_clarification=outcome.needs_clarification,
                    handoff=outcome.handoff,
                    citations=outcome.citations,
                    route=route,
                )
                expected_decision = item.question_snapshot.get("expected_decision") or (
                    "answer" if item.question_snapshot["respondable"] else "handoff"
                )
                item.status = EvaluationItemStatus.COMPLETED
                item.answered = observed == "answer"
                item.handoff = outcome.handoff
                item.response_decision_match = observed == expected_decision
                item.grounded = bool(outcome.citations) and item.answered
                item.citation_match = (
                    set(expected).issubset(cited) if expected else not outcome.citations
                )
                item.metrics = retrieval_metrics(retrieved, expected) | {
                    "evaluation_unit": unit,
                    "duration_ms": outcome.duration_ms,
                    "citation_count": len(outcome.citations),
                    "retrieved_count": len(retrieved),
                    "needs_clarification": outcome.needs_clarification,
                    "expected_decision": expected_decision,
                    "observed_decision": observed,
                }
            item.save()
            # Invalid model output is isolated; provider/timeout failures suspend the round.
            if item.status == EvaluationItemStatus.FAILED and query.error_code != "ValidationError":
                _stop_run(str(item.run_id), item.error_detail)
            else:
                remaining = item.run.results.filter(
                    status__in=[
                        EvaluationItemStatus.PENDING,
                        EvaluationItemStatus.QUEUED,
                        EvaluationItemStatus.RUNNING,
                    ]
                ).exists()
                _refresh_summary(str(item.run_id), finish=not remaining)
    except Exception as exc:
        with transaction.atomic():
            item = EvaluationResult.objects.select_for_update().get(pk=result_id)
            if item.task_id == task_id and item.status == EvaluationItemStatus.RUNNING:
                _fail_item(item, safe_error(exc))
                _stop_run(str(item.run_id), item.error_detail)
        if isinstance(exc, SoftTimeLimitExceeded):
            raise


def execute_evaluation(
    run_id: str, *, orchestrator: RagOrchestrator | None = None
) -> EvaluationRun:
    """Synchronous entry point for offline checks; Celery uses execute_question separately."""
    run = prepare_evaluation(run_id)
    for item in run.results.filter(status=EvaluationItemStatus.PENDING).order_by("question__code"):
        if not EvaluationRun.objects.filter(pk=run.pk, status=EvaluationRunStatus.RUNNING).exists():
            break
        task_id = str(uuid4())
        EvaluationResult.objects.filter(pk=item.pk).update(
            status=EvaluationItemStatus.QUEUED, task_id=task_id
        )
        execute_question(str(item.pk), task_id, orchestrator=orchestrator)
    run.refresh_from_db()
    return run
