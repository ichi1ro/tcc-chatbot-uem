"""Triagem conversacional determinística e sem consumo de tokens."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from rag_tcc_django.channels.models import AudienceType, Conversation, CourseLevel
from rag_tcc_django.taxonomy import (
    CENTER_CODES,
    PROGRAM_CODES,
    center_for_program,
    normalize_center,
    normalize_program,
    programs_for_center,
)

SUPPORTED_PROGRAMS = frozenset(PROGRAM_CODES)
AUTOMATION_NOTICE = (
    "Olá! Este é um atendimento automatizado da pós-graduação da UEM. As respostas "
    "são geradas a partir de documentos oficiais, indicam as fontes consultadas e não "
    "constituem decisão oficial da secretaria ou da coordenação. Não envie dados "
    "pessoais sensíveis. Quando necessário, a conversa será encaminhada a um atendente, "
    "e você também pode pedir para falar com uma pessoa a qualquer momento, por exemplo "
    'escrevendo "quero falar com um atendente".'
)
_QUESTIONS = {
    "audience_type": "Qual é sua relação com a UEM?",
    "center": "Qual centro da UEM está relacionado à sua dúvida ou ao seu vínculo?",
    "program": "Qual programa de pós-graduação está relacionado à sua dúvida ou vínculo?",
    "course": "Sua dúvida ou vínculo é de mestrado ou doutorado?",
    "entry_year": "Qual foi o seu ano de ingresso?",
}
_GUIDANCE = {
    "audience_type": (
        " Responda com uma opção: 1 — Aluno atual; 2 — Ex-aluno; "
        "3 — Interessado em ingressar; 4 — Público externo."
    ),
    "center": " Informe uma das siglas: " + ", ".join(CENTER_CODES) + ".",
    "course": " Responda mestrado ou doutorado.",
    "entry_year": " Informe um ano com quatro dígitos.",
}
_INITIAL_QUESTION_MARKERS = (
    "como ",
    "qual ",
    "quais ",
    "quando ",
    "onde ",
    "por que ",
    "porque ",
    "posso ",
    "pode ",
    "preciso ",
    "devo ",
    "queria saber",
    "gostaria de saber",
    "tenho uma duvida",
    "duvida sobre",
)
_NON_QUESTION_GREETINGS = frozenset(
    {
        "oi",
        "ola",
        "bom dia",
        "boa tarde",
        "boa noite",
        "oi tudo bem",
        "ola tudo bem",
        "tudo bem",
    }
)


@dataclass(frozen=True, slots=True)
class TriageProfile:
    audience_type: str | None = None
    center: str | None = None
    program: str | None = None
    course: str | None = None
    entry_year: int | None = None

    @classmethod
    def from_conversation(cls, conversation: Conversation) -> TriageProfile:
        audience_type = conversation.audience_type
        if not audience_type and conversation.is_uem_student is not None:
            audience_type = (
                AudienceType.CURRENT_STUDENT
                if conversation.is_uem_student
                else AudienceType.EXTERNAL
            )
        return cls(
            audience_type=audience_type or None,
            center=conversation.center or center_for_program(conversation.program) or None,
            program=conversation.program or None,
            course=conversation.course or None,
            entry_year=conversation.entry_year,
        )

    @property
    def missing_fields(self) -> tuple[str, ...]:
        if self.audience_type not in AudienceType.values:
            return ("audience_type",)
        center = normalize_center(self.center) or center_for_program(self.program)
        program = normalize_program(self.program)
        program_matches_center = bool(program and center_for_program(program) == center)
        required_fields = ["center"]
        if self.audience_type != AudienceType.EXTERNAL:
            if not center or programs_for_center(center):
                required_fields.append("program")
            required_fields.append("course")
        if self.audience_type in {
            AudienceType.CURRENT_STUDENT,
            AudienceType.FORMER_STUDENT,
        }:
            required_fields.append("entry_year")
        missing: list[str] = []
        for field in required_fields:
            if field == "center":
                value = center
            elif field == "program":
                value = program if program_matches_center else ""
            else:
                value = getattr(self, field)
            if value is None or value == "":
                missing.append(field)
        return tuple(missing)

    @property
    def is_complete(self) -> bool:
        return not self.missing_fields

    @property
    def is_uem_student(self) -> bool | None:
        if self.audience_type not in AudienceType.values:
            return None
        return self.audience_type == AudienceType.CURRENT_STUDENT

    def as_context(self) -> dict[str, object]:
        center = normalize_center(self.center) or center_for_program(self.program)
        program = normalize_program(self.program)
        if center_for_program(program) != center:
            program = ""
        return {
            "audience_type": self.audience_type,
            "is_uem_student": self.is_uem_student,
            "center": center or None,
            "program": program or None,
            "course": self.course,
            "entry_year": self.entry_year,
            "complete": self.is_complete,
        }


@dataclass(frozen=True, slots=True)
class TriageOutcome:
    profile: TriageProfile
    response: str
    reason: str
    accepted: bool
    completed: bool


def is_substantive_initial_question(message: str) -> bool:
    """Reconhece uma pergunta inicial real sem gastar tokens com classificação."""
    normalized = _fold_text(message)
    if not normalized or normalized in _NON_QUESTION_GREETINGS:
        return False
    if "?" in message:
        return len(normalized.split()) >= 2
    padded = f"{normalized} "
    return any(marker in padded for marker in _INITIAL_QUESTION_MARKERS)


def advance_triage(
    profile: TriageProfile,
    message: str,
    *,
    current_year: int | None = None,
) -> TriageOutcome:
    missing_before = profile.missing_fields
    if not missing_before:
        raise ValueError("triage profile is already complete")
    expected_field = missing_before[0]
    parsed = _parse_field(
        expected_field,
        message,
        profile=profile,
        current_year=current_year or datetime.now(UTC).year,
    )
    if parsed is None:
        initial = expected_field == "audience_type"
        return TriageOutcome(
            profile=profile,
            response=_question(
                expected_field,
                profile=profile,
                initial=initial,
                invalid=not initial,
            ),
            reason=(
                "triage_started_from_message" if initial else f"triage_invalid_{expected_field}"
            ),
            accepted=False,
            completed=False,
        )

    updated = replace(profile, **{expected_field: parsed})
    if updated.is_complete:
        return TriageOutcome(
            profile=updated,
            response=(
                "Triagem concluída. Agora envie sua dúvida sobre as regras do seu "
                "centro ou programa de pós-graduação."
            ),
            reason="triage_completed",
            accepted=True,
            completed=True,
        )
    next_field = updated.missing_fields[0]
    return TriageOutcome(
        profile=updated,
        response=_question(next_field, profile=updated),
        reason=f"triage_missing_{next_field}",
        accepted=True,
        completed=False,
    )


def _question(
    field: str,
    *,
    profile: TriageProfile | None = None,
    initial: bool = False,
    invalid: bool = False,
) -> str:
    question = _QUESTIONS[field]
    if initial:
        question = f"Para começar: {question[0].lower()}{question[1:]}"
    elif invalid:
        question = f"Não consegui identificar essa resposta. {question}"
    return f"{question}{_guidance(field, profile)}"


def _guidance(field: str, profile: TriageProfile | None) -> str:
    if field != "program":
        return _GUIDANCE[field]
    center = normalize_center(profile.center if profile else "")
    programs = programs_for_center(center)
    if not programs:
        return " Informe a sigla oficial do programa."
    return f" Para o {center}, informe uma das siglas: {', '.join(programs)}."


def _parse_field(
    field: str,
    message: str,
    *,
    profile: TriageProfile,
    current_year: int,
) -> object | None:
    if field == "audience_type":
        return _parse_audience_type(message)
    if field == "center":
        return _parse_center(message)
    if field == "program":
        return _parse_program(message, center=profile.center)
    if field == "course":
        return _parse_course(message)
    if field == "entry_year":
        return _parse_entry_year(message, current_year=current_year)
    raise ValueError(f"unsupported triage field: {field}")


def _parse_audience_type(message: str) -> str | None:
    normalized = _fold_text(message)
    numbered = {
        "1": AudienceType.CURRENT_STUDENT,
        "2": AudienceType.FORMER_STUDENT,
        "3": AudienceType.PROSPECTIVE_STUDENT,
        "4": AudienceType.EXTERNAL,
    }
    first_token = normalized.split(maxsplit=1)[0] if normalized else ""
    if first_token in numbered:
        return numbered[first_token]
    if any(
        marker in normalized
        for marker in (
            "quero ingressar",
            "pretendo ingressar",
            "quero entrar",
            "interessado em ingressar",
            "interessada em ingressar",
            "futuro aluno",
            "futura aluna",
        )
    ) or normalized in {"interessado", "interessada", "candidato", "candidata"}:
        return AudienceType.PROSPECTIVE_STUDENT
    if normalized.startswith(
        (
            "ex aluno",
            "ex aluna",
            "fui aluno",
            "fui aluna",
            "ja fui aluno",
            "ja fui aluna",
            "estudei na uem",
        )
    ) or normalized in {"egresso", "egressa"}:
        return AudienceType.FORMER_STUDENT
    if normalized in {
        "publico externo",
        "externo",
        "externa",
        "visitante",
        "sem vinculo",
        "nao tenho vinculo",
        "nenhum vinculo",
    }:
        return AudienceType.EXTERNAL
    if (
        normalized in {"sim", "s", "sou", "aluno atual", "aluna atual"}
        or normalized.startswith("sim ")
        or normalized.startswith(
            (
                "sou aluno",
                "sou aluna",
                "sou discente",
                "sou da uem",
                "estudo na uem",
                "estudante atual",
            )
        )
    ):
        return AudienceType.CURRENT_STUDENT
    return None


def _parse_program(message: str, *, center: str | None) -> str | None:
    tokens = set(re.findall(r"[A-Z0-9]+", _fold_text(message).upper()))
    if "PPGCC" in tokens:
        tokens.add("PCC")
    programs = programs_for_center(center)
    allowed = frozenset(programs) if programs else SUPPORTED_PROGRAMS
    matches = tokens.intersection(allowed)
    return next(iter(matches)) if len(matches) == 1 else None


def _parse_center(message: str) -> str | None:
    normalized = normalize_center(message)
    if normalized:
        return normalized
    tokens = set(re.findall(r"[A-Z0-9]+", _fold_text(message).upper()))
    matches = tokens.intersection(CENTER_CODES)
    return next(iter(matches)) if len(matches) == 1 else None


def _parse_course(message: str) -> str | None:
    tokens = set(re.findall(r"[a-z0-9]+", _fold_text(message)))
    masters = bool(tokens.intersection({"mestrado", "mestre", "masters"}))
    doctorate = bool(tokens.intersection({"doutorado", "doutor", "doctorate"}))
    if masters == doctorate:
        return None
    return CourseLevel.MASTERS if masters else CourseLevel.DOCTORATE


def _parse_entry_year(message: str, *, current_year: int) -> int | None:
    years = {
        int(value)
        for value in re.findall(r"(?<!\d)(\d{4})(?!\d)", message)
        if 1950 <= int(value) <= current_year + 1
    }
    return next(iter(years)) if len(years) == 1 else None


def _fold_text(message: str) -> str:
    normalized = " ".join(message.split()).casefold()
    decomposed = unicodedata.normalize("NFKD", normalized)
    without_marks = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    return re.sub(r"[^a-z0-9]+", " ", without_marks).strip()
