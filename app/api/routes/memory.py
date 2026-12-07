from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import delete, select

from app.api.deps import CurrentUser, DbSession
from app.core.config import settings
from app.models import UserMemory
from app.services import memory


router = APIRouter(prefix="/memory", tags=["memory"])


class ConsentUpdate(BaseModel):
    enabled: bool


@router.get("")
async def list_memory(user: CurrentUser, db: DbSession):
    """What the assistant remembers about the signed-in user, and whether memory is on."""
    await memory.purge_expired(db, user.id)
    await db.commit()
    rows = await db.scalars(
        select(UserMemory).where(UserMemory.user_id == user.id).order_by(UserMemory.created_at.desc())
    )
    return {
        "enabled": user.memory_enabled,
        "retention_days": settings.memory_retention_days,
        "items": [{"id": m.id, "content": m.content, "created_at": m.created_at} for m in rows],
    }


@router.put("/consent")
async def set_consent(payload: ConsentUpdate, user: CurrentUser, db: DbSession):
    """Turn memory on or off. Turning it off deletes everything remembered."""
    user.memory_enabled = payload.enabled
    if not payload.enabled:
        await memory.forget_all(db, user.id)
    await db.commit()
    return {"enabled": user.memory_enabled}


@router.delete("/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_memory(memory_id: str, user: CurrentUser, db: DbSession):
    result = await db.execute(delete(UserMemory).where(UserMemory.id == memory_id, UserMemory.user_id == user.id))
    if not result.rowcount:
        raise HTTPException(status_code=404, detail="Memory not found")
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def forget_everything(user: CurrentUser, db: DbSession):
    await memory.forget_all(db, user.id)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
