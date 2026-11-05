"""Fronteira de persistência Django ao redor do fluxo RAG do LangChain."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from billiard.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.utils import timezone
from langchain_core.retrievers import BaseRetriever

from rag_tcc_django.rag.contracts import RagOutcome
from rag_tcc_django.rag.evidence import documents_to_sources, related_documents_to_sources
from rag_tcc_django.rag.langchain import RagStages, build_rag_stages
from rag_tcc_django.rag.models import QueryRun, QueryRunStatus
from rag_tcc_django.rag.pipeline import (
    PipelineTerminal,
    RagPipelineState,
    RetrieverFactory,
    build_rag_pipeline,
)
from rag_tcc_django.rag.resilience import root_error, safe_error
from rag_tcc_django.rag.retrieval import DjangoHybridRetriever, RetrievalFilters

logger = logging.getLogger(__name__)

PROCESSING_FAILURE_ANSWER = (
    "Não consegui concluir a resposta devido a uma falha de processamento. "
    "Vou encaminhar a dúvida para atendimento humano."
)


class RagOrchestrator:
    """Registra e executa o fluxo LCEL canônico para uma pergunta do usuário."""

    def __init__(
        self,
        *,
        stages: RagStages | None = None,
        retriever: BaseRetriever | None = None,
        retriever_factory: RetrieverFactory | None = None,
        on_query_started: Callable[[QueryRun], None] | None = None,
    ) -> None:
        if retriever is not None and retriever_factory is not None:
            raise ValueError("Informe retriever ou retriever_factory, não ambos.")
        self._on_query_started = on_query_started
        self._stages = stages
        self._retriever = retriever
        self._configured_factory = retriever_factory

    @property
    def stages(self) -> RagStages:
        if self._stages is None:
            self._stages = build_rag_stages()
        return self._stages

    def _retriever_for(self, filters: RetrievalFilters) -> BaseRetriever:
        if self._configured_factory is not None:
            return self._configured_factory(filters)
        if self._retriever is not None:
            return self._retriever.model_copy(update={"filters": filters})
        return DjangoHybridRetriever(filters=filters)

    def run(
        self,
        question: str,
        *,
        current_message: str | None = None,
        history: list[dict[str, str]] | None = None,
        context: dict[str, object] | None = None,
        conversation_id: str | None = None,
        clarifications_remaining: int | None = None,
        reraise_timeout: bool = True,
    ) -> RagOutcome:
        normalized_question = " ".join(question.split())
        if not normalized_question or len(normalized_question) > 4000:
            raise ValueError("A pergunta deve conter entre 1 e 4000 caracteres.")
        normalized_current_message = " ".join((current_message or normalized_question).split())
        if not normalized_current_message or len(normalized_current_message) > 4000:
            raise ValueError("A mensagem atual deve conter entre 1 e 4000 caracteres.")
        remaining = (
            settings.RAG_MAX_CLARIFICATIONS
            if clarifications_remaining is None
            else clarifications_remaining
        )
        if not 0 <= remaining <= settings.RAG_MAX_CLARIFICATIONS:
            raise ValueError("O orçamento de esclarecimentos é inválido.")

        started = time.monotonic()
        run = QueryRun.objects.create(
            conversation_id=conversation_id,
            question=normalized_question,
            model=settings.CHAT_MODEL,
        )
        active_stage = {"value": "intent_router"}

        def stage_started(stage: str) -> None:
            active_stage["value"] = stage

        def checkpoint(stage: str, state: RagPipelineState) -> None:
            self._checkpoint(run, stage, state)

        try:
            if self._on_query_started is not None:
                self._on_query_started(run)
            pipeline = build_rag_pipeline(
                stages=self.stages,
                retriever_factory=self._retriever_for,
                on_stage_started=stage_started,
                on_checkpoint=checkpoint,
            )
            state = pipeline.invoke(
                {
                    "question": normalized_question,
                    "current_message": normalized_current_message,
                    "history": history or [],
                    "context": context or {},
                    "clarifications_remaining": remaining,
                }
            )
            terminal = state.get("terminal")
            if terminal is None:
                raise RuntimeError("O pipeline LangChain terminou sem decisão.")
            return self._finish(run, started, state, terminal)
        except SoftTimeLimitExceeded as exc:
            outcome = self._fail(run, started, active_stage["value"], exc)
            if reraise_timeout:
                raise
            return outcome
        except Exception as exc:
            return self._fail(run, started, active_stage["value"], exc)

    @staticmethod
    def _checkpoint(run: QueryRun, stage: str, state: RagPipelineState) -> None:
        updates: dict[str, object] = {
            "current_stage": stage[:40],
            "analysis": state.get("trace", {}),
        }
        retrieval = state.get("retrieval")
        if retrieval is not None:
            updates["retrieval"] = documents_to_sources(retrieval["documents"])
        corrected_query = state.get("corrected_query", "")
        if corrected_query:
            updates["corrected_query"] = corrected_query
        QueryRun.objects.filter(pk=run.pk).update(**updates)

    @staticmethod
    def _finish(
        run: QueryRun,
        started: float,
        state: RagPipelineState,
        terminal: PipelineTerminal,
    ) -> RagOutcome:
        duration_ms = int((time.monotonic() - started) * 1000)
        handoff = terminal["handoff"]
        needs_clarification = terminal["needs_clarification"]
        status = (
            QueryRunStatus.CLARIFICATION
            if needs_clarification
            else QueryRunStatus.HANDOFF
            if handoff
            else QueryRunStatus.ANSWERED
        )
        current_stage = (
            "clarification" if needs_clarification else "handoff" if handoff else "answered"
        )
        retrieval = state.get("retrieval")
        retrieved_sources = (
            documents_to_sources(retrieval["documents"]) if retrieval is not None else []
        )
        sources = documents_to_sources(terminal["source_documents"])
        related_sources = related_documents_to_sources(terminal["related_documents"])
        QueryRun.objects.filter(pk=run.pk).update(
            status=status,
            current_stage=current_stage,
            analysis=state.get("trace", {}),
            retrieval=retrieved_sources,
            sources=sources,
            related_sources=related_sources,
            corrected_query=state.get("corrected_query", ""),
            needs_clarification=needs_clarification,
            clarification_question=terminal["clarification_question"],
            answer=terminal["answer"],
            handoff=handoff,
            handoff_reason=terminal["handoff_reason"] or "",
            duration_ms=duration_ms,
            finished_at=timezone.now(),
        )
        return RagOutcome(
            run_id=str(run.pk),
            answer=terminal["answer"],
            citations=terminal["citations"],
            sources=sources,
            related_sources=related_sources,
            handoff=handoff,
            handoff_reason=terminal["handoff_reason"],
            needs_clarification=needs_clarification,
            clarification_question=terminal["clarification_question"] or None,
            duration_ms=duration_ms,
        )

    @staticmethod
    def _fail(
        run: QueryRun,
        started: float,
        active_stage: str,
        exc: Exception,
    ) -> RagOutcome:
        duration_ms = int((time.monotonic() - started) * 1000)
        detail = f"Etapa {active_stage}: {safe_error(exc)}"[:300]
        logger.error(
            "rag_failure query_run=%s %s",
            run.pk,
            detail,
            extra={"persist": True, "correlation_id": str(run.pk)},
        )
        QueryRun.objects.filter(pk=run.pk).update(
            status=QueryRunStatus.FAILED,
            current_stage=f"{active_stage}_failed"[:40],
            handoff=True,
            handoff_reason="orchestration_failure",
            answer=PROCESSING_FAILURE_ANSWER,
            error_code=type(root_error(exc)).__name__[:80],
            error_detail=detail,
            duration_ms=duration_ms,
            finished_at=timezone.now(),
        )
        return RagOutcome(
            run_id=str(run.pk),
            answer=PROCESSING_FAILURE_ANSWER,
            citations=[],
            sources=[],
            handoff=True,
            handoff_reason="orchestration_failure",
            duration_ms=duration_ms,
        )
