"""Composição LCEL tipada para o fluxo institucional limitado de RAG."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable
from typing import Any, TypedDict, cast

from langchain_core.documents import Document
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import (
    Runnable,
    RunnableBranch,
    RunnableConfig,
    RunnableLambda,
)
from pydantic import BaseModel

from rag_tcc_django.channels.models import AudienceType
from rag_tcc_django.rag.contracts import (
    EvidenceAssessment,
    GroundedAnswer,
    IntentDecision,
    QueryAnalysis,
)
from rag_tcc_django.rag.evidence import document_source_id, documents_to_prompt
from rag_tcc_django.rag.langchain import RagStages
from rag_tcc_django.rag.retrieval import (
    NoCompatibleActiveIndex,
    RetrievalFilters,
)
from rag_tcc_django.taxonomy import (
    CENTER_NAMES,
    INSTITUTIONAL_SCOPE_CENTER,
    INSTITUTIONAL_SCOPE_PROGRAM,
    INSTITUTIONAL_SCOPE_UNIVERSITY,
    center_for_program,
    normalize_center,
    normalize_course,
    normalize_program,
    programs_for_center,
)

SAFE_HANDOFF_ANSWER = (
    "Não encontrei evidências institucionais suficientes para responder com segurança. "
    "Vou encaminhar a dúvida para atendimento humano."
)
OUT_OF_SCOPE_ANSWER = (
    "Não consigo ajudar com esse assunto. Posso responder dúvidas sobre normas, cursos e "
    "procedimentos de pós-graduação da UEM."
)
SMALLTALK_ANSWER = (
    "Estou à disposição para ajudar com normas, cursos e procedimentos de pós-graduação da UEM."
)
HUMAN_REQUEST_ANSWER = (
    "Certo! Vou encaminhar sua conversa para um atendente humano da pós-graduação. "
    "Aguarde: a resposta virá por aqui."
)
NO_EVIDENCE_CLARIFICATION = (
    "Não encontrei documentos com essa formulação. Você pode explicar como a dúvida se "
    "relaciona à UEM, ao centro ou ao programa de pós-graduação?"
)


class RetrievalBatch(TypedDict):
    reason: str
    documents: list[Document]


class PipelineTerminal(TypedDict):
    answer: str
    citations: list[str]
    source_documents: list[Document]
    related_documents: list[Document]
    handoff: bool
    handoff_reason: str | None
    needs_clarification: bool
    clarification_question: str


class RagPipelineState(TypedDict, total=False):
    question: str
    current_message: str
    context: dict[str, object]
    context_json: str
    history: list[BaseMessage]
    clarifications_remaining: int
    trace: dict[str, Any]
    intent: IntentDecision
    analysis: QueryAnalysis
    retrieval_filters: RetrievalFilters
    query: str
    retrieval: RetrievalBatch
    assessment: EvidenceAssessment
    corrected_query: str
    grounded_answer: GroundedAnswer
    terminal: PipelineTerminal


RetrieverFactory = Callable[[RetrievalFilters], BaseRetriever]
StageStarted = Callable[[str], None]
StageCheckpoint = Callable[[str, RagPipelineState], None]


def _typed[T: BaseModel](value: object, schema: type[T]) -> T:
    return value if isinstance(value, schema) else schema.model_validate(value)


def _context_json(context: dict[str, object]) -> str:
    return json.dumps(context, ensure_ascii=False, sort_keys=True)[:4000]


def _triage_is_complete(context: dict[str, object]) -> bool:
    triage = context.get("triage")
    if not isinstance(triage, dict):
        return False
    audience_type = str(triage.get("audience_type") or "")
    if audience_type not in AudienceType.values:
        legacy_student = triage.get("is_uem_student")
        if isinstance(legacy_student, bool):
            audience_type = (
                AudienceType.CURRENT_STUDENT if legacy_student else AudienceType.EXTERNAL
            )
    entry_year = triage.get("entry_year")
    program = normalize_program(triage.get("program"))
    center = normalize_center(triage.get("center")) or center_for_program(program)
    program_complete = bool(
        program and center_for_program(program) == center
    ) or not programs_for_center(center)
    explicitly_complete = triage.get("complete") is True
    if not audience_type:
        return bool(
            explicitly_complete
            and center
            and program_complete
            and normalize_course(triage.get("course"))
        )
    if audience_type == AudienceType.EXTERNAL:
        return bool(center)
    base_complete = bool(center and program_complete and normalize_course(triage.get("course")))
    if audience_type == AudienceType.PROSPECTIVE_STUDENT:
        return base_complete
    return bool(
        base_complete
        and audience_type in {AudienceType.CURRENT_STUDENT, AudienceType.FORMER_STUDENT}
        and isinstance(entry_year, int)
        and not isinstance(entry_year, bool)
        and 1950 <= entry_year <= 2200
    )


def _clarification_repeats_triage(
    intent: IntentDecision,
    context: dict[str, object],
) -> bool:
    """Identifica perguntas cuja resposta já está no perfil validado."""
    if intent.route != "clarify" or not intent.clarification_question:
        return False
    return _asks_known_profile(intent.clarification_question, context)


# Vocabulário das perguntas de perfil. A checagem é por palavras: pegar o que o
# modelo costuma escrever, sem prometer reconhecer qualquer formulação.
AUDIENCE_WORDS = frozenset(
    {
        "aluno",
        "aluna",
        "alunos",
        "estudante",
        "discente",
        "matriculado",
        "matriculada",
        "regular",
        "cursando",
        "ingressando",
        "ingressar",
        "egresso",
        "egressa",
        "formado",
        "formada",
        "vinculo",
        "publico",
        "interessado",
        "interessada",
        "candidato",
        "candidata",
        "externo",
        "externa",
    }
)
COURSE_WORDS = frozenset({"mestrado", "doutorado", "curso", "nivel", "mestrando", "doutorando"})
ENTRY_WORDS = frozenset({"ingresso", "ingressou", "entrada", "entrou", "comecou", "iniciou"})


def _asks_known_profile(question: str, context: dict[str, object]) -> bool:
    """Indica se a pergunta pede um dado de perfil que a triagem já registrou."""
    triage = context.get("triage")
    if not isinstance(triage, dict) or not _triage_is_complete(context):
        return False
    folded = "".join(
        character
        for character in unicodedata.normalize("NFKD", question.casefold())
        if not unicodedata.combining(character)
    )
    words = set(re.findall(r"\w+", folded))
    program = normalize_program(triage.get("program"))
    center = normalize_center(triage.get("center")) or center_for_program(program)
    asks = {
        # O público (aluno, ex-aluno, interessado, externo) é sempre registrado.
        "audience": bool(words & AUDIENCE_WORDS) or "relacao com a uem" in folded,
        # A sigla sozinha não basta: "há regra específica do PCC?" menciona o programa,
        # mas não pergunta qual é.
        "program": "programa" in words,
        "center": "centro" in words,
        "course": bool(words & COURSE_WORDS),
        "entry_year": "turma" in words
        or ("ano" in words and bool(words & ENTRY_WORDS))
        or ("quando" in words and bool(words & {"entrou", "ingressou", "comecou"})),
    }
    known = {
        "audience": True,
        "program": bool(program),
        "center": bool(center),
        "course": bool(normalize_course(triage.get("course"))),
        "entry_year": isinstance(triage.get("entry_year"), int),
    }
    return any(asks[field] and known[field] for field in asks)


def _apply_assessment_policy(
    state: RagPipelineState,
    checkpoint: StageCheckpoint,
    stage: str,
) -> RagPipelineState:
    """Descarta a pergunta de um dado que a triagem já tem, sem mudar o julgamento.

    Com evidência suficiente, a conversa segue para a resposta; sem ela, para o
    encaminhamento, como faria sem a pergunta.
    """
    assessment = state["assessment"]
    question = assessment.clarification_question or ""
    if not assessment.needs_clarification or not _asks_known_profile(question, state["context"]):
        return state
    updated_assessment = assessment.model_copy(
        update={
            "needs_clarification": False,
            "clarification_question": None,
            "corrected_query": None,
        }
    )
    updated = cast(
        RagPipelineState,
        {
            **state,
            "assessment": updated_assessment,
            "trace": {
                **state["trace"],
                f"{stage}_policy": {
                    "decision": "skip_question_about_known_profile",
                    "discarded_question": question,
                },
            },
        },
    )
    checkpoint(stage, updated)
    return updated


def _auditable_context(context: dict[str, object]) -> dict[str, object]:
    audit: dict[str, object] = {}
    triage = context.get("triage")
    if isinstance(triage, dict):
        profile = {
            key: triage.get(key)
            for key in (
                "audience_type",
                "is_uem_student",
                "center",
                "program",
                "course",
                "entry_year",
                "complete",
            )
        }
        profile["center"] = (
            normalize_center(profile.get("center"))
            or center_for_program(profile.get("program"))
            or None
        )
        audit["triage"] = profile | {"verified_complete": _triage_is_complete(context)}
    investigation = context.get("investigation")
    if isinstance(investigation, dict):
        audit["investigation"] = {
            key: investigation.get(key) for key in ("attempts_used", "attempts_remaining")
        }
    return audit


def _history_messages(value: object) -> list[BaseMessage]:
    if not isinstance(value, (list, tuple)):
        return []
    messages: list[BaseMessage] = []
    for item in value:
        if isinstance(item, BaseMessage):
            if isinstance(item, (HumanMessage, AIMessage)):
                messages.append(item)
            continue
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "")).strip().lower()
        content = " ".join(str(item.get("content", "")).split())
        if not content:
            continue
        if role in {"user", "human"}:
            messages.append(HumanMessage(content=content))
        elif role in {"assistant", "ai"}:
            messages.append(AIMessage(content=content))
    return messages


def _initialize(value: dict[str, object]) -> RagPipelineState:
    context = value.get("context")
    context = context if isinstance(context, dict) else {}
    question = str(value["question"])
    current_message = str(value.get("current_message") or question)
    return {
        "question": question,
        "current_message": current_message,
        "context": context,
        "context_json": _context_json(context),
        "history": _history_messages(value.get("history")),
        "clarifications_remaining": max(0, int(value.get("clarifications_remaining", 0))),
        "trace": {
            "input_context": _auditable_context(context),
            "input_turn": {"current_message": current_message},
        },
        "corrected_query": "",
    }


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    without_accents = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    return " ".join(re.findall(r"\w+", without_accents))


_ATTENDANT = r"(?:atendente|humano|humana|pessoa|servidor|servidora|alguem)"
_HUMAN_REQUEST_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"\batendimento humano\b",
        r"\batendente humano\b",
        r"\bpessoa (?:real|de verdade)\b",
        r"\b(?:falar|conversar)\s+com\s+(?:um |uma |o |a |algum |alguma )?"
        r"(?:atendente|humano|humana|pessoa|servidor|servidora|alguem|"
        r"secretaria|coordenacao|coordenador|coordenadora)\b",
        r"\b(?:quero|queria|gostaria de|preciso de|prefiro|pode chamar|chama)\s+"
        r"(?:um |uma |o |a )?" + _ATTENDANT + r"\b",
        r"\b(?:me\s+)?(?:passa|passe|transfere|transfira|encaminha|encaminhe)\s+"
        r"(?:me\s+)?(?:para|pra|pro|com)\s+(?:um |uma |o |a )?"
        + r"(?:atendente|humano|humana|pessoa|servidor|servidora|secretaria|coordenacao)\b",
    )
)


def requests_human_attendant(message: str) -> bool:
    """Reconhece, sem consultar o modelo, um pedido explícito de atendimento humano.

    Usado só para liberar o contato da triagem determinística; depois dela, quem decide
    é a rota `human` do roteador de intenção.
    """
    folded = _fold(message)
    if folded in {"atendente", "humano", "atendimento", "atendimento humano"}:
        return True
    return any(pattern.search(folded) for pattern in _HUMAN_REQUEST_PATTERNS)


def _human_request_handoff(state: RagPipelineState) -> RagPipelineState:
    return _terminal(
        state,
        answer=HUMAN_REQUEST_ANSWER,
        handoff=True,
        handoff_reason="user_requested_human",
    )


def _stage_start(name: str, observer: StageStarted) -> Runnable:
    def start(state: RagPipelineState) -> RagPipelineState:
        observer(name)
        return state

    return RunnableLambda(start).with_config(
        {"run_name": f"start_{name}", "tags": ["rag-tcc-django", "stage-start"]}
    )


def _record_model(
    *,
    state_key: str,
    trace_key: str,
    schema: type[BaseModel],
    stage: str,
    checkpoint: StageCheckpoint,
) -> Runnable:
    def record(state: RagPipelineState) -> RagPipelineState:
        typed = _typed(state[state_key], schema)  # type: ignore[type-var]
        updated = dict(state)
        updated[state_key] = typed
        updated["trace"] = {**state["trace"], trace_key: typed.model_dump()}
        result = cast(RagPipelineState, updated)
        checkpoint(stage, result)
        return result

    return RunnableLambda(record).with_config(
        {"run_name": f"record_{stage}", "tags": ["rag-tcc-django", "checkpoint"]}
    )


def _assign_in_main_thread(key: str, runnable: Runnable) -> Runnable:
    """Equivale a RunnablePassthrough.assign, mas sem o pool de threads do LangChain.

    O RunnablePassthrough.assign executa o passo em outra thread. O aviso de tempo
    esgotado do Celery chega só à thread principal, que então espera a outra terminar a
    chamada ao provedor; passados os 5 s até a interrupção forçada, o processo era
    morto sem responder ao contato.
    """

    def assign(state: RagPipelineState, config: RunnableConfig) -> RagPipelineState:
        return cast(RagPipelineState, {**state, key: runnable.invoke(state, config=config)})

    return RunnableLambda(assign)


def _model_stage(
    *,
    stage: str,
    state_key: str,
    trace_key: str,
    input_builder: Callable[[RagPipelineState], dict[str, object]],
    runnable: Runnable,
    schema: type[BaseModel],
    started: StageStarted,
    checkpoint: StageCheckpoint,
) -> Runnable:
    assigned = _assign_in_main_thread(
        state_key,
        RunnableLambda(input_builder)
        | runnable
        | RunnableLambda(lambda value: _typed(value, schema)),
    )
    return (
        _stage_start(stage, started)
        | assigned
        | _record_model(
            state_key=state_key,
            trace_key=trace_key,
            schema=schema,
            stage=stage,
            checkpoint=checkpoint,
        )
    ).with_config({"run_name": stage, "tags": ["rag-tcc-django", "rag-stage"]})


def _retrieval_filters(
    context: dict[str, object],
    analysis: QueryAnalysis,
    *,
    question: str,
    current_message: str,
) -> RetrievalFilters:
    triage = context.get("triage")
    triage = triage if isinstance(triage, dict) else {}
    # O perfil só restringe a busca de alunos atuais. Para ex-alunos, interessados e
    # público externo vale o que a pergunta cita; sem citação, a busca cobre o centro
    # inteiro, com os documentos dos programas dele.
    broad_profile = triage.get("audience_type") in {
        AudienceType.FORMER_STUDENT,
        AudienceType.PROSPECTIVE_STUDENT,
        AudienceType.EXTERNAL,
    }
    affiliation_program = normalize_program(triage.get("program"))
    affiliation_center = normalize_center(triage.get("center")) or center_for_program(
        affiliation_program
    )
    searchable = " ".join((question, current_message))
    folded = "".join(
        character
        for character in unicodedata.normalize("NFKD", searchable.casefold())
        if not unicodedata.combining(character)
    )
    tokens = set(re.findall(r"[A-Z0-9]+", folded.upper()))
    analyzed_program = normalize_program(analysis.program)
    mentioned_programs = {normalize_program(token) for token in tokens} - {""}
    explicit_program = analyzed_program if analyzed_program in mentioned_programs else ""
    if not explicit_program and len(mentioned_programs) == 1:
        # A sigla escrita pelo usuário vale mesmo quando a análise do modelo a omite.
        explicit_program = next(iter(mentioned_programs))
    analyzed_center = normalize_center(analysis.center)
    center_name = CENTER_NAMES.get(analyzed_center, "")
    center_named = bool(
        analyzed_center
        and (
            analyzed_center in tokens
            or (
                center_name
                and "".join(
                    character
                    for character in unicodedata.normalize("NFKD", center_name.casefold())
                    if not unicodedata.combining(character)
                )
                in folded
            )
        )
    )
    explicit_center = center_for_program(explicit_program) or (
        analyzed_center if center_named else ""
    )
    university_named = "UEM" in tokens or "universidade estadual de maringa" in folded
    analyzed_course = normalize_course(analysis.course)
    explicit_course = (
        analyzed_course
        if {
            "masters": "MESTRADO",
            "doctorate": "DOUTORADO",
        }.get(analyzed_course)
        in tokens
        else ""
    )

    if analysis.target_scope == INSTITUTIONAL_SCOPE_UNIVERSITY and university_named:
        target_scope = INSTITUTIONAL_SCOPE_UNIVERSITY
        target_center = ""
        target_program = ""
    elif explicit_program:
        target_program = explicit_program or affiliation_program
        target_center = center_for_program(target_program) or explicit_center or affiliation_center
        target_scope = INSTITUTIONAL_SCOPE_PROGRAM if target_program else INSTITUTIONAL_SCOPE_CENTER
    elif explicit_center:
        target_scope = INSTITUTIONAL_SCOPE_CENTER
        target_center = explicit_center or affiliation_center or "CTC"
        target_program = ""
    elif affiliation_program and not broad_profile:
        target_scope = INSTITUTIONAL_SCOPE_PROGRAM
        target_center = center_for_program(affiliation_program)
        target_program = affiliation_program
    else:
        target_scope = INSTITUTIONAL_SCOPE_CENTER
        target_center = affiliation_center or "CTC"
        target_program = ""

    return RetrievalFilters(
        institutional_scope=target_scope,
        center=target_center,
        program=target_program,
        course=explicit_course
        or ("" if broad_profile else normalize_course(triage.get("course"))),
    ).normalized()


def _prepare_analysis(
    state: RagPipelineState,
    checkpoint: StageCheckpoint,
) -> RagPipelineState:
    model_analysis = state["analysis"]
    analysis = model_analysis.model_copy(
        update={"needs_clarification": False, "clarification_question": None}
    )
    filters = _retrieval_filters(
        state["context"],
        analysis,
        question=state["question"],
        current_message=state["current_message"],
    )
    trace = {**state["trace"], "retrieval_filters": filters.to_dict()}
    if model_analysis.needs_clarification:
        trace["analysis_policy"] = {
            "decision": "retrieve_before_clarifying",
            "reason": "A consulta normalizada deve ser testada antes de pedir mais contexto.",
        }
    updated = cast(
        RagPipelineState,
        {
            **state,
            "analysis": analysis,
            "retrieval_filters": filters,
            "query": analysis.normalized_query,
            "trace": trace,
        },
    )
    checkpoint("analysis", updated)
    return updated


def _apply_intent_policy(
    state: RagPipelineState,
    checkpoint: StageCheckpoint,
) -> RagPipelineState:
    model_intent = state["intent"]
    triage_complete = _triage_is_complete(state["context"])
    if not triage_complete or not _clarification_repeats_triage(model_intent, state["context"]):
        checkpoint("intent_router", state)
        return state
    intent = IntentDecision(
        route="rag",
        reason=(
            "Perfil de triagem completo; recuperar evidências antes de solicitar novo contexto."
        ),
    )
    updated = cast(
        RagPipelineState,
        {
            **state,
            "intent": intent,
            "trace": {
                **state["trace"],
                "intent_router_model": model_intent.model_dump(),
                "intent_router": intent.model_dump(),
                "intent_policy": {
                    "decision": "retrieve_before_redundant_clarification",
                    "triage_complete": triage_complete,
                },
            },
        },
    )
    checkpoint("intent_router", updated)
    return updated


def _retrieve(
    state: RagPipelineState,
    *,
    retriever_factory: RetrieverFactory,
) -> RetrievalBatch:
    filters = state["retrieval_filters"]
    retriever = retriever_factory(filters)
    try:
        documents = retriever.invoke(
            state["query"],
            config={
                "run_name": "django_pgvector_fts_hybrid_retrieval",
                "tags": ["rag-tcc-django", "retrieval", "pgvector", "fts", "rrf"],
                "metadata": filters.to_dict(),
            },
        )
    except NoCompatibleActiveIndex:
        return {"reason": "no_compatible_active_index", "documents": []}
    if not all(isinstance(document, Document) for document in documents):
        raise TypeError("O retriever LangChain retornou um documento inválido.")
    return {
        "reason": "ok" if documents else "no_evidence",
        "documents": list(documents),
    }


def _retrieval_stage(
    *,
    stage: str,
    retriever_factory: RetrieverFactory,
    started: StageStarted,
    checkpoint: StageCheckpoint,
) -> Runnable:
    def record(state: RagPipelineState) -> RagPipelineState:
        checkpoint(stage, state)
        return state

    return (
        _stage_start(stage, started)
        | _assign_in_main_thread(
            "retrieval",
            RunnableLambda(lambda state: _retrieve(state, retriever_factory=retriever_factory)),
        )
        | RunnableLambda(record)
    ).with_config({"run_name": stage, "tags": ["rag-tcc-django", "retrieval"]})


def _terminal(
    state: RagPipelineState,
    *,
    answer: str,
    citations: list[str] | None = None,
    source_documents: list[Document] | None = None,
    related_documents: list[Document] | None = None,
    handoff: bool = False,
    handoff_reason: str | None = None,
    needs_clarification: bool = False,
    clarification_question: str = "",
) -> RagPipelineState:
    return cast(
        RagPipelineState,
        {
            **state,
            "terminal": {
                "answer": answer,
                "citations": citations or [],
                "source_documents": source_documents or [],
                "related_documents": related_documents or [],
                "handoff": handoff,
                "handoff_reason": handoff_reason,
                "needs_clarification": needs_clarification,
                "clarification_question": clarification_question,
            },
        },
    )


def _handoff(state: RagPipelineState, reason: str) -> RagPipelineState:
    return _terminal(
        state,
        answer=SAFE_HANDOFF_ANSWER,
        handoff=True,
        handoff_reason=reason,
    )


def _clarify_or_handoff(
    state: RagPipelineState,
    question: str,
    *,
    exhausted_reason: str = "clarification_limit",
) -> RagPipelineState:
    if state["clarifications_remaining"] <= 0:
        return _handoff(state, exhausted_reason)
    normalized = " ".join(question.split())[:500] or "Pode detalhar sua dúvida?"
    return _terminal(
        state,
        answer=normalized,
        needs_clarification=True,
        clarification_question=normalized,
    )


def _analysis_clarification(state: RagPipelineState) -> RagPipelineState:
    return _clarify_or_handoff(
        state,
        state["analysis"].clarification_question or "Pode detalhar sua dúvida?",
    )


def _intent_clarification(state: RagPipelineState) -> RagPipelineState:
    return _clarify_or_handoff(
        state,
        state["intent"].clarification_question or "Pode detalhar sua dúvida?",
    )


def _assessment_clarification(state: RagPipelineState) -> RagPipelineState:
    empty_retrieval = not state["retrieval"]["documents"]
    return _evidence_followup(
        state,
        question=state["assessment"].clarification_question or "Pode detalhar sua dúvida?",
        reason=("no_evidence_after_clarification" if empty_retrieval else "clarification_limit"),
    )


def _related_documents(state: RagPipelineState) -> list[Document]:
    selected = set(state["assessment"].related_source_ids)
    seen = set()
    related = []
    for document in state["retrieval"]["documents"]:
        if document_source_id(document) not in selected:
            continue
        metadata = document.metadata
        key = metadata.get("document_id") or (
            metadata.get("document_title"),
            metadata.get("official_url"),
        )
        if key in seen:
            continue
        seen.add(key)
        related.append(document)
        if len(related) == 3:
            break
    return related


def _evidence_followup(
    state: RagPipelineState,
    *,
    reason: str,
    question: str = "",
) -> RagPipelineState:
    related = _related_documents(state)
    limitation = state["assessment"].limitation.strip() or (
        "Encontrei documentos relacionados, mas os trechos disponíveis não esclarecem sua dúvida."
        if related
        else "Não encontrei evidências suficientes para responder com segurança."
    )
    if question and state["clarifications_remaining"] > 0:
        normalized = " ".join(question.split())[:500]
        return _terminal(
            state,
            answer=f"{limitation}\n\n{normalized}",
            needs_clarification=True,
            clarification_question=normalized,
            related_documents=related,
        )
    return _terminal(
        state,
        answer=f"{limitation}\n\nVou encaminhar a dúvida para atendimento humano.",
        handoff=True,
        handoff_reason=reason,
        related_documents=related,
    )


def _insufficient_evidence(state: RagPipelineState) -> RagPipelineState:
    reason = (
        "insufficient_evidence_after_correction"
        if state["corrected_query"]
        else "insufficient_evidence"
    )
    return _evidence_followup(state, reason=reason)


def _assessment_input(state: RagPipelineState, retrievals_remaining: int) -> dict[str, object]:
    return {
        "question": state["question"],
        "current_message": state["current_message"],
        "query": state["query"],
        "context": state["context_json"],
        "history": state["history"],
        "retrievals_remaining": retrievals_remaining,
        "clarifications_remaining": state["clarifications_remaining"],
        "evidence": documents_to_prompt(state["retrieval"]["documents"]),
    }


def _retrieval_handoff(state: RagPipelineState) -> RagPipelineState:
    return _handoff(state, state["retrieval"]["reason"])


def _no_evidence_clarification(state: RagPipelineState) -> RagPipelineState:
    return _clarify_or_handoff(
        state,
        NO_EVIDENCE_CLARIFICATION,
        exhausted_reason="no_evidence_after_clarification",
    )


def _index_is_unavailable(state: RagPipelineState) -> bool:
    return state["retrieval"]["reason"] == "no_compatible_active_index"


def _has_distinct_correction(state: RagPipelineState) -> bool:
    assessment = state["assessment"]
    correction = (assessment.corrected_query or "").strip()
    return bool(
        not assessment.sufficient
        and correction
        and correction.casefold() != state["query"].casefold()
    )


def _prepare_correction(state: RagPipelineState) -> RagPipelineState:
    correction = (state["assessment"].corrected_query or "").strip()
    return cast(
        RagPipelineState,
        {**state, "query": correction, "corrected_query": correction},
    )


def _answer_input(state: RagPipelineState) -> dict[str, object]:
    documents = state["retrieval"]["documents"]
    allowed_ids = [document_source_id(document) for document in documents]
    return {
        "question": state["question"],
        "context": state["context_json"],
        "analysis": json.dumps(state["analysis"].model_dump(), ensure_ascii=False),
        "evidence": documents_to_prompt(documents),
        "allowed_source_ids": json.dumps(allowed_ids, ensure_ascii=False),
    }


def _normalize_citation(citation: str, documents: list[Document]) -> str | None:
    """Mapeia uma citação para um source_id recuperado, sem aceitar nada fora da allowlist.

    Alguns modelos devolvem a referência legível com o identificador dentro do texto, ou
    citam o identificador do parent; ambos apontam para um documento desta execução.
    """
    for document in documents:
        source_id = document_source_id(document)
        if citation == source_id:
            return source_id
    for document in documents:
        source_id = document_source_id(document)
        parent_id = str(document.metadata.get("parent_source_id") or "")
        if source_id in citation or (parent_id and citation == parent_id):
            return source_id
    return None


_SOURCE_ID = r"[\w.-]+:v\d+:p\d+-\d+:parent\d+(?::child\d+)?"
_CITED_SOURCE_IDS = re.compile(
    rf"\s*[(\[]\s*{_SOURCE_ID}(?:\s*[,;]\s*{_SOURCE_ID})*\s*[)\]]|\s*{_SOURCE_ID}"
)


def strip_source_ids(text: str) -> str:
    """Remove do texto os source_id internos; as fontes legíveis vão em lista separada."""
    stripped = _CITED_SOURCE_IDS.sub("", text)
    stripped = re.sub(r"[ \t]+([.,;:])", r"\1", stripped)
    return re.sub(r"[ \t]{2,}", " ", stripped).strip()


def _finalize_answer(state: RagPipelineState) -> RagPipelineState:
    answer = state["grounded_answer"]
    documents = state["retrieval"]["documents"]
    if answer.handoff:
        return _handoff(state, answer.handoff_reason or "model_requested_handoff")
    normalized = [_normalize_citation(citation, documents) for citation in answer.citations]
    citations = list(dict.fromkeys(source_id for source_id in normalized if source_id))
    if not citations or None in normalized:
        return _handoff(state, "invalid_or_missing_citations")
    if citations != answer.citations:
        state = cast(
            RagPipelineState,
            {
                **state,
                "trace": {
                    **state["trace"],
                    "citation_normalization": {
                        "model": answer.citations,
                        "accepted": citations,
                    },
                },
            },
        )
    cited = [document for document in documents if document_source_id(document) in citations]
    return _terminal(
        state,
        answer=strip_source_ids(answer.answer),
        citations=citations,
        source_documents=cited,
    )


def build_rag_pipeline(
    *,
    stages: RagStages,
    retriever_factory: RetrieverFactory,
    on_stage_started: StageStarted | None = None,
    on_checkpoint: StageCheckpoint | None = None,
) -> Runnable[dict[str, object], RagPipelineState]:
    """Monta o fluxo RAG completo e limitado como um executável LCEL nomeado."""
    started = on_stage_started or (lambda _stage: None)
    checkpoint = on_checkpoint or (lambda _stage, _state: None)

    intent_router = _model_stage(
        stage="intent_router",
        state_key="intent",
        trace_key="intent_router",
        input_builder=lambda state: {
            "question": state["question"],
            "current_message": state["current_message"],
            "context": state["context_json"],
            "history": state["history"],
        },
        runnable=stages.router,
        schema=IntentDecision,
        started=started,
        checkpoint=lambda _stage, _state: None,
    ) | RunnableLambda(lambda state: _apply_intent_policy(state, checkpoint))
    analysis = _model_stage(
        stage="analysis",
        state_key="analysis",
        trace_key="analysis",
        input_builder=lambda state: {
            "question": state["question"],
            "current_message": state["current_message"],
            "context": state["context_json"],
            "history": state["history"],
        },
        runnable=stages.analysis,
        schema=QueryAnalysis,
        started=started,
        checkpoint=lambda _stage, _state: None,
    ) | RunnableLambda(lambda state: _prepare_analysis(state, checkpoint))

    first_retrieval = _retrieval_stage(
        stage="retrieval",
        retriever_factory=retriever_factory,
        started=started,
        checkpoint=checkpoint,
    )
    first_assessment = _model_stage(
        stage="assessment",
        state_key="assessment",
        trace_key="assessment_1",
        input_builder=lambda state: _assessment_input(state, 1),
        runnable=stages.assessment,
        schema=EvidenceAssessment,
        started=started,
        checkpoint=checkpoint,
    )
    second_retrieval = _retrieval_stage(
        stage="corrective_retrieval",
        retriever_factory=retriever_factory,
        started=started,
        checkpoint=checkpoint,
    )
    second_assessment = _model_stage(
        stage="corrective_assessment",
        state_key="assessment",
        trace_key="assessment_2",
        input_builder=lambda state: _assessment_input(state, 0),
        runnable=stages.assessment,
        schema=EvidenceAssessment,
        started=started,
        checkpoint=checkpoint,
    )
    answer = (
        _model_stage(
            stage="answer",
            state_key="grounded_answer",
            trace_key="answer",
            input_builder=_answer_input,
            runnable=stages.answer,
            schema=GroundedAnswer,
            started=started,
            checkpoint=checkpoint,
        )
        | RunnableLambda(_finalize_answer)
    ).with_config({"run_name": "grounded_answer_branch"})

    first_assessment = first_assessment | RunnableLambda(
        lambda state: _apply_assessment_policy(state, checkpoint, "assessment")
    )
    second_assessment = second_assessment | RunnableLambda(
        lambda state: _apply_assessment_policy(state, checkpoint, "corrective_assessment")
    )

    after_second_assessment = RunnableBranch(
        (
            lambda state: state["assessment"].needs_clarification,
            RunnableLambda(_assessment_clarification),
        ),
        (
            lambda state: state["assessment"].sufficient,
            answer,
        ),
        RunnableLambda(_insufficient_evidence),
    ).with_config({"run_name": "after_corrective_assessment"})

    correction = (
        RunnableLambda(_prepare_correction)
        | second_retrieval
        | RunnableBranch(
            (
                _index_is_unavailable,
                RunnableLambda(_retrieval_handoff),
            ),
            (
                lambda state: not state["retrieval"]["documents"],
                RunnableLambda(_no_evidence_clarification),
            ),
            second_assessment | after_second_assessment,
        )
    ).with_config({"run_name": "single_corrective_retrieval"})

    after_first_assessment = RunnableBranch(
        (
            lambda state: state["assessment"].needs_clarification,
            RunnableLambda(_assessment_clarification),
        ),
        (
            lambda state: bool(state["retrieval"]["documents"]) and state["assessment"].sufficient,
            answer,
        ),
        (
            _has_distinct_correction,
            correction,
        ),
        (
            lambda state: not state["retrieval"]["documents"],
            RunnableLambda(_no_evidence_clarification),
        ),
        RunnableLambda(_insufficient_evidence),
    ).with_config({"run_name": "after_initial_assessment"})

    retrieval_and_answer = (
        first_retrieval
        | RunnableBranch(
            (
                _index_is_unavailable,
                RunnableLambda(_retrieval_handoff),
            ),
            first_assessment | after_first_assessment,
        )
    ).with_config({"run_name": "retrieval_assessment_answer"})

    in_scope = analysis | RunnableBranch(
        (
            lambda state: state["analysis"].needs_clarification,
            RunnableLambda(_analysis_clarification),
        ),
        retrieval_and_answer,
    )

    routed = intent_router | RunnableBranch(
        (
            lambda state: state["intent"].route == "reject",
            RunnableLambda(
                lambda state: _terminal(
                    state,
                    answer=OUT_OF_SCOPE_ANSWER,
                )
            ),
        ),
        (
            lambda state: state["intent"].route == "smalltalk",
            RunnableLambda(lambda state: _terminal(state, answer=SMALLTALK_ANSWER)),
        ),
        (
            lambda state: state["intent"].route == "clarify",
            RunnableLambda(_intent_clarification),
        ),
        (
            lambda state: state["intent"].route == "human",
            RunnableLambda(_human_request_handoff),
        ),
        in_scope,
    )
    pipeline = RunnableLambda(_initialize) | routed
    return pipeline.with_config(
        {"run_name": "institutional_rag_pipeline", "tags": ["rag-tcc-django", "lcel"]}
    )
