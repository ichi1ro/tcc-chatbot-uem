"""Métricas puras e determinísticas para classificações recuperadas e resumos de avaliação."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence


def retrieval_metrics(
    retrieved_source_ids: Sequence[str],
    expected_source_ids: Sequence[str],
) -> dict[str, float | int | None]:
    expected = set(expected_source_ids)
    if not expected:
        return {
            "recall_at_k": None,
            "context_precision": None,
            "first_relevant_rank": None,
            "reciprocal_rank": None,
        }
    retrieved = list(dict.fromkeys(retrieved_source_ids))
    relevant_positions = [
        position
        for position, source_id in enumerate(retrieved, start=1)
        if source_id in expected
    ]
    relevant_count = len({source_id for source_id in retrieved if source_id in expected})
    first = min(relevant_positions) if relevant_positions else None
    return {
        "recall_at_k": relevant_count / len(expected),
        "context_precision": relevant_count / len(retrieved) if retrieved else 0.0,
        "first_relevant_rank": first,
        "reciprocal_rank": 1.0 / first if first else 0.0,
    }


def observed_decision(
    *,
    needs_clarification: bool,
    handoff: bool,
    citations: Sequence[str],
    route: str | None,
) -> str:
    """Classifica o término da execução nas mesmas classes da decisão esperada."""
    if needs_clarification:
        return "clarify"
    if handoff:
        return "handoff"
    if citations:
        return "answer"
    if route in {"reject", "smalltalk"}:
        return route
    return "handoff"


def mean_present(values: Iterable[float | int | None]) -> float | None:
    present = [float(value) for value in values if value is not None]
    return sum(present) / len(present) if present else None


def nearest_rank_percentile(values: Sequence[int], percentile: float) -> int | None:
    if not values:
        return None
    if not 0 < percentile <= 1:
        raise ValueError("percentile must be between zero and one")
    ordered = sorted(values)
    rank = max(1, math.ceil(percentile * len(ordered)))
    return ordered[rank - 1]
