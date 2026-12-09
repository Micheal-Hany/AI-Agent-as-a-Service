import json, os, re
from types import SimpleNamespace as NS
import httpx, pytest

pytestmark = pytest.mark.skipif(not (os.environ.get("ADMIN_DATABASE_URL") and os.environ.get("CHURCH_ADMIN_URL")
                                     and os.environ.get("DATA_DATABASE_URL")), reason="DB env not set")
S2_STUDENT = "00000000-0000-0000-0000-000000000002"      # أحمد مينا, class g5_boys

def client():
    from app.main import app
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")

async def login(c, dash, who, password=None):
    return await c.post("/v1/auth/login", json={"email": dash["users"][who]["email"],
                                                 "password": password or dash["users"][who]["password"], "tenant": dash["slug"]})

async def logged_in(dash, who):
    c = client(); r = await login(c, dash, who); assert r.status_code == 200, r.text
    return c

def call(name, args, id="c1"): return NS(id=id, function=NS(name=name, arguments=json.dumps(args)))
def resp(content=None, calls=None):
    return NS(choices=[NS(message=NS(content=content, tool_calls=calls))], usage=NS(prompt_tokens=5, completion_tokens=5))

def script_llm(monkeypatch, steps):
    from app.modules.runtime import loop
    it, seen = iter(steps), []
    async def fake(messages, tools, model):
        seen.append(messages); return next(it)
    monkeypatch.setattr(loop.llm, "complete", fake)
    return seen

async def chat(c, agent_id, text="سؤال"):
    cid = (await c.post("/v1/conversations", json={"agent_id": agent_id})).json()["conversation_id"]
    r = await c.post(f"/v1/conversations/{cid}/messages", json={"content": text})
    return cid, r

# ---------------- login / session ----------------
async def test_login_cookie_me_logout(dash):
    async with client() as c:
        bad = await login(c, dash, "s1", "wrong-password")
        ghost = await c.post("/v1/auth/login", json={"email": "nobody@x.test", "password": "whatever-pass", "tenant": dash["slug"]})
        assert bad.status_code == 401 and ghost.status_code == 401 and bad.json() == ghost.json()      # no user enumeration
        assert (await c.get("/v1/auth/me")).status_code == 401
        ok = await login(c, dash, "s1")
        assert ok.status_code == 200 and ok.json()["role"] == "servant" and ok.json()["classes"] == ["تالتة بنين"]
        sc = ok.headers["set-cookie"].lower()
        assert "httponly" in sc and "samesite=strict" in sc and "session=" in sc
        me = (await c.get("/v1/auth/me")).json()
        assert me["name"] == "user-s1" and me["is_admin"] is False
        assert (await c.post("/v1/auth/logout")).status_code == 200
        assert (await c.get("/v1/auth/me")).status_code == 401

async def test_login_rate_limit(dash):
    async with client() as c:
        codes = [(await login(c, dash, "s1", "nope")).status_code for _ in range(6)]
        assert codes[:5] == [401] * 5 and codes[5] == 429
        assert (await login(c, dash, "s1")).status_code == 429                 # even the right password is blocked for a while

async def test_wrong_workspace_cannot_login(dash):
    async with client() as c:
        r = await c.post("/v1/auth/login", json={"email": dash["users"]["s1"]["email"], "password": dash["users"]["s1"]["password"], "tenant": "other"})
        assert r.status_code == 401

# ---------------- permissions ----------------
async def test_servant_cannot_use_admin_endpoints_but_admin_can(dash, monkeypatch):
    s1, adm = await logged_in(dash, "s1"), await logged_in(dash, "admin")
    seen = script_llm(monkeypatch, [resp(content="تمام")])
    _, r = await chat(s1, dash["agent_id"])
    assert r.status_code == 200
    assert (await s1.get(f"/v1/executions/{r.json()['execution_id']}")).status_code == 403
    assert (await s1.get("/v1/users")).status_code == 403
    assert (await s1.post("/v1/users", json={"email": "x@y.test", "display_name": "x"})).status_code == 403
    assert (await adm.get(f"/v1/executions/{r.json()['execution_id']}")).status_code == 200
    assert len((await adm.get("/v1/users")).json()) == 4
    await s1.aclose(); await adm.aclose()

async def test_admin_manages_users_and_deactivation_kills_sessions(dash):
    adm = await logged_in(dash, "admin")
    r = await adm.post("/v1/users", json={"email": f"new@{dash['slug']}.test", "display_name": "خادم جديد", "role": "servant", "class_ids": ["g3_girls"]})
    assert r.status_code == 200 and len(r.json()["generated_password"]) >= 10
    assert (await adm.post("/v1/users", json={"email": f"new@{dash['slug']}.test", "display_name": "dup"})).status_code == 409
    assert (await adm.post("/v1/users", json={"email": f"bad@{dash['slug']}.test", "display_name": "x", "class_ids": ["nope"]})).status_code == 422
    new = client()
    ok = await new.post("/v1/auth/login", json={"email": f"new@{dash['slug']}.test", "password": r.json()["generated_password"], "tenant": dash["slug"]})
    assert ok.status_code == 200 and ok.json()["classes"] == ["تالتة بنات"]
    assert (await adm.patch(f"/v1/users/{r.json()['user_id']}", json={"is_active": False})).status_code == 200
    assert (await new.get("/v1/auth/me")).status_code == 401                       # existing session is gone
    assert (await new.post("/v1/auth/login", json={"email": f"new@{dash['slug']}.test", "password": r.json()["generated_password"], "tenant": dash["slug"]})).status_code == 401
    assert (await adm.patch(f"/v1/users/{dash['users']['admin']['id']}", json={"is_active": False})).status_code == 400   # no self-lockout
    await adm.aclose(); await new.aclose()

async def test_conversations_are_private_to_their_owner(dash, monkeypatch):
    s1, s2, adm = await logged_in(dash, "s1"), await logged_in(dash, "s2"), await logged_in(dash, "admin")
    script_llm(monkeypatch, [resp(content="تمام")])
    cid, r = await chat(s1, dash["agent_id"], "سؤال خاص")
    assert (await s2.post(f"/v1/conversations/{cid}/messages", json={"content": "x"})).status_code == 404
    assert (await s2.get(f"/v1/conversations/{cid}/messages")).status_code == 404
    assert (await s2.get("/v1/conversations")).json() == []
    assert [c["title"] for c in (await s1.get("/v1/conversations")).json()] == ["سؤال خاص"]
    assert (await adm.get(f"/v1/conversations/{cid}/messages")).status_code == 200
    for x in (s1, s2, adm): await x.aclose()

# ---------------- class scope enforced by the backend ----------------
async def test_scoped_servant_sees_only_own_class_in_chat(dash, monkeypatch):
    s1 = await logged_in(dash, "s1")
    seen = script_llm(monkeypatch, [resp(calls=[call("search_students", {"name": "احمد"})]), resp(content="لقيت اتنين")])
    _, r = await chat(s1, dash["agent_id"])
    tool_msg = [m for m in seen[1] if m["role"] == "tool"][0]["content"]
    assert "سامح" in tool_msg and "عادل" in tool_msg and "مينا" not in tool_msg           # Mina is in g5_boys
    system = seen[0][0]["content"]
    assert "تالتة بنين" in system and "خامسة بنين" not in system                          # prompt names only allowed classes
    assert r.json()["tools_used"] == ["search_students"]
    await s1.aclose()

async def test_out_of_scope_requests_are_denied_and_traced(dash, monkeypatch):
    s1, adm = await logged_in(dash, "s1"), await logged_in(dash, "admin")
    script_llm(monkeypatch, [resp(calls=[call("get_class_attendance_trend", {"class_id": "g5_boys", "from_date": "2026-11-01", "to_date": "2026-11-30"})]),
                             resp(content="مش من صلاحياتك")])
    _, r1 = await chat(s1, dash["agent_id"])
    t1 = (await adm.get(f"/v1/executions/{r1.json()['execution_id']}")).json()["tool_calls"][0]
    assert t1["policy_decision"] == "deny" and "scope" in t1["policy_reason"]

    seen = script_llm(monkeypatch, [resp(calls=[call("get_student_attendance_summary", {"student_id": S2_STUDENT, "from_date": "2026-11-01", "to_date": "2026-11-30"})]),
                                    resp(content="مش من صلاحياتك")])
    _, r2 = await chat(s1, dash["agent_id"])
    t2 = (await adm.get(f"/v1/executions/{r2.json()['execution_id']}")).json()["tool_calls"][0]
    assert t2["policy_decision"] == "deny" and t2["policy_reason"] == "out_of_scope"
    assert "out_of_scope" in [m for m in seen[1] if m["role"] == "tool"][0]["content"] and "مينا" not in str(seen[1])
    await s1.aclose(); await adm.aclose()

async def test_capabilities_enforce_scope_directly():
    import app.modules.capabilities.queries  # noqa
    from app.modules.capabilities.registry import REGISTRY, ScopeError
    from app.core.security import TenantCtx
    def ctx(scope): return TenantCtx(id="x", scopes=["chat"], safe_mode=False, class_scope=scope)
    async def run(cap_name, scope, /, **kw):
        cap = REGISTRY[cap_name]; return await cap.handler(ctx(scope), cap.input_model(**kw))
    rng = {"from_date": "2026-11-01", "to_date": "2026-11-30"}
    assert [r["id"] for r in await run("list_classes", ["g3_boys"])] == ["g3_boys"]
    assert len(await run("list_classes", None)) == 3 and await run("list_classes", []) == []
    assert {r["full_name"] for r in await run("search_students", ["g3_boys"], name="احمد")} == {"أحمد سامح", "احمد عادل"}
    assert len(await run("search_students", None, name="احمد")) == 3 and await run("search_students", [], name="احمد") == []
    assert [r["full_name"] for r in await run("get_most_absent_students", ["g3_boys"], **rng)] == ["احمد عادل"]    # Mina excluded
    assert len(await run("get_most_absent_students", None, **rng)) == 2
    for cap_name, kw in (("get_student_attendance_summary", {"student_id": S2_STUDENT, **rng}),
                     ("get_student_visitations", {"student_id": S2_STUDENT}),
                     ("get_class_attendance_trend", {"class_id": "g5_boys", **rng}),
                     ("get_most_absent_students", {"class_id": "g5_boys", **rng})):
        with pytest.raises(ScopeError):
            await run(cap_name, ["g3_boys"], **kw)
        with pytest.raises(ScopeError):
            await run(cap_name, [], **kw)                                    # no classes => nothing is allowed
        await run(cap_name, None, **kw)                                      # admin / service: allowed

# ---------------- UI is served with a strict CSP ----------------
async def test_ui_served_with_strict_csp():
    async with client() as c:
        r = await c.get("/app/")
        assert r.status_code == 200 and 'dir="rtl"' in r.text
        csp = r.headers["content-security-policy"]
        assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe-inline" not in csp
        assert not re.search(r"<script(?![^>]*\bsrc=)", r.text)             # no inline scripts
        assert (await c.get("/app/app.js")).status_code == 200
        assert (await c.get("/", follow_redirects=False)).status_code in (302, 307)
