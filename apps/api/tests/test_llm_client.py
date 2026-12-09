from types import SimpleNamespace as NS
from app.core.config import settings
from app.modules.llm import client

async def _capture(monkeypatch):
    seen = {}
    async def fake_create(**kw):
        seen.update(kw); return NS()
    monkeypatch.setattr(client._client.chat.completions, "create", fake_create)
    await client.complete([{"role": "user", "content": "x"}], [{"type": "function"}], "m")
    return seen

async def test_reasoning_effort_sent_only_when_configured(monkeypatch):
    monkeypatch.setattr(settings, "AI_REASONING_EFFORT", "")
    assert "extra_body" not in await _capture(monkeypatch)
    monkeypatch.setattr(settings, "AI_REASONING_EFFORT", "low")
    assert (await _capture(monkeypatch))["extra_body"] == {"reasoning_effort": "low"}
