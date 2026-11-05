"""Apresentação das evidências persistidas, sem alterar os registros recuperados."""

from __future__ import annotations

from urllib.parse import urlsplit

from django.template.loader import render_to_string

METADATA_LABELS = {
    "source_id": "Identificador do trecho",
    "parent_source_id": "Identificador do contexto",
    "similarity": "Similaridade semântica",
    "semantic_rank": "Posição na busca semântica",
    "lexical_rank": "Posição na busca textual",
    "lexical_score": "Pontuação textual",
    "hybrid_score": "Pontuação híbrida",
    "institutional_scope": "Escopo institucional",
    "center": "Centro",
    "program": "Programa",
    "course": "Curso",
    "publication_date": "Data de publicação",
    "effective_date": "Início da vigência",
    "effective_until": "Fim da vigência",
    "official_url": "Endereço da fonte oficial",
}


def render_retrieved_evidence(sources: object) -> str:
    cards = []
    for source in sources if isinstance(sources, list) else []:
        if not isinstance(source, dict):
            continue
        url = str(source.get("official_url") or "").strip()
        try:
            parsed = urlsplit(url)
            valid_link = parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)
        except ValueError:
            valid_link = False
        start, end = source.get("page_start"), source.get("page_end")
        page = (
            f"Páginas {start} a {end}"
            if start and end and start != end
            else (f"Página {start or end}" if start or end else "Página não informada")
        )
        cards.append(
            {
                "title": source.get("document_title") or "Documento não informado",
                "version": source.get("document_version"),
                "page": page,
                "section": source.get("section"),
                "passage": source.get("child_text") or "Trecho não disponível neste registro.",
                "context": source.get("parent_text"),
                "official_url": url if valid_link else "",
                "metadata": [
                    {"label": label, "value": source[key]}
                    for key, label in METADATA_LABELS.items()
                    if source.get(key) is not None and source.get(key) != ""
                ],
            }
        )
    # Django's template renderer escapes all document content and metadata.
    return render_to_string("admin/rag/queryrun/retrieved_evidence.html", {"evidence_cards": cards})
