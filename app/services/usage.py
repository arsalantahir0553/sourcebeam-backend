"""Per-request AI usage and cost tracking.

Every Gemini call reports its token counts here. A request opens a recorder with
`track_usage()`; calls made while it is open are collected and saved together, so
cost is visible per user, per request and per kind of call (chat, rerank, embedding,
memory) without threading a usage object through every function.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import logging

from app.core.config import settings


logger = logging.getLogger(__name__)
_current: ContextVar["UsageRecorder | None"] = ContextVar("ai_usage_recorder", default=None)


@dataclass
class UsageRecord:
    kind: str
    model: str
    input_tokens: int
    output_tokens: int

    @property
    def cost_usd(self) -> float:
        return estimate_cost(self.model, self.input_tokens, self.output_tokens)


@dataclass
class UsageRecorder:
    records: list[UsageRecord] = field(default_factory=list)

    @property
    def cost_usd(self) -> float:
        return round(sum(record.cost_usd for record in self.records), 6)


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimated USD cost from per-million-token prices. Set real prices in the environment."""
    price_in, price_out = settings.ai_price_for(model)
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def estimate_tokens(text: str) -> int:
    """Rough token count for calls that don't report usage (about four characters per token)."""
    return max(1, len(text) // 4)


def record(kind: str, model: str, input_tokens: int | None, output_tokens: int | None = 0) -> None:
    recorder = _current.get()
    entry = UsageRecord(kind, model, int(input_tokens or 0), int(output_tokens or 0))
    logger.info(
        "ai_usage kind=%s model=%s input_tokens=%s output_tokens=%s cost_usd=%.6f",
        entry.kind, entry.model, entry.input_tokens, entry.output_tokens, entry.cost_usd,
    )
    if recorder is not None:
        recorder.records.append(entry)


def record_response(kind: str, model: str, response) -> None:
    """Record usage from a Gemini response's usage_metadata, if it has any."""
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return
    record(kind, model, getattr(usage, "prompt_token_count", 0), getattr(usage, "candidates_token_count", 0))


@contextmanager
def track_usage():
    recorder = UsageRecorder()
    token = _current.set(recorder)
    try:
        yield recorder
    finally:
        try:
            _current.reset(token)
        except ValueError:
            # A streaming generator can finish in a different context; just clear it.
            _current.set(None)


async def save(db, user_id: int, conversation_id: str | None, recorder: UsageRecorder) -> None:
    """Store the recorder's calls and clear them, so a later save doesn't repeat them."""
    from app.models import AIUsage

    for entry in recorder.records:
        db.add(AIUsage(
            user_id=user_id, conversation_id=conversation_id, kind=entry.kind, model=entry.model,
            input_tokens=entry.input_tokens, output_tokens=entry.output_tokens, cost_usd=entry.cost_usd,
        ))
    recorder.records.clear()
    await db.commit()


async def spent_since(db, user_id: int, since) -> float:
    from sqlalchemy import func, select
    from app.models import AIUsage

    total = await db.scalar(
        select(func.coalesce(func.sum(AIUsage.cost_usd), 0.0)).where(AIUsage.user_id == user_id, AIUsage.created_at >= since)
    )
    return float(total or 0)
