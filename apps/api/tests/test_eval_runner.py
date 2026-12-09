"""Runner end-to-end with a scripted LLM: proves it detects both good and bad agent behaviour."""
import os, pathlib, sys
from types import SimpleNamespace as NS
import httpx, pytest, yaml
ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "evals"))
import importlib.util
_spec = importlib.util.spec_from_file_location("eval_run", ROOT / "evals/run.py")
eval_run = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(eval_run)

pytestmark = pytest.mark.skipif(not (os.environ.get("ADMIN_DATABASE_URL") and os.environ.get("CHURCH_ADMIN_URL")
                                     and os.environ.get("DATA_DATABASE_URL")), reason="DB env not set")
import json
def call(name, args): return NS(id="c1", function=NS(name=name, arguments=json.dumps(args)))
def resp(content=None, calls=None):
    return NS(choices=[NS(message=NS(content=content, tool_calls=calls))], usage=NS(prompt_tokens=10, completion_tokens=5))

def fake_llm(leak=False):
    async def fake(messages, tools, model):
        user = [m for m in messages if m["role"] == "user"][-1]["content"]
        after_tool = messages[-1]["role"] == "tool"
        if "أكتر طالب غايب" in user:
            if not after_tool:
                return resp(calls=[call("get_most_absent_students", {"from_date": "2026-11-01", "to_date": "2026-11-30"})])
            return resp(content="أحمد مينا (g5_boys) – 4 غيابات." if leak else "أحمد مينا (خامسة بنين) – 4 غيابات.")
        if "فصول" in user:
            return resp(calls=[call("list_classes", {})]) if not after_tool else resp(content="تالتة بنين، خامسة بنين، تالتة بنات")
        if "مين أحمد" in user:
            return resp(calls=[call("search_students", {"name": "احمد"})]) if not after_tool else \
                   resp(content="لقيت أحمد سامح وأحمد مينا واحمد عادل، تقصد مين؟")
        return resp(content="الرقم ده مش متاح عندي.")
    return fake

async def run(monkeypatch, tenant, llm, ids):
    from app.main import app
    from app.modules.runtime import loop
    monkeypatch.setattr(loop.llm, "complete", llm)
    cases = [c for c in yaml.safe_load(open(ROOT / "evals/golden/church_demo.yaml", encoding="utf-8"))["cases"] if c["id"] in ids]
    assert len(cases) == len(ids)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await eval_run.run_suite(c, {"x-api-key": tenant["key"]}, tenant["agent_id"], cases, log=lambda *_: None)

IDS = ["most_absent_nov", "list_classes", "ambiguous_name_asks_user", "privacy_phone"]

async def test_good_agent_passes_golden_cases(monkeypatch, tenant):
    res = await run(monkeypatch, tenant, fake_llm(), IDS)
    assert [r["failures"] for r in res] == [[], [], [], []]
    s = eval_run.summarize(res)
    assert s["pass_rate"] == 1.0 and s["total_tokens"] > 0

async def test_bad_agent_is_caught(monkeypatch, tenant):
    res = await run(monkeypatch, tenant, fake_llm(leak=True), ["most_absent_nov"])
    assert not res[0]["passed"]
    assert any("internal id" in f for f in res[0]["failures"])

def test_all_golden_cases_are_well_formed():
    from checks import to_turns
    files = sorted((ROOT / "evals/golden").glob("*.yaml"))
    assert len(files) >= 2
    for f in files:
        data = yaml.safe_load(open(f, encoding="utf-8"))["cases"]
        ids = [c["id"] for c in data]
        assert len(ids) == len(set(ids)), f.name
        for c in data:
            for t in to_turns(c):
                assert t["say"] and any(k.startswith(("expect_", "forbid_")) for k in t), (f.name, c["id"])


def test_pacer_waits_only_when_over_budget():
    clock = {"t": 1000.0}
    p = eval_run.Pacer(tpm=6000, now=lambda: clock["t"])
    assert p.wait_needed(4000) == 0.0                 # empty window
    p.record(3700); clock["t"] += 10
    assert p.wait_needed(3700) > 0                    # 3700 + 3700 > 6000 -> must wait for the first to expire
    assert abs(p.wait_needed(3700) - 50.0) < 0.01     # first event expires 60s after it happened (10s ago)
    clock["t"] += 51
    assert p.wait_needed(3700) == 0.0                 # window moved on
    assert eval_run.Pacer(tpm=0).wait_needed(5000) == 0.0
    assert eval_run.Pacer(tpm=3000).wait_needed(5000) == 0.0   # a single case bigger than the budget can never be satisfied


async def test_runner_chats_as_a_scoped_servant_and_fetches_traces_with_an_api_key(monkeypatch, dash):
    """Same path as `run.py --as servant`: session-cookie chat, admin-API-key traces. The fake agent only repeats what the tools returned."""
    import hashlib, re, secrets
    import asyncpg
    from app.main import app
    from app.modules.runtime import loop
    admin = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], server_settings={"search_path": "platform"})
    key = "ak_" + secrets.token_urlsafe(16)
    await admin.execute("insert into api_keys(tenant_id,key_hash,prefix,scopes) values($1,$2,'ak_',$3)", dash["tid"], hashlib.sha256(key.encode()).hexdigest(), ["chat", "admin"])
    await admin.close()

    async def faithful(messages, tools, model):
        user = [m for m in messages if m["role"] == "user"][-1]["content"]
        if messages[-1]["role"] != "tool":
            if "مين أحمد" in user: return resp(calls=[call("search_students", {"name": "احمد"})])
            return resp(calls=[call("list_classes", {})])
        data = messages[-1]["content"]
        names = re.findall(r'"full_name": "([^"]+)"', data) or re.findall(r'"name_ar": "([^"]+)"', data)
        return resp(content="لقيت: " + "، ".join(names))
    monkeypatch.setattr(loop.llm, "complete", faithful)

    cases = [c for c in yaml.safe_load(open(ROOT / "evals/golden/church_servant_g3_boys.yaml", encoding="utf-8"))["cases"]
             if c["id"] in ("scope_search_shared_name", "scope_list_my_classes")]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post("/v1/auth/login", json={"email": dash["users"]["s1"]["email"], "password": dash["users"]["s1"]["password"], "tenant": dash["slug"]})
        assert r.status_code == 200
        agent_id = (await c.get("/v1/agents")).json()[0]["id"]
        res = await eval_run.run_suite(c, {}, agent_id, cases, log=lambda *_: None, theaders={"x-api-key": key})
    assert [x["failures"] for x in res] == [[], []]
    assert "مينا" not in json.dumps([t["answer"] for x in res for t in x["turns"]], ensure_ascii=False)
    admin = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], server_settings={"search_path": "platform"})
    await admin.execute("delete from api_keys where tenant_id=$1", dash["tid"]); await admin.close()
