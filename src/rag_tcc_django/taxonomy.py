"""Taxonomia institucional compartilhada pelo corpus, conversas e avaliação."""

from __future__ import annotations

import unicodedata

INSTITUTIONAL_SCOPE_UNIVERSITY = "university"
INSTITUTIONAL_SCOPE_CENTER = "center"
INSTITUTIONAL_SCOPE_PROGRAM = "program"
INSTITUTIONAL_SCOPE_CODES = (
    INSTITUTIONAL_SCOPE_UNIVERSITY,
    INSTITUTIONAL_SCOPE_CENTER,
    INSTITUTIONAL_SCOPE_PROGRAM,
)
INSTITUTIONAL_SCOPE_CHOICES = (
    (INSTITUTIONAL_SCOPE_UNIVERSITY, "Toda a UEM"),
    (INSTITUTIONAL_SCOPE_CENTER, "Um centro de ensino"),
    (INSTITUTIONAL_SCOPE_PROGRAM, "Um programa de pós-graduação"),
)

CENTER_NAMES = {
    "CCA": "Centro de Ciências Agrárias",
    "CCB": "Centro de Ciências Biológicas",
    "CCE": "Centro de Ciências Exatas",
    "CCH": "Centro de Ciências Humanas, Letras e Artes",
    "CCS": "Centro de Ciências da Saúde",
    "CSA": "Centro de Ciências Sociais Aplicadas",
    "CTC": "Centro de Tecnologia",
}
CENTER_CODES = tuple(CENTER_NAMES)
CENTER_CHOICES = (
    ("", "Nenhum centro específico"),
    *((code, f"{code} — {name}") for code, name in CENTER_NAMES.items()),
)

# Catálogo da DPG/UEM, revisado em 03/09/2026:
# https://pgd.uem.br/stricto-sensu/programas
PROGRAM_CENTER = {
    # Centro de Ciências Agrárias
    "PGA": "CCA",
    "PPC": "CCA",
    "PAG": "CCA",
    "PGM": "CCA",
    "PPS": "CCA",
    "PPZ": "CCA",
    "PROFAGROEC": "CCA",
    # Centro de Ciências Biológicas
    "PGB": "CCB",
    "PBQ": "CCB",
    "PBA": "CCB",
    "PBC": "CCB",
    "PFS": "CCB",
    "PEA": "CCB",
    # Centro de Ciências Exatas
    "PBE": "CCE",
    "PCM": "CCE",
    "PFI": "CCE",
    "PMA": "CCE",
    "PQU": "CCE",
    "MNPEF": "CCE",
    "PROFCIAMB": "CCE",
    "PROFMAT": "CCE",
    # Centro de Ciências Humanas, Letras e Artes
    "PGC": "CCH",
    "PPE": "CCH",
    "PGF": "CCH",
    "PGE": "CCH",
    "PPH": "CCH",
    "PLE": "CCH",
    "PMU": "CCH",
    "PPI": "CCH",
    "PROFEI": "CCH",
    "PROFHISTORIA": "CCH",
    "PROFLETRAS": "CCH",
    "PPP": "CCH",
    "PROFEDUCATEC": "CCH",
    # Centro de Ciências da Saúde
    "PBF": "CCS",
    "PCS": "CCS",
    "PCF": "CCS",
    "PEF": "CCS",
    "PSE": "CCS",
    "PGO": "CCS",
    "PROFAR": "CCS",
    "PROEF": "CCS",
    "PROFURG": "CCS",
    # Centro de Ciências Sociais Aplicadas
    "PPA": "CSA",
    "PCO": "CSA",
    "PCE": "CSA",
    "PROFNIT": "CSA",
    # Centro de Tecnologia
    "PPU": "CTC",
    "PPB": "CTC",
    "PCC": "CTC",
    "PDS": "CTC",
    "PCV": "CTC",
    "PEG": "CTC",
    "PGP": "CTC",
    "PEM": "CTC",
    "PEQ": "CTC",
    "PEU": "CTC",
    "PSU": "CTC",
}
PROGRAM_CODES = tuple(PROGRAM_CENTER)
PROGRAM_LABELS = {"PROFHISTORIA": "PROFHISTÓRIA"}
PROGRAM_CHOICES = (
    ("", "Nenhum programa específico"),
    *((code, PROGRAM_LABELS.get(code, code)) for code in PROGRAM_CODES),
)

COURSE_MASTERS = "masters"
COURSE_DOCTORATE = "doctorate"
COURSE_CODES = (COURSE_MASTERS, COURSE_DOCTORATE)
COURSE_CHOICES = (
    ("", "Mestrado e doutorado"),
    (COURSE_MASTERS, "Mestrado"),
    (COURSE_DOCTORATE, "Doutorado"),
)

def normalize_program(value: object) -> str:
    normalized = _fold(value).upper()
    normalized = {"PPGCC": "PCC"}.get(normalized, normalized)
    return normalized if normalized in PROGRAM_CODES else ""


def normalize_center(value: object) -> str:
    raw = str(value or "").strip().upper()
    if raw in CENTER_CODES:
        return raw
    folded = _fold(value)
    aliases = {
        _fold(name): code for code, name in CENTER_NAMES.items()
    } | {
        f"{_fold(name)} uem": code for code, name in CENTER_NAMES.items()
    }
    return aliases.get(folded, "")


def normalize_institutional_scope(value: object) -> str:
    normalized = _fold(value)
    aliases = {
        "uem": INSTITUTIONAL_SCOPE_UNIVERSITY,
        "universidade": INSTITUTIONAL_SCOPE_UNIVERSITY,
        "university": INSTITUTIONAL_SCOPE_UNIVERSITY,
        "centro": INSTITUTIONAL_SCOPE_CENTER,
        "center": INSTITUTIONAL_SCOPE_CENTER,
        "programa": INSTITUTIONAL_SCOPE_PROGRAM,
        "program": INSTITUTIONAL_SCOPE_PROGRAM,
    }
    normalized = aliases.get(normalized, normalized)
    return normalized if normalized in INSTITUTIONAL_SCOPE_CODES else ""


def center_for_program(value: object) -> str:
    return PROGRAM_CENTER.get(normalize_program(value), "")


def programs_for_center(value: object) -> tuple[str, ...]:
    center = normalize_center(value)
    return tuple(code for code, parent in PROGRAM_CENTER.items() if parent == center)


def resolve_institutional_scope(
    scope: object,
    center: object,
    program: object,
) -> tuple[str, str, str]:
    """Normaliza e valida uma seleção explícita de UEM → centro → programa."""
    normalized_scope = normalize_institutional_scope(scope)
    normalized_center = normalize_center(center)
    normalized_program = normalize_program(program)
    if not normalized_scope:
        raise ValueError("Selecione a aplicabilidade institucional do documento.")
    if normalized_scope == INSTITUTIONAL_SCOPE_UNIVERSITY:
        if normalized_center or normalized_program:
            raise ValueError("Documentos gerais da UEM não podem indicar centro ou programa.")
        return normalized_scope, "", ""
    if normalized_scope == INSTITUTIONAL_SCOPE_CENTER:
        if not normalized_center:
            raise ValueError("Selecione o centro ao qual o documento se aplica.")
        if normalized_program:
            raise ValueError("Documentos de centro não podem indicar um programa específico.")
        return normalized_scope, normalized_center, ""
    if not normalized_program:
        raise ValueError("Selecione o programa ao qual o documento se aplica.")
    expected_center = center_for_program(normalized_program)
    if not expected_center:
        raise ValueError("O programa ainda não possui um centro configurado.")
    if normalized_center and normalized_center != expected_center:
        raise ValueError(
            f"O programa {normalized_program} pertence ao centro {expected_center}."
        )
    return normalized_scope, expected_center, normalized_program


def normalize_course(value: object) -> str:
    normalized = _fold(value)
    normalized = {
        "mestrado": COURSE_MASTERS,
        "mestre": COURSE_MASTERS,
        "master": COURSE_MASTERS,
        "doutorado": COURSE_DOCTORATE,
        "doutor": COURSE_DOCTORATE,
        "doctorate": COURSE_DOCTORATE,
    }.get(normalized, normalized)
    return normalized if normalized in COURSE_CODES else ""


def _fold(value: object) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value or "").strip().casefold())
    return "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
