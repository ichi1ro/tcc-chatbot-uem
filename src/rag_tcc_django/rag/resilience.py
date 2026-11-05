"""Retentativas limitadas e diagnósticos que não registram payloads do provedor."""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from billiard.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from openai import APIConnectionError, APIStatusError
from pydantic import ValidationError

logger = logging.getLogger(__name__)


def root_error(exc: Exception) -> Exception:
    seen: set[int] = set()
    while isinstance(exc.__cause__, Exception) and id(exc) not in seen:
        if isinstance(
            exc, (APIStatusError, APIConnectionError, ValidationError, SoftTimeLimitExceeded)
        ):
            break
        seen.add(id(exc))
        exc = exc.__cause__
    return exc


def safe_error(exc: Exception) -> str:
    error = root_error(exc)
    if isinstance(error, ValidationError):
        # Never include msg, ctx or input: custom validators can embed provider text.
        fields = []
        for item in error.errors(include_url=False, include_input=False, include_context=False)[:8]:
            known = getattr(error, "title", "")
            from rag_tcc_django.rag import contracts

            schema = getattr(contracts, known, None)
            allowed = getattr(schema, "model_fields", {})
            location = (
                ".".join(
                    str(part) if isinstance(part, int) or part in allowed else "<field>"
                    for part in item["loc"]
                )
                or "<model>"
            )
            fields.append(f"{location}:{item['type']}")
        return f"ValidationError ({'; '.join(fields)})"
    return type(error).__name__


def _retry_after(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    value = response.headers.get("retry-after") if response is not None else None
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            return max(0.0, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def _soft_time_limit(exc: BaseException) -> SoftTimeLimitExceeded | None:
    """Acha o aviso de tempo esgotado do Celery na cadeia de causas da exceção."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, SoftTimeLimitExceeded):
            return current
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return None


def call_with_retries[T](call: Callable[[], T], *, stage: str) -> T:
    """Retry only transient HTTP errors; cancellation and invalid output escape."""
    deadline = time.monotonic() + settings.PROVIDER_RETRY_BUDGET_SECONDS
    for attempt in range(settings.PROVIDER_MAX_ATTEMPTS):
        try:
            return call()
        except (APIConnectionError, APIStatusError) as exc:
            # O cliente da OpenAI embrulha qualquer exceção da requisição como erro de
            # conexão, inclusive o tempo esgotado do Celery. Tentar de novo consumiria os
            # 5 s até a interrupção forçada, e o contato ficaria sem resposta.
            soft_limit = _soft_time_limit(exc)
            if soft_limit is not None:
                raise soft_limit from exc
            status = getattr(exc, "status_code", None)
            if status is not None and status != 429 and status < 500:
                raise
            if attempt + 1 >= settings.PROVIDER_MAX_ATTEMPTS:
                raise
            delay = _retry_after(exc)
            if delay is None:
                delay = settings.PROVIDER_RETRY_BASE_SECONDS * 2**attempt + random.uniform(0, 1)
            # Do not retry earlier than Retry-After when it exceeds our budget.
            if delay > deadline - time.monotonic():
                raise
            logger.warning(
                "provider_retry stage=%s type=%s attempt=%s wait=%.1f",
                stage,
                type(exc).__name__,
                attempt + 1,
                delay,
                extra={"persist": True},
            )
            time.sleep(delay)
    raise AssertionError("unreachable")
