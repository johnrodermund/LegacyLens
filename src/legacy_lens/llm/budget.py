"""Prices, cost and per-model caps on tokens and dollars.

A cap is checked before every request, in replay too, so a replayed run stops where the
recorded run would have stopped and reports the same cost. The check is a worst case: what
is already spent, plus the whole of ``max_tokens`` as output, plus the prompt as uncached
input when its size is known. A request that could cross a cap is not sent.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MTOK = 1_000_000


@dataclass(frozen=True)
class Price:
    """USD per million tokens."""

    input: float
    output: float
    cache_write: float  # 5-minute writes
    cache_read: float


# Haiku 5.5 has two rate cards, chosen by the prompt's whole length (uncached, cache
# writes and cache reads together). Cache writes are 1.25x input and reads 0.1x on both.
HAIKU_LONG_PROMPT = 100_000
HAIKU_LONG = Price(input=0.50, output=2.50, cache_write=0.625, cache_read=0.05)

PRICES: dict[str, Price] = {
    "claude-sonnet-5-5": Price(input=2.00, output=10.00, cache_write=2.50, cache_read=0.10),
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_write=0.125, cache_read=0.01),
    # Sonnet 5.5's server-side fallback answers on Sonnet 5 for some refusal categories,
    # and a reply is priced at the model that answered it.
    "claude-sonnet-5": Price(input=2.00, output=10.00, cache_write=2.50, cache_read=0.20),
}


class BudgetExceeded(Exception):
    """A request could cross its model's cap, so it was not sent."""


@dataclass(frozen=True)
class Cap:
    tokens: int
    dollars: float


def price(model: str, prompt_tokens: int) -> Price:
    if model not in PRICES:
        raise ValueError(f"no price for model {model!r}")
    if model == "claude-haiku-5-5" and prompt_tokens > HAIKU_LONG_PROMPT:
        return HAIKU_LONG
    return PRICES[model]


def cost(model: str, resp: Any) -> float:
    """USD for one response, priced at the model that answered (``resp.model``) when the
    response names one, else at ``model``."""
    p = price(getattr(resp, "model", "") or model, resp.prompt_tokens)
    return (resp.input_tokens * p.input + resp.output_tokens * p.output
            + resp.cache_write_tokens * p.cache_write
            + resp.cache_read_tokens * p.cache_read) / MTOK


@dataclass
class _Spent:
    tokens: int = 0
    dollars: float = 0.0
    calls: int = 0


class Budget:
    """Caps per requested model. A model without a cap cannot be called."""

    def __init__(self, caps: dict[str, Cap]):
        self.caps = dict(caps)
        self._spent: dict[str, _Spent] = {m: _Spent() for m in self.caps}
        self._answered_by: dict[str, dict[str, int]] = {m: {} for m in self.caps}

    def _cap(self, model: str) -> Cap:
        if model not in self.caps:
            raise BudgetExceeded(f"no budget for model {model!r}")
        return self.caps[model]

    def check(self, req: Any, prompt_tokens: int | None = None) -> None:
        """Raise BudgetExceeded if ``req`` could cross its model's cap. ``prompt_tokens`` is
        the prompt's size when known (the previous call's prompt in the same conversation
        is a lower bound for this one); unknown, only the output is counted."""
        cap = self._cap(req.model)
        spent = self._spent[req.model]
        prompt = prompt_tokens or 0
        p = price(req.model, prompt)
        worst_dollars = spent.dollars + (req.max_tokens * p.output + prompt * p.input) / MTOK
        worst_tokens = spent.tokens + req.max_tokens + prompt
        if worst_dollars > cap.dollars:
            raise BudgetExceeded(
                f"{req.model}: ${spent.dollars:.4f} spent, this request could reach "
                f"${worst_dollars:.4f}, cap ${cap.dollars:.2f}")
        if worst_tokens > cap.tokens:
            raise BudgetExceeded(
                f"{req.model}: {spent.tokens} tokens spent, this request could reach "
                f"{worst_tokens}, cap {cap.tokens}")

    def add(self, model: str, resp: Any) -> None:
        """Book a response against the cap of the model it was requested from."""
        self._cap(model)
        spent = self._spent[model]
        spent.tokens += resp.prompt_tokens + resp.output_tokens
        spent.dollars += cost(model, resp)
        spent.calls += 1
        answered = getattr(resp, "model", "") or model
        self._answered_by[model][answered] = self._answered_by[model].get(answered, 0) + 1

    def spent(self) -> dict[str, dict]:
        return {m: {"tokens": s.tokens, "dollars": round(s.dollars, 6), "calls": s.calls,
                    "answered_by": dict(self._answered_by[m])}
                for m, s in self._spent.items()}
