"""Fronteira pequena, síncrona e determinística para inspecionar e extrair PDFs."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import pymupdf


class PdfValidationError(ValueError):
    """Erro seguro de validação adequado a um formulário administrativo."""


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    page_number: int
    text: str
    character_count: int
    word_count: int
    useful: bool
    diagnostic: str


def inspect_pdf(content: bytes, *, max_pages: int) -> int:
    if b"%PDF-" not in content[:1024]:
        raise PdfValidationError("O arquivo não possui uma assinatura PDF válida.")
    try:
        with pymupdf.open(stream=content, filetype="pdf") as document:
            if not document.is_pdf or document.needs_pass:
                raise PdfValidationError("PDF criptografado ou não suportado.")
            if document.page_count < 1:
                raise PdfValidationError("O PDF não possui páginas.")
            if document.page_count > max_pages:
                raise PdfValidationError(f"O PDF excede o limite de {max_pages} páginas.")
            for page_number in range(document.page_count):
                document.load_page(page_number)
            return document.page_count
    except PdfValidationError:
        raise
    except Exception as exc:
        raise PdfValidationError("O conteúdo do PDF está corrompido ou não é suportado.") from exc


def extract_pdf(
    content: bytes,
    *,
    max_pages: int,
    minimum_characters: int,
    minimum_words: int,
) -> tuple[ExtractedPage, ...]:
    page_count = inspect_pdf(content, max_pages=max_pages)
    pages: list[ExtractedPage] = []
    try:
        with pymupdf.open(stream=content, filetype="pdf") as document:
            for page_index in range(page_count):
                raw_text = document.load_page(page_index).get_text("text", sort=True)
                pages.append(
                    diagnose_page(
                        page_index + 1,
                        raw_text,
                        minimum_characters=minimum_characters,
                        minimum_words=minimum_words,
                    )
                )
    except Exception as exc:
        raise PdfValidationError("Não foi possível extrair o texto do PDF.") from exc
    return tuple(pages)


def diagnose_page(
    page_number: int,
    raw_text: str,
    *,
    minimum_characters: int,
    minimum_words: int,
) -> ExtractedPage:
    normalized = unicodedata.normalize("NFC", raw_text).replace("\r\n", "\n")
    normalized = normalized.replace("\r", "\n").strip()
    character_count = len(normalized)
    word_count = len(re.findall(r"\w+", normalized, flags=re.UNICODE))
    non_whitespace = [character for character in normalized if not character.isspace()]
    control_count = sum(
        unicodedata.category(character).startswith("C") for character in non_whitespace
    )
    replacement_count = normalized.count("\ufffd")
    inconsistent = bool(non_whitespace) and (
        control_count / len(non_whitespace) > 0.02
        or replacement_count / len(non_whitespace) > 0.01
    )
    if not normalized:
        diagnostic, useful = "empty_text", False
    elif inconsistent:
        diagnostic, useful = "inconsistent_text", False
    elif character_count >= minimum_characters or word_count >= minimum_words:
        diagnostic, useful = "useful_text", True
    else:
        diagnostic, useful = "insufficient_text", False
    return ExtractedPage(
        page_number=page_number,
        text=normalized,
        character_count=character_count,
        word_count=word_count,
        useful=useful,
        diagnostic=diagnostic,
    )
