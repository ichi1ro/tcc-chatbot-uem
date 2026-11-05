from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.acceptance

ROOT = Path(__file__).parents[2]
DOCUMENTS = {
    "README.md": ("Django Admin", "Django Ninja", "LangChain", "compose.yaml"),
}


def test_primary_documentation_matches_the_django_runtime() -> None:
    for relative_path, required_terms in DOCUMENTS.items():
        content = (ROOT / relative_path).read_text(encoding="utf-8")
        for term in required_terms:
            assert term in content, f"{relative_path}: {term}"


def test_local_markdown_links_resolve() -> None:
    pattern = re.compile(r"\[[^]]+\]\(([^)]+\.md)\)")
    for relative_path in DOCUMENTS:
        source = ROOT / relative_path
        for target in pattern.findall(source.read_text(encoding="utf-8")):
            assert (source.parent / target).resolve().is_file(), f"{relative_path}: {target}"
