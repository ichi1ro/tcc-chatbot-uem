from __future__ import annotations

import ast
import tomllib
from pathlib import Path

import pytest
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.retrievers import BaseRetriever
from langchain_openai import OpenAIEmbeddings

from rag_tcc_django.rag.chunking import PageInput, chunk_pages
from rag_tcc_django.rag.embeddings import (
    DeterministicEmbeddings,
    OpenRouterEmbeddings,
)
from rag_tcc_django.rag.retrieval import DjangoHybridRetriever

pytestmark = pytest.mark.acceptance

ROOT = Path(__file__).parents[2]
RAG_PACKAGE = ROOT / "src/rag_tcc_django/rag"


def test_rag_dependencies_are_explicit_langchain_components() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = {
        dependency.split("[", 1)[0].split("=", 1)[0].lower()
        for dependency in pyproject["project"]["dependencies"]
    }
    assert {
        "langchain-core",
        "langchain-openai",
        "langchain-text-splitters",
    } <= dependencies


def test_rag_runtime_implements_langchain_contracts() -> None:
    assert issubclass(DeterministicEmbeddings, Embeddings)
    assert issubclass(OpenRouterEmbeddings, OpenAIEmbeddings)
    assert issubclass(DjangoHybridRetriever, BaseRetriever)
    assert "retrieve" not in DjangoHybridRetriever.__dict__

    page = PageInput(1, "Art. 1 Texto institucional para teste. " * 10)
    assert isinstance(page.as_langchain_document(), Document)
    parents = chunk_pages(
        (page,),
        parent_tokens=30,
        child_tokens=10,
        overlap_tokens=2,
    )
    assert parents
    assert parents[0].children


def test_rag_provider_access_is_only_through_langchain_adapters() -> None:
    forbidden_roots = {"httpx", "openai"}
    violations: list[str] = []
    for path in RAG_PACKAGE.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots = {alias.name.split(".", 1)[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots = {node.module.split(".", 1)[0]}
            else:
                continue
            # The resilience adapter handles SDK exceptions but never creates an SDK client.
            if (
                path.name == "resilience.py"
                and isinstance(node, ast.ImportFrom)
                and node.module == "openai"
                and {alias.name for alias in node.names} <= {"APIConnectionError", "APIStatusError"}
            ):
                continue
            if roots & forbidden_roots:
                violations.append(f"{path.name}:{node.lineno}")
    assert violations == []
