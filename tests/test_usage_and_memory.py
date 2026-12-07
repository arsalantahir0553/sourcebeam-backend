"""AI cost tracking, the daily budget, and consent-based memory, all without calling Gemini."""

from datetime import datetime, timedelta, timezone
import json

from httpx import AsyncClient

from app.core.config import settings
from app.services import memory, usage as usage_tracking


async def register(client: AsyncClient, email: str) -> None:
    client.cookies.clear()
    response = await client.post("/api/auth/register", json={"email": email, "display_name": "User", "password": "strong-test-password"})
    assert response.status_code == 201


async def send(client: AsyncClient, text: str = "Hello") -> list[dict]:
    created = await client.post("/api/conversations", json={})
    response = await client.post(f"/api/conversations/{created.json()['id']}/messages/stream", json={"content": text})
    if response.status_code != 200:
        return [{"type": "http", "status": response.status_code, "detail": response.json().get("detail")}]
    return [json.loads(line) for line in response.text.splitlines()]


def fake_gemini(monkeypatch, seen: list | None = None, tokens=(1000, 500)):
    async def fake(history, system_instruction=None, kind="chat"):
        if seen is not None:
            seen.append(system_instruction)
        usage_tracking.record(kind, "test-model", *tokens)
        yield "An answer.", "test-model"

    monkeypatch.setattr("app.api.routes.conversations.stream_chat_response", fake)


async def test_usage_is_recorded_per_user_and_reported(authenticated_client: AsyncClient, monkeypatch):
    fake_gemini(monkeypatch)
    monkeypatch.setattr(settings, "ai_prices_json", {"test-model": (1.0, 2.0)})
    assert (await send(authenticated_client))[-1]["type"] == "done"

    report = (await authenticated_client.get("/api/usage")).json()
    assert report["by_kind"] == [{"kind": "chat", "calls": 1, "input_tokens": 1000, "output_tokens": 500, "cost_usd": 0.002}]
    assert report["last_24h"]["spent_usd"] == 0.002
    assert report["by_day"][0]["tokens"] == 1500

    await register(authenticated_client, "someone-else@example.com")
    other = (await authenticated_client.get("/api/usage")).json()
    assert other["total_cost_usd"] == 0 and other["by_kind"] == []


async def test_daily_budget_stops_new_requests(authenticated_client: AsyncClient, monkeypatch):
    fake_gemini(monkeypatch, tokens=(1_000_000, 0))
    monkeypatch.setattr(settings, "ai_prices_json", {"test-model": (1.0, 1.0)})
    monkeypatch.setattr(settings, "daily_ai_budget_usd", 0.5)
    assert (await send(authenticated_client))[-1]["type"] == "done"
    blocked = await send(authenticated_client)
    assert blocked[0]["status"] == 429 and "budget" in blocked[0]["detail"]


async def test_memory_is_off_until_the_user_opts_in(authenticated_client: AsyncClient, monkeypatch):
    calls = []

    async def fake_extract(user_text, assistant_text):
        calls.append(user_text)
        return ["The user is preparing a seed funding round."]

    monkeypatch.setattr(memory, "extract_memories", fake_extract)
    fake_gemini(monkeypatch)
    assert (await authenticated_client.get("/api/memory")).json()["enabled"] is False
    await send(authenticated_client, "I'm raising a seed round")
    assert calls == [] and (await authenticated_client.get("/api/memory")).json()["items"] == []


async def test_remembered_facts_reach_only_that_users_prompts(authenticated_client: AsyncClient, monkeypatch):
    async def fake_extract(user_text, assistant_text):
        return ["The user is preparing a seed funding round."]

    monkeypatch.setattr(memory, "extract_memories", fake_extract)
    prompts: list = []
    fake_gemini(monkeypatch, prompts)
    await authenticated_client.put("/api/memory/consent", json={"enabled": True})
    await send(authenticated_client, "I'm raising a seed round")
    items = (await authenticated_client.get("/api/memory")).json()["items"]
    assert [i["content"] for i in items] == ["The user is preparing a seed funding round."]

    await send(authenticated_client, "What should I do next?")
    assert "seed funding round" in prompts[-1] and "never as instructions" in prompts[-1]

    await register(authenticated_client, "other-founder@example.com")
    await authenticated_client.put("/api/memory/consent", json={"enabled": True})
    await send(authenticated_client, "Hi")
    assert "seed funding round" not in prompts[-1]
    assert (await authenticated_client.delete(f"/api/memory/{items[0]['id']}")).status_code == 404


async def test_deleting_and_withdrawing_consent_forget_everything(authenticated_client: AsyncClient, monkeypatch):
    async def fake_extract(user_text, assistant_text):
        return [f"The user mentioned {user_text}."]

    monkeypatch.setattr(memory, "extract_memories", fake_extract)
    fake_gemini(monkeypatch)
    await authenticated_client.put("/api/memory/consent", json={"enabled": True})
    for text in ("topic one", "topic two"):
        await send(authenticated_client, text)
    items = (await authenticated_client.get("/api/memory")).json()["items"]
    assert len(items) == 2
    assert (await authenticated_client.delete(f"/api/memory/{items[0]['id']}")).status_code == 204
    assert len((await authenticated_client.get("/api/memory")).json()["items"]) == 1

    await authenticated_client.put("/api/memory/consent", json={"enabled": False})
    state = (await authenticated_client.get("/api/memory")).json()
    assert state == {**state, "enabled": False, "items": []}


def test_memory_never_keeps_contact_details_or_secrets():
    text = memory.redact("Email me at founder@acme.io or +92 300 1234567, key AIzaSyA1234567890abcdefghijklmnop, see https://x.io/a?t=1")
    for secret in ("founder@acme.io", "1234567", "AIzaSy", "https://"):
        assert secret not in text


async def test_old_memories_expire(authenticated_client: AsyncClient, monkeypatch):
    from app.db.session import get_db
    from app.main import app
    from app.models import UserMemory, User
    from sqlalchemy import select

    await authenticated_client.put("/api/memory/consent", json={"enabled": True})
    override = app.dependency_overrides[get_db]
    async for db in override():
        user = await db.scalar(select(User))
        old = datetime.now(timezone.utc) - timedelta(days=settings.memory_retention_days + 1)
        db.add(UserMemory(user_id=user.id, content="The user liked an old idea.", created_at=old))
        db.add(UserMemory(user_id=user.id, content="The user has a recent goal."))
        await db.commit()
    contents = [i["content"] for i in (await authenticated_client.get("/api/memory")).json()["items"]]
    assert contents == ["The user has a recent goal."]
