"""Auxiliares de documentos LangChain nas fronteiras de instrução e persistência."""

from __future__ import annotations

import json
from collections.abc import Sequence
from urllib.parse import urlsplit

from langchain_core.documents import Document

EVIDENCE_JSON_MAX_CHARS = 24_000
MATCHED_PASSAGE_MAX_CHARS = 4_000


def _required(document: Document, key: str) -> object:
    try:
        return document.metadata[key]
    except KeyError as exc:
        raise ValueError(f"Documento recuperado sem metadado obrigatório: {key}") from exc


def _optional_int(value: object) -> int | None:
    return int(value) if value is not None else None


def _optional_string(value: object) -> str | None:
    if value is None or value == "":
        return None
    return str(value)


def document_source_id(document: Document) -> str:
    return str(_required(document, "source_id"))


def document_to_source(document: Document) -> dict[str, object]:
    """Serializa um documento canônico do LangChain para auditoria e saída da API."""
    metadata = document.metadata
    return {
        "source_id": document_source_id(document),
        "parent_source_id": str(_required(document, "parent_source_id")),
        "document_title": str(_required(document, "document_title")),
        "document_id": _optional_string(metadata.get("document_id")),
        "document_version": int(_required(document, "document_version")),
        "page_start": int(_required(document, "page_start")),
        "page_end": int(_required(document, "page_end")),
        "child_text": str(_required(document, "matched_passage")),
        "parent_text": document.page_content,
        "section": str(metadata.get("section", "")),
        "similarity": float(metadata.get("similarity", 0.0)),
        "official_url": str(metadata.get("official_url", "")),
        "institutional_scope": str(metadata.get("institutional_scope", "")),
        "center": str(metadata.get("center", "")),
        "program": str(metadata.get("program", "")),
        "course": str(metadata.get("course", "")),
        "publication_date": _optional_string(metadata.get("publication_date")),
        "effective_date": _optional_string(metadata.get("effective_date")),
        "effective_until": _optional_string(metadata.get("effective_until")),
        "semantic_rank": _optional_int(metadata.get("semantic_rank")),
        "lexical_rank": _optional_int(metadata.get("lexical_rank")),
        "lexical_score": float(metadata.get("lexical_score", 0.0)),
        "hybrid_score": float(metadata.get("hybrid_score", 0.0)),
    }


def documents_to_sources(documents: Sequence[Document]) -> list[dict[str, object]]:
    return [document_to_source(document) for document in documents]


def safe_official_url(value: object) -> str:
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if any(character.isspace() for character in value):
        return ""
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() in {"http", "https"} and parsed.hostname and not parsed.username:
            return value
    except ValueError:
        pass
    return ""


def related_documents_to_sources(documents: Sequence[Document]) -> list[dict[str, object]]:
    sources = []
    for document in documents:
        source = document_to_source(document)
        reference = {
            key: source[key]
            for key in (
                "source_id",
                "document_id",
                "document_title",
                "document_version",
                "page_start",
                "page_end",
            )
        }
        reference["official_url"] = safe_official_url(source["official_url"])
        sources.append(reference)
    return sources


def _clip_text(value: str, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    if len(value) <= max_chars:
        return value
    if max_chars == 1:
        return "…"
    return f"{value[: max_chars - 1].rstrip()}…"


def _encode(items: list[dict[str, object]]) -> str:
    return json.dumps(items, ensure_ascii=False, separators=(",", ":"))


def _fit_parent_context(
    packed: list[dict[str, object]],
    item: dict[str, object],
    parent_context: str,
) -> dict[str, object] | None:
    candidate = {**item, "parent_context": parent_context}
    if len(_encode([*packed, candidate])) <= EVIDENCE_JSON_MAX_CHARS:
        return candidate

    low = 0
    high = len(parent_context)
    fitted: dict[str, object] | None = None
    while low <= high:
        midpoint = (low + high) // 2
        candidate = {**item, "parent_context": _clip_text(parent_context, midpoint)}
        if len(_encode([*packed, candidate])) <= EVIDENCE_JSON_MAX_CHARS:
            fitted = candidate
            low = midpoint + 1
        else:
            high = midpoint - 1
    return fitted


def documents_to_prompt(documents: Sequence[Document]) -> str:
    """Agrupa documentos canônicos em JSON limitado para etapas de resposta estruturada."""
    packed: list[dict[str, object]] = []
    seen_parents: set[str] = set()
    for document in documents:
        source = document_to_source(document)
        parent_source_id = str(source["parent_source_id"])
        if parent_source_id in seen_parents:
            continue
        item = {
            "source_id": source["source_id"],
            "parent_source_id": parent_source_id,
            "document": source["document_title"],
            "version": source["document_version"],
            "pages": [source["page_start"], source["page_end"]],
            "section": source["section"],
            "matched_passage": _clip_text(
                str(source["child_text"]),
                MATCHED_PASSAGE_MAX_CHARS,
            ),
            "similarity": round(float(source["similarity"]), 6),
            "semantic_rank": source["semantic_rank"],
            "lexical_rank": source["lexical_rank"],
            "lexical_score": round(float(source["lexical_score"]), 6),
            "hybrid_score": round(float(source["hybrid_score"]), 8),
            "institutional_scope": source["institutional_scope"],
            "center": source["center"],
            "program": source["program"],
            "course": source["course"],
            "publication_date": source["publication_date"],
            "effective_date": source["effective_date"],
            "effective_until": source["effective_until"],
        }
        fitted = _fit_parent_context(packed, item, document.page_content)
        if fitted is None:
            break
        packed.append(fitted)
        seen_parents.add(parent_source_id)
        if len(str(fitted["parent_context"])) < len(document.page_content):
            break
    return _encode(packed)
