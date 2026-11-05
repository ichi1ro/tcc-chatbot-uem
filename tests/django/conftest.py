from __future__ import annotations

import pymupdf
import pytest


@pytest.fixture
def pdf_bytes() -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text(
        (72, 72),
        "Art. 1 Regulamento institucional sobre matrícula, qualificação e prazos acadêmicos. " * 8,
    )
    content = document.tobytes()
    document.close()
    return content


@pytest.fixture(autouse=True)
def isolated_media(settings, tmp_path):  # type: ignore[no-untyped-def]
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.STATIC_ROOT = tmp_path / "static"
    settings.STATIC_ROOT.mkdir()
