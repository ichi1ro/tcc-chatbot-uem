"""Diagnósticos sanitizados emitidos pelo processamento da aplicação."""

from django.db import models


class RuntimeLog(models.Model):
    created_at = models.DateTimeField("registrado em", auto_now_add=True, db_index=True)
    area = models.CharField("área", max_length=30, default="rag")
    level = models.CharField("nível", max_length=10)
    logger_name = models.CharField("origem", max_length=200)
    message = models.TextField("mensagem")
    correlation_id = models.CharField("identificador relacionado", max_length=100, blank=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        verbose_name = "log técnico"
        verbose_name_plural = "logs técnicos"
        default_permissions = ("view",)
