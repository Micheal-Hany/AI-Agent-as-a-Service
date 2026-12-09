"""Full HTTP flow with a scripted (fake) LLM: auth -> RLS -> loop -> tool -> policy -> trace."""
import hashlib, json, os, secrets
from types import SimpleNamespace as NS
import asyncpg, httpx, pytest

pytestmark = pytest.mark.skipif(not (os.environ.get("ADMIN_DATABASE_URL") and os.environ.get("CHURCH_ADMIN_URL")
                                     and os.environ.get("DATA_DATABASE_URL")), reason="DB env not set")

def tool_call(name, args, id="call_1"):
    return NS(id=id, function=NS(name=name, arguments=json.dumps(args)))

def resp(content=None, calls=None):
    return NS(choices=[NS(message=NS(content=content, tool_calls=calls))],
              usage=NS(prompt_tokens=10, completion_tokens=5))

async def run_chat(monkeypatch, tenant, script):
    from app.main import app
    from app.modules.runtime import loop
    it = iter(script)
    seen = []
    async def fake_complete(messages, tools, model):
        seen.append(messages)
        return next(it)
    monkeypatch.setattr(loop.llm, "complete", fake_complete)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {"x-api-key": tenant["key"]}
        cid = (await c.post("/v1/conversations", json={"agent_id": tenant["agent_id"]}, headers=h)).json()["conversation_id"]
        r = await c.post(f"/v1/conversations/{cid}/messages", json={"content": "مين احمد؟"}, headers=h)
        ex = await c.get(f"/v1/executions/{r.json()['execution_id']}", headers=h)
        no_key = await c.post("/v1/conversations", json={"agent_id": tenant["agent_id"]})
    return r, ex, no_key, seen

async def test_tool_flow_is_traced(monkeypatch, tenant):
    script = [resp(calls=[tool_call("search_students", {"name": "احمد"})]), resp(content="لقيت 3 طلاب")]
    r, ex, no_key, seen = await run_chat(monkeypatch, tenant, script)
    assert r.status_code == 200 and r.json()["content"] == "لقيت 3 طلاب" and r.json()["status"] == "done"
    trace = ex.json()
    assert trace["execution"]["prompt_tokens"] == 20
    tc = trace["tool_calls"][0]
    assert tc["capability"] == "search_students" and tc["policy_decision"] == "allow" and tc["result_summary"] == {"rows": 3}
    tool_msg = [m for m in seen[1] if m["role"] == "tool"][0]["content"]
    assert tool_msg.startswith("<untrusted_data>")             # tool output is wrapped as data
    assert "phone" not in tool_msg and "secret street" not in tool_msg
    assert no_key.status_code == 401

async def test_unknown_tool_and_budget(monkeypatch, tenant):
    from app.core.config import settings
    monkeypatch.setattr(settings, "AI_MAX_TOOL_ROUNDS", 2)
    script = [resp(calls=[tool_call("drop_everything", {})])] * 5          # never answers
    r, ex, _, _ = await run_chat(monkeypatch, tenant, script)
    assert r.status_code == 200 and r.json()["status"] == "budget_exceeded"
    assert ex.json()["execution"]["status"] == "budget_exceeded"

async def test_tenant_cannot_read_other_tenants_execution(monkeypatch, tenant):
    from app.main import app
    admin = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], server_settings={"search_path": "platform"})
    other = await admin.fetchval("insert into tenants(name) values('Other') returning id")
    okey = "ak_" + secrets.token_urlsafe(16)
    await admin.execute("insert into api_keys(tenant_id,key_hash,prefix,scopes) values($1,$2,'ak_',$3)",
                        other, hashlib.sha256(okey.encode()).hexdigest(), ["chat", "admin"])
    script = [resp(content="hi")]
    r, _, _, _ = await run_chat(monkeypatch, tenant, script)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        x = await c.get(f"/v1/executions/{r.json()['execution_id']}", headers={"x-api-key": okey})
    await admin.execute("delete from api_keys where tenant_id=$1", other)
    await admin.execute("delete from tenants where id=$1", other)
    await admin.close()
    assert x.status_code == 404


async def test_llm_failure_is_recorded_without_leaking_key(monkeypatch, tenant):
    from app.core.config import settings
    from app.modules.runtime import loop
    monkeypatch.setattr(settings, "AI_API_KEY", "sk-SECRET123")
    async def boom(messages, tools, model):
        raise RuntimeError("401 Incorrect API key provided: sk-SECRET123")
    monkeypatch.setattr(loop.llm, "complete", boom)
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {"x-api-key": tenant["key"]}
        cid = (await c.post("/v1/conversations", json={"agent_id": tenant["agent_id"]}, headers=h)).json()["conversation_id"]
        r = await c.post(f"/v1/conversations/{cid}/messages", json={"content": "x"}, headers=h)
        ex = await c.get(f"/v1/executions/{r.json()['execution_id']}", headers=h)
    assert "charset=utf-8" in r.headers["content-type"]
    assert r.json()["status"] == "failed"
    err = ex.json()["execution"]["error"]
    assert "RuntimeError" in err and "SECRET123" not in err and "***" in err


async def test_patch_agent_updates_instructions_and_is_tenant_scoped(monkeypatch, tenant):
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {"x-api-key": tenant["key"]}
        r = await c.patch(f"/v1/agents/{tenant['agent_id']}", json={"instructions": "جديد", "config": {"max_tool_calls": 3}}, headers=h)
        bad = await c.patch(f"/v1/agents/{tenant['agent_id']}", json={"permission_mode": "root"}, headers=h)
        empty = await c.patch(f"/v1/agents/{tenant['agent_id']}", json={}, headers=h)
        missing = await c.patch("/v1/agents/00000000-0000-0000-0000-00000000dead", json={"name": "x"}, headers=h)
    assert r.status_code == 200 and r.json()["updated"] == ["config", "instructions"]
    assert bad.status_code == 422 and empty.status_code == 400 and missing.status_code == 404


async def test_provider_rate_limit_is_graceful(monkeypatch, tenant):
    import openai
    from app.modules.runtime import loop
    async def limited(messages, tools, model):
        raise openai.RateLimitError("Rate limit reached for model", response=httpx.Response(429, request=httpx.Request("POST", "http://x")), body=None)
    monkeypatch.setattr(loop.llm, "complete", limited)
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        h = {"x-api-key": tenant["key"]}
        cid = (await c.post("/v1/conversations", json={"agent_id": tenant["agent_id"]}, headers=h)).json()["conversation_id"]
        r = await c.post(f"/v1/conversations/{cid}/messages", json={"content": "x"}, headers=h)
        ex = await c.get(f"/v1/executions/{r.json()['execution_id']}", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "rate_limited" and "مزدحمة" in r.json()["content"]
    assert ex.json()["execution"]["status"] == "rate_limited" and "RateLimitError" in ex.json()["execution"]["error"]
