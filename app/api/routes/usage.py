from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession
from app.core.config import settings
from app.models import AIUsage
from app.services import usage as usage_tracking


router = APIRouter(prefix="/usage", tags=["usage"])


@router.get("")
async def my_usage(user: CurrentUser, db: DbSession, days: int = Query(default=30, ge=1, le=365)):
    """The signed-in user's AI usage and estimated cost: totals, by kind, by day and today's budget."""
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=days)
    scope = (AIUsage.user_id == user.id, AIUsage.created_at >= since)
    by_kind = (await db.execute(
        select(AIUsage.kind, func.count(AIUsage.id), func.sum(AIUsage.input_tokens),
               func.sum(AIUsage.output_tokens), func.sum(AIUsage.cost_usd))
        .where(*scope).group_by(AIUsage.kind)
    )).all()
    day = func.date(AIUsage.created_at)
    by_day = (await db.execute(
        select(day, func.sum(AIUsage.cost_usd), func.sum(AIUsage.input_tokens + AIUsage.output_tokens))
        .where(*scope).group_by(day).order_by(day)
    )).all()
    spent_today = await usage_tracking.spent_since(db, user.id, now - timedelta(days=1))
    kinds = [
        {"kind": kind, "calls": calls, "input_tokens": int(tin or 0), "output_tokens": int(tout or 0), "cost_usd": round(float(cost or 0), 6)}
        for kind, calls, tin, tout, cost in by_kind
    ]
    return {
        "days": days,
        "total_cost_usd": round(sum(k["cost_usd"] for k in kinds), 6),
        "total_tokens": sum(k["input_tokens"] + k["output_tokens"] for k in kinds),
        "by_kind": kinds,
        "by_day": [{"date": str(d), "cost_usd": round(float(c or 0), 6), "tokens": int(t or 0)} for d, c, t in by_day],
        "last_24h": {
            "spent_usd": round(spent_today, 6),
            "budget_usd": settings.daily_ai_budget_usd,
            "remaining_usd": round(max(0.0, settings.daily_ai_budget_usd - spent_today), 6),
        },
        "prices_note": "Costs are estimates from the configured per-million-token prices.",
    }
