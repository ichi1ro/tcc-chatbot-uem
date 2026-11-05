"""Pontos de entrada do console para o ambiente de execução Django."""

from __future__ import annotations

import os
import sys


def run_server() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "rag_tcc_django.settings")
    import uvicorn
    from django.conf import settings

    uvicorn.run(
        "rag_tcc_django.asgi:application",
        host=os.getenv("DJANGO_BIND_ADDRESS", "0.0.0.0"),
        port=int(os.getenv("DJANGO_PORT", "8001")),
        proxy_headers=True,
        log_level=settings.LOG_LEVEL.lower(),
    )


def run_management() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "rag_tcc_django.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(["rag-tcc-django-manage", *sys.argv[1:]])


def run_worker() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "rag_tcc_django.settings")
    from django.conf import settings

    from rag_tcc_django.celery import app

    app.worker_main(
        [
            "worker",
            "--loglevel",
            settings.LOG_LEVEL,
            "--concurrency",
            os.getenv("CELERY_WORKER_CONCURRENCY", "2"),
        ]
    )
