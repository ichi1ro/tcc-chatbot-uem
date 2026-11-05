"""Modelos de embeddings do LangChain usados na indexação e na recuperação."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from typing import Any, ClassVar

from billiard.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings

from rag_tcc_django.rag.resilience import call_with_retries


class EmbeddingError(RuntimeError):
    pass


class DeterministicEmbeddings(Embeddings):
    """Embeddings determinísticos compatíveis com LangChain para testes e dados locais."""

    provider = "fake"

    def __init__(self, *, model: str, dimension: int) -> None:
        self.model = model
        self.dimension = dimension

    def _vector(self, text: str) -> list[float]:
        if not text.strip():
            raise EmbeddingError("empty text cannot be embedded")
        vector = [0.0] * self.dimension
        for position, token in enumerate(text.casefold().split()):
            digest = hashlib.sha256(f"{position}:{token}".encode()).digest()
            slot = int.from_bytes(digest[:4], "big") % self.dimension
            vector[slot] += -1.0 if digest[4] & 1 else 1.0
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


class OpenRouterEmbeddings(OpenAIEmbeddings):
    """Adaptador LangChain compatível com OpenAI e instruções de recuperação do OpenRouter."""

    provider: ClassVar[str] = "openrouter"

    @staticmethod
    def _request_body(input_type: str) -> dict[str, object]:
        return {
            "input_type": input_type,
            "provider": {"allow_fallbacks": True},
        }

    @staticmethod
    def _validate_inputs(texts: Sequence[str]) -> list[str]:
        normalized = list(texts)
        if not normalized or any(not text.strip() for text in normalized):
            raise EmbeddingError("embedding input must contain non-empty text")
        return normalized

    def embed_documents(
        self,
        texts: list[str],
        chunk_size: int | None = None,
        **kwargs: Any,
    ) -> list[list[float]]:
        normalized = self._validate_inputs(texts)
        kwargs.setdefault("encoding_format", "float")
        try:
            return call_with_retries(
                lambda: super(OpenRouterEmbeddings, self).embed_documents(
                    normalized,
                    chunk_size=chunk_size,
                    extra_body=self._request_body("passage"),
                    **kwargs,
                ),
                stage="embedding_passage",
            )
        except (EmbeddingError, SoftTimeLimitExceeded):
            raise
        except Exception as exc:
            raise EmbeddingError(type(exc).__name__) from exc

    def embed_query(self, text: str, **kwargs: Any) -> list[float]:
        normalized = self._validate_inputs([text])
        kwargs.setdefault("encoding_format", "float")
        try:
            return call_with_retries(
                lambda: super(OpenRouterEmbeddings, self).embed_documents(
                    normalized,
                    extra_body=self._request_body("query"),
                    **kwargs,
                ),
                stage="embedding_query",
            )[0]
        except (EmbeddingError, SoftTimeLimitExceeded):
            raise
        except Exception as exc:
            raise EmbeddingError(type(exc).__name__) from exc


def get_embeddings() -> Embeddings:
    """Monta o modelo de embeddings do LangChain definido na configuração."""
    provider = settings.EMBEDDING_PROVIDER
    if provider == "fake":
        return DeterministicEmbeddings(
            model=settings.EMBEDDING_MODEL,
            dimension=settings.EMBEDDING_DIMENSION,
        )
    if provider == "openrouter":
        if not settings.OPENROUTER_API_KEY:
            raise EmbeddingError("OPENROUTER_API_KEY is required")
        return OpenRouterEmbeddings(
            model=settings.EMBEDDING_MODEL,
            api_key=settings.OPENROUTER_API_KEY,
            base_url=settings.OPENROUTER_BASE_URL,
            dimensions=settings.EMBEDDING_DIMENSION,
            chunk_size=32,
            timeout=settings.OPENROUTER_TIMEOUT_SECONDS,
            max_retries=0,
            check_embedding_ctx_length=False,
            default_headers={"X-Title": "RAG TCC CTC-UEM"},
        )
    raise EmbeddingError("EMBEDDING_PROVIDER is disabled")
