"""Ambiente Django do RAG institucional, preparado para apresentação."""

from __future__ import annotations

__all__ = ["celery_app"]


def __getattr__(name: str):  # type: ignore[no-untyped-def]
    if name != "celery_app":
        raise AttributeError(name)
    from rag_tcc_django.celery import app

    return app
