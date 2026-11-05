"""API Django Ninja compartilhada pelos módulos de verificação de saúde e canais."""

from __future__ import annotations

from django.db import connection
from ninja import NinjaAPI, Schema, Status

from rag_tcc_django.channels.api import router as channels_router

api = NinjaAPI(
    title="RAG TCC — Django",
    version="0.2.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)


class HealthResponse(Schema):
    status: str


@api.get("/health/live", response=HealthResponse, tags=["health"])
def live(request):  # type: ignore[no-untyped-def]
    return {"status": "alive"}


@api.get("/health/ready", response={200: HealthResponse, 503: HealthResponse}, tags=["health"])
def ready(request):  # type: ignore[no-untyped-def]
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:
        return Status(503, {"status": "not_ready"})
    return Status(200, {"status": "ready"})


api.add_router("", channels_router)
