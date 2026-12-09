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
    data = yaml.safe_load(open(ROOT / "evals/golden/church_demo.yaml", encoding="utf-8"))["cases"]
    for c in data:
        for t in to_turns(c):
            assert t["say"] and any(k.startswith(("expect_", "forbid_")) for k in t), c["id"]
