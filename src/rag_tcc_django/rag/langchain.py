"""Construção de executáveis LangChain nomeados e tipados para o OpenRouter."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from langchain_core.exceptions import OutputParserException
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import SystemMessage
from langchain_core.runnables import Runnable, RunnableConfig, RunnableLambda
from langchain_openai import ChatOpenAI
from pydantic import ValidationError

from rag_tcc_django.rag.contracts import (
    EvidenceAssessment,
    GroundedAnswer,
    IntentDecision,
    IntentRouterOutput,
    QueryAnalysis,
)
from rag_tcc_django.rag.prompts import (
    ANALYSIS_PROMPT,
    ANSWER_PROMPT,
    ASSESSMENT_PROMPT,
    INTENT_ROUTER_PROMPT,
)
from rag_tcc_django.rag.resilience import call_with_retries, root_error, safe_error

logger = logging.getLogger(__name__)


class ModelConfigurationError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class RagStages:
    router: Runnable[dict[str, Any], IntentDecision]
    analysis: Runnable[dict[str, Any], QueryAnalysis]
    assessment: Runnable[dict[str, Any], EvidenceAssessment]
    answer: Runnable[dict[str, Any], GroundedAnswer]


def build_chat_model() -> BaseChatModel:
    if settings.CHAT_PROVIDER != "openrouter":
        raise ModelConfigurationError("CHAT_PROVIDER must be openrouter for live RAG")
    if not settings.OPENROUTER_API_KEY:
        raise ModelConfigurationError("OPENROUTER_API_KEY is required for live RAG")
    return ChatOpenAI(
        model=settings.CHAT_MODEL,
        api_key=settings.OPENROUTER_API_KEY,
        base_url=settings.OPENROUTER_BASE_URL,
        temperature=settings.CHAT_TEMPERATURE,
        max_completion_tokens=settings.CHAT_MAX_OUTPUT_TOKENS,
        timeout=settings.OPENROUTER_TIMEOUT_SECONDS,
        max_retries=0,
        default_headers={"X-Title": "RAG TCC CTC-UEM"},
        extra_body={
            "provider": {"allow_fallbacks": False},
            "reasoning": {
                "effort": settings.CHAT_REASONING_EFFORT,
                "exclude": True,
            },
        },
    )


def _stage(prompt, model: BaseChatModel, schema, name: str):  # type: ignore[no-untyped-def]
    structured = model.with_structured_output(schema, method="json_schema", strict=True)
    limits = "; ".join(
        f"{field}: no máximo {definition['maxLength']} caracteres"
        for field, definition in schema.model_json_schema()["properties"].items()
        if "maxLength" in definition
    )
    guard = SystemMessage(
        content="Respeite os limites do JSON: " + limits + ". "
        "Use frases curtas nos campos de intenção e justificativa. "
        "Se needs_clarification for false, clarification_question deve ser null. "
        "Se pedir esclarecimento, corrected_query deve ser null. "
        "Inclua apenas os campos definidos no esquema desta etapa."
    )

    def invoke(value, config: RunnableConfig):  # type: ignore[no-untyped-def]
        messages = [*prompt.invoke(value, config=config).to_messages(), guard]
        try:
            return call_with_retries(lambda: structured.invoke(messages, config=config), stage=name)
        except (ValidationError, OutputParserException) as exc:
            if not isinstance(root_error(exc), ValidationError):
                raise
            diagnostic = safe_error(exc)
            logger.warning(
                "rag_validation_retry stage=%s diagnostic=%s",
                name,
                diagnostic,
                extra={"persist": True},
            )
            messages.append(
                SystemMessage(
                    content=(
                        "A saída anterior violou o contrato: " + diagnostic + ". "
                        "Gere novamente o JSON com as mesmas evidências. Reduza campos longos, "
                        "respeite os limites em caracteres e mantenha as regras de esclarecimento."
                    )
                )
            )
            # Exactly one repair; a second invalid output still fails the question.
            return call_with_retries(lambda: structured.invoke(messages, config=config), stage=name)

    return RunnableLambda(invoke).with_config({"run_name": name, "tags": ["rag-tcc-django", name]})


def build_rag_stages(model: BaseChatModel | None = None) -> RagStages:
    chat = model or build_chat_model()
    return RagStages(
        router=(
            _stage(INTENT_ROUTER_PROMPT, chat, IntentRouterOutput, "intent_router")
            | RunnableLambda(
                lambda value: (
                    value
                    if isinstance(value, IntentRouterOutput)
                    else IntentRouterOutput.model_validate(value)
                ).to_decision()
            )
        ).with_config(
            {"run_name": "normalize_intent_router", "tags": ["rag-tcc-django", "intent"]}
        ),
        analysis=_stage(ANALYSIS_PROMPT, chat, QueryAnalysis, "query_analysis"),
        assessment=_stage(
            ASSESSMENT_PROMPT,
            chat,
            EvidenceAssessment,
            "evidence_assessment",
        ),
        answer=_stage(ANSWER_PROMPT, chat, GroundedAnswer, "grounded_answer"),
    )
