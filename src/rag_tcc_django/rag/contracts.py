"""Contratos tipados em cada fronteira do LangChain e da recuperação."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IntentRouterOutput(StrictModel):
    """Formato voltado ao provedor, normalizado antes de entrar no fluxo de domínio."""

    route: Literal["rag", "clarify", "smalltalk", "reject", "human"]
    reason: str = Field(min_length=1, max_length=1000)
    clarification_question: str | None = Field(default=None, max_length=2000)

    def to_decision(self) -> IntentDecision:
        reason = " ".join(self.reason.split())[:200]
        question = " ".join((self.clarification_question or "").split())[:500]
        if self.route == "clarify":
            question = question or "Você pode detalhar a sua dúvida institucional?"
        else:
            question = ""
        return IntentDecision(
            route=self.route,
            reason=reason or "Decisão do roteador sem justificativa.",
            clarification_question=question or None,
        )


class IntentDecision(StrictModel):
    route: Literal["rag", "clarify", "smalltalk", "reject", "human"]
    reason: str = Field(min_length=1, max_length=200)
    clarification_question: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_route(self) -> IntentDecision:
        question = " ".join((self.clarification_question or "").split())
        if self.route == "clarify" and not question:
            raise ValueError("clarification_question is required for clarify route")
        if self.route != "clarify" and question:
            raise ValueError("clarification_question is only allowed for clarify route")
        self.clarification_question = question or None
        return self


class QueryAnalysis(StrictModel):
    normalized_query: str = Field(min_length=1, max_length=1000)
    intent: str = Field(min_length=1, max_length=120)
    target_scope: Literal["affiliation", "university", "center", "program"] = "affiliation"
    center: str | None = Field(default=None, max_length=40)
    program: str | None = Field(default=None, max_length=120)
    course: str | None = Field(default=None, max_length=40)
    needs_clarification: bool = False
    clarification_question: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_clarification(self) -> QueryAnalysis:
        return _validate_clarification_contract(self)


class EvidenceAssessment(StrictModel):
    sufficient: bool
    reason: str = Field(min_length=1, max_length=300)
    corrected_query: str | None = Field(default=None, max_length=1000)
    needs_clarification: bool = False
    clarification_question: str | None = Field(default=None, max_length=500)
    related_source_ids: list[str] = Field(default_factory=list, max_length=12)
    limitation: str = Field(default="", max_length=400)

    @field_validator("corrected_query")
    @classmethod
    def normalize_correction(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = " ".join(value.split())
        return normalized or None

    @model_validator(mode="after")
    def validate_clarification(self) -> EvidenceAssessment:
        if self.needs_clarification and self.corrected_query:
            raise ValueError("clarification and corrected query are mutually exclusive")
        return _validate_clarification_contract(self)


class GroundedAnswer(StrictModel):
    answer: str = Field(min_length=1, max_length=4000)
    citations: list[str] = Field(default_factory=list, max_length=12)
    handoff: bool = False
    handoff_reason: str | None = Field(default=None, max_length=200)

    @field_validator("citations")
    @classmethod
    def unique_citations(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            normalized = value.strip()
            if normalized and normalized not in cleaned:
                cleaned.append(normalized)
        return cleaned


class RagOutcome(StrictModel):
    run_id: str
    answer: str
    citations: list[str]
    sources: list[dict[str, object]]
    related_sources: list[dict[str, object]] = Field(default_factory=list, max_length=3)
    handoff: bool
    handoff_reason: str | None = None
    needs_clarification: bool = False
    clarification_question: str | None = None
    duration_ms: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_clarification(self) -> RagOutcome:
        _validate_clarification_contract(self)
        if self.needs_clarification and (self.handoff or self.citations or self.sources):
            raise ValueError("clarification cannot be a handoff or contain sources")
        return self


def _validate_clarification_contract(model):  # type: ignore[no-untyped-def]
    question = " ".join((model.clarification_question or "").split())
    if model.needs_clarification and not question:
        raise ValueError("clarification_question is required")
    if not model.needs_clarification and question:
        raise ValueError("clarification_question requires needs_clarification")
    model.clarification_question = question or None
    return model
