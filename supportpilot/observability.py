"""Per-request tracing and cost accounting.

A Tracer is stored in a ContextVar for the duration of one request, so any LLM
or tool call made anywhere in the graph is attributed to the right request -
even when many requests run concurrently in the API's thread pool.
"""
from __future__ import annotations

import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from typing import Any

from .config import PRICES_PER_M


@dataclass
class Span:
    kind: str  # node | llm | tool | guardrail | cache
    name: str
    detail: dict[str, Any] = field(default_factory=dict)
    latency_ms: float = 0.0


@dataclass
class Tracer:
    spans: list[Span] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0

    @contextmanager
    def span(self, kind: str, name: str, **detail):
        sp = Span(kind, name, dict(detail))
        t0 = time.perf_counter()
        try:
            yield sp
        finally:
            sp.latency_ms = round((time.perf_counter() - t0) * 1000, 2)
            self.spans.append(sp)

    def add_usage(self, model: str, prompt: int, completion: int) -> None:
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        p_in, p_out = PRICES_PER_M.get(model, (0.0, 0.0))
        self.cost_usd += (prompt * p_in + completion * p_out) / 1_000_000

    def summary(self) -> dict[str, Any]:
        return {"llm_calls": sum(s.kind == "llm" for s in self.spans),
                "tool_calls": sum(s.kind == "tool" for s in self.spans),
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "cost_usd": round(self.cost_usd, 6)}

    def to_list(self) -> list[dict]:
        return [asdict(s) for s in self.spans]


_current: ContextVar[Tracer | None] = ContextVar("tracer", default=None)


def current_tracer() -> Tracer:
    tracer = _current.get()
    return tracer if tracer is not None else Tracer()  # throwaway tracer outside a request


@contextmanager
def tracing():
    tracer = Tracer()
    token = _current.set(tracer)
    try:
        yield tracer
    finally:
        _current.reset(token)
