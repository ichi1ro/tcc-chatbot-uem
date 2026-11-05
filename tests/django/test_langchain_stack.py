from __future__ import annotations

from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings

from rag_tcc_django.rag.embeddings import OpenRouterEmbeddings, get_embeddings


def test_openrouter_embeddings_use_langchain_for_passages_and_queries(monkeypatch) -> None:
    calls: list[tuple[list[str], dict[str, object]]] = []

    def fake_embed_documents(
        self,  # type: ignore[no-untyped-def]
        texts: list[str],
        chunk_size: int | None = None,
        **kwargs: object,
    ) -> list[list[float]]:
        del self, chunk_size
        calls.append((texts, kwargs))
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(OpenAIEmbeddings, "embed_documents", fake_embed_documents)
    embeddings = OpenRouterEmbeddings(
        model="test-embedding",
        api_key="test-key",
        base_url="https://openrouter.invalid/api/v1",
        dimensions=2,
        check_embedding_ctx_length=False,
    )

    assert embeddings.embed_documents(["documento"]) == [[1.0, 0.0]]
    assert embeddings.embed_query("pergunta") == [1.0, 0.0]
    assert calls[0][1]["extra_body"] == {
        "input_type": "passage",
        "provider": {"allow_fallbacks": True},
    }
    assert calls[0][1]["encoding_format"] == "float"
    assert calls[1][1]["extra_body"] == {
        "input_type": "query",
        "provider": {"allow_fallbacks": True},
    }
    assert calls[1][1]["encoding_format"] == "float"


def test_embedding_factory_returns_langchain_component(settings) -> None:  # type: ignore[no-untyped-def]
    settings.EMBEDDING_PROVIDER = "openrouter"
    settings.EMBEDDING_MODEL = "test-embedding"
    settings.EMBEDDING_DIMENSION = 2048
    settings.OPENROUTER_API_KEY = "test-key"
    settings.OPENROUTER_BASE_URL = "https://openrouter.invalid/api/v1"

    embeddings = get_embeddings()

    assert isinstance(embeddings, Embeddings)
    assert isinstance(embeddings, OpenRouterEmbeddings)
    assert embeddings.model == "test-embedding"
    assert embeddings.dimensions == 2048
    assert embeddings.check_embedding_ctx_length is False


def test_stage_repairs_validation_once_without_relaxing_contract():
    import pytest
    from langchain_core.prompts import ChatPromptTemplate
    from langchain_core.runnables import RunnableLambda
    from pydantic import ValidationError

    from rag_tcc_django.rag.contracts import EvidenceAssessment
    from rag_tcc_django.rag.langchain import _stage

    calls = []

    def respond(messages):
        calls.append(messages)
        reason = "x" * 301 if len(calls) == 1 else "Fonte suficiente."
        return EvidenceAssessment(sufficient=True, reason=reason)

    class FakeModel:
        def __init__(self, responder):
            self.responder = responder

        def with_structured_output(self, schema, **kwargs):
            return RunnableLambda(self.responder)

    stage = _stage(
        ChatPromptTemplate.from_messages([("human", "{question}")]),
        FakeModel(respond),
        EvidenceAssessment,
        "assessment",
    )
    result = stage.invoke({"question": "Pergunta"})
    assert result.reason == "Fonte suficiente."
    assert len(calls) == 2
    assert "reason:string_too_long" in calls[-1][-1].content
    assert "301" not in calls[-1][-1].content  # Never echo the invalid payload.

    calls.clear()

    def always_invalid(messages):
        calls.append(messages)
        return EvidenceAssessment(sufficient=True, reason="secret" * 100)

    stage = _stage(
        ChatPromptTemplate.from_messages([("human", "{question}")]),
        FakeModel(always_invalid),
        EvidenceAssessment,
        "assessment",
    )
    with pytest.raises(ValidationError):
        stage.invoke({"question": "Pergunta"})
    assert len(calls) == 2
