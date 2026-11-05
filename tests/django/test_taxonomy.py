from __future__ import annotations

from rag_tcc_django.taxonomy import (
    CENTER_CODES,
    PROGRAM_CENTER,
    PROGRAM_CODES,
    center_for_program,
    programs_for_center,
)


def test_every_supported_program_declares_a_valid_center() -> None:
    assert PROGRAM_CODES == tuple(PROGRAM_CENTER)
    assert set(PROGRAM_CENTER.values()) <= set(CENTER_CODES)
    assert len(PROGRAM_CODES) == 58


def test_program_center_lookup_uses_the_explicit_catalog() -> None:
    assert center_for_program("PCC") == "CTC"
    assert center_for_program("PGA") == "CCA"
    assert center_for_program("PGB") == "CCB"
    assert center_for_program("PFI") == "CCE"
    assert center_for_program("PROFHISTÓRIA") == "CCH"
    assert center_for_program("PBF") == "CCS"
    assert center_for_program("PPA") == "CSA"
    assert center_for_program("PROGRAMA_NAO_CADASTRADO") == ""


def test_official_program_catalog_is_grouped_by_center() -> None:
    expected_counts = {
        "CCA": 7,
        "CCB": 6,
        "CCE": 8,
        "CCH": 13,
        "CCS": 9,
        "CSA": 4,
        "CTC": 11,
    }

    assert {center: len(programs_for_center(center)) for center in CENTER_CODES} == expected_counts
