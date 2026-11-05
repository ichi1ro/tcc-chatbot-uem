"""Particionamento hierárquico do corpus com documentos e divisores do LangChain."""

from __future__ import annotations

import re
from dataclasses import dataclass

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

SPLITTER_VERSION = "langchain_recursive_unicode_lexical_v2"
_TOKEN_PATTERN = re.compile(r"\w+(?:[\u2019'-]\w+)*|[^\w\s]", re.UNICODE)
_SECTION_PATTERN = re.compile(
    r"^(art(?:igo)?\.?\s*\d+|t[ií]tulo\s+\S+|cap[ií]tulo\s+\S+|se[cç][aã]o\s+\S+)",
    re.IGNORECASE | re.MULTILINE,
)
_LEGAL_SEPARATORS = ["\n\n", "\n", ". ", "; ", ", ", " ", ""]


@dataclass(frozen=True, slots=True)
class PageInput:
    page_number: int
    text: str

    def as_langchain_document(self) -> Document:
        return Document(
            page_content=self.text,
            metadata={"page_number": self.page_number},
            id=f"page:{self.page_number}",
        )


@dataclass(frozen=True, slots=True)
class ChildSlice:
    position: int
    text: str
    token_count: int
    overlap_tokens: int
    page_start: int
    page_end: int


@dataclass(frozen=True, slots=True)
class ParentSlice:
    position: int
    text: str
    token_count: int
    section: str
    page_start: int
    page_end: int
    children: tuple[ChildSlice, ...]


def tokenize(text: str) -> tuple[str, ...]:
    """Retorna as unidades lexicais estáveis usadas para medir o tamanho da divisão."""
    return tuple(match.group(0) for match in _TOKEN_PATTERN.finditer(text))


def _token_count(text: str) -> int:
    return len(tokenize(text))


def _splitter(*, chunk_size: int, chunk_overlap: int) -> RecursiveCharacterTextSplitter:
    return RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        length_function=_token_count,
        separators=_LEGAL_SEPARATORS,
        keep_separator="end",
        strip_whitespace=True,
    )


def _actual_overlap(previous: str, current: str, maximum: int) -> int:
    if maximum <= 0:
        return 0
    left = tokenize(previous)
    right = tokenize(current)
    for size in range(min(maximum, len(left), len(right)), 0, -1):
        if left[-size:] == right[:size]:
            return size
    return 0


def chunk_pages(
    pages: tuple[PageInput, ...],
    *,
    parent_tokens: int,
    child_tokens: int,
    overlap_tokens: int,
) -> tuple[ParentSlice, ...]:
    """Divide páginas úteis em fragmentos pais e filhos por meio do LangChain."""
    if parent_tokens <= child_tokens:
        raise ValueError("parent_tokens must exceed child_tokens")
    if overlap_tokens < 0 or overlap_tokens >= child_tokens:
        raise ValueError("overlap_tokens must be between zero and child_tokens")
    if tuple(sorted(page.page_number for page in pages)) != tuple(
        page.page_number for page in pages
    ):
        raise ValueError("pages must be ordered")

    page_documents = [
        page.as_langchain_document()
        for page in pages
        if page.text.strip()
    ]
    parent_documents = _splitter(
        chunk_size=parent_tokens,
        chunk_overlap=0,
    ).split_documents(page_documents)
    child_splitter = _splitter(
        chunk_size=child_tokens,
        chunk_overlap=overlap_tokens,
    )

    parents: list[ParentSlice] = []
    current_section = ""
    for parent_document in parent_documents:
        parent_text = parent_document.page_content.strip()
        if not parent_text:
            continue
        section_match = _SECTION_PATTERN.search(parent_text)
        if section_match:
            current_section = section_match.group(1)
        page_number = int(parent_document.metadata["page_number"])
        child_documents = child_splitter.split_documents([parent_document])
        children: list[ChildSlice] = []
        previous_text = ""
        for child_position, child_document in enumerate(child_documents):
            child_text = child_document.page_content.strip()
            if not child_text:
                continue
            children.append(
                ChildSlice(
                    position=child_position,
                    text=child_text,
                    token_count=_token_count(child_text),
                    overlap_tokens=(
                        _actual_overlap(previous_text, child_text, overlap_tokens)
                        if previous_text
                        else 0
                    ),
                    page_start=page_number,
                    page_end=page_number,
                )
            )
            previous_text = child_text
        parents.append(
            ParentSlice(
                position=len(parents),
                text=parent_text,
                token_count=_token_count(parent_text),
                section=current_section,
                page_start=page_number,
                page_end=page_number,
                children=tuple(children),
            )
        )
    return tuple(parents)
