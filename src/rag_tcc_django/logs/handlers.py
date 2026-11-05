"""Persiste apenas diagnósticos explicitamente marcados e já sanitizados."""

import logging

from django.apps import apps
from django.db import transaction


class DatabaseLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        if not apps.ready or not getattr(record, "persist", False):
            return
        from rag_tcc_django.logs.models import RuntimeLog

        try:
            # A falha do registro não pode interromper o processamento nem quebrar
            # uma transação externa. Não persistimos traceback, payload ou headers.
            with transaction.atomic():
                RuntimeLog.objects.create(
                    area=getattr(record, "area", "rag"),
                    level=record.levelname,
                    logger_name=record.name[:200],
                    message=record.getMessage()[:2000],
                    correlation_id=str(getattr(record, "correlation_id", ""))[:100],
                )
        except Exception:
            # Diagnóstico auxiliar nunca interrompe o trabalho original. Inclui
            # inicialização, ausência de conexão e indisponibilidade da tabela.
            # O registro original continua sendo enviado ao console.
            pass
