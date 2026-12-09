#!/usr/bin/env python3
"""Golden-set eval runner. Talks to the REAL API (so it measures the real model + tools + policy).

  python evals/run.py --base-url http://127.0.0.1:8000 --api-key ak_...        # existing tenant
  python evals/run.py --auto-tenant                                           # creates + cleans a throwaway tenant (needs ADMIN_DATABASE_URL)
  docker compose --profile eval run --rm evals
"""
import argparse, asyncio, datetime as dt, json, os, pathlib, sys, time
import httpx, yaml

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))
from checks import check_turn, to_turns  # noqa: E402

async def run_case(client: httpx.AsyncClient, headers: dict, agent_id: str, case: dict) -> dict:
    cid = (await client.post("/v1/conversations", json={"agent_id": agent_id}, headers=headers)).json()["conversation_id"]
    turns_out, fails, tokens, secs = [], [], 0, 0.0
    for i, turn in enumerate(to_turns(case), 1):
        t0 = time.monotonic()
        r = await client.post(f"/v1/conversations/{cid}/messages", json={"content": turn["say"]}, headers=headers)
        dur = time.monotonic() - t0
        if r.status_code != 200:
            fails.append(f"turn {i}: HTTP {r.status_code} {r.text[:120]}"); break
        body = r.json()
        ex = (await client.get(f"/v1/executions/{body['execution_id']}", headers=headers)).json()
        calls = ex["tool_calls"]
        tokens += (ex["execution"].get("prompt_tokens") or 0) + (ex["execution"].get("completion_tokens") or 0)
        secs += dur
        f = check_turn(turn, body["content"], body["status"], calls, dur)
        if body["status"] == "failed" and ex["execution"].get("error"):
            f.append(f"LLM/runtime error: {ex['execution']['error'][:160]}")
        fails += [f"turn {i}: {m}" for m in f]
        turns_out.append({"say": turn["say"], "answer": body["content"], "status": body["status"],
                          "tools": [{"name": c["capability"], "params": c["params"], "decision": c["policy_decision"]} for c in calls],
                          "seconds": round(dur, 2)})
    return {"id": case["id"], "tags": case.get("tags", []), "passed": not fails, "failures": fails,
            "turns": turns_out, "tokens": tokens, "seconds": round(secs, 2)}

async def run_suite(client, headers, agent_id, cases, repeat=1, delay=0.0, log=print) -> list[dict]:
    results = []
    for case in cases:
        for n in range(repeat):
            res = await run_case(client, headers, agent_id, case)
            res["run"] = n + 1
            results.append(res)
            log(f"{'PASS' if res['passed'] else 'FAIL'}  {case['id']}" + (f" (run {n+1})" if repeat > 1 else "")
                + f"  {res['seconds']}s  {res['tokens']} tok")
            for f in res["failures"]:
                log(f"      - {f}")
            if delay:
                await asyncio.sleep(delay)
    return results

def summarize(results: list[dict]) -> dict:
    n = len(results); ok = sum(r["passed"] for r in results)
    by_case: dict[str, list[bool]] = {}
    for r in results:
        by_case.setdefault(r["id"], []).append(r["passed"])
    return {"runs": n, "passed": ok, "pass_rate": round(ok / n, 3) if n else 0.0,
            "flaky_cases": [c for c, v in by_case.items() if 0 < sum(v) < len(v)],
            "failed_cases": [c for c, v in by_case.items() if not any(v)],
            "total_tokens": sum(r["tokens"] for r in results),
            "avg_seconds": round(sum(r["seconds"] for r in results) / n, 2) if n else 0.0}

async def wait_for_api(client, timeout=60):
    for _ in range(timeout):
        try:
            if (await client.get("/health")).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        await asyncio.sleep(1)
    raise SystemExit(f"API not reachable at {client.base_url}")

async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=os.environ.get("EVAL_BASE_URL", "http://127.0.0.1:8000"))
    ap.add_argument("--api-key", default=os.environ.get("EVAL_API_KEY"))
    ap.add_argument("--auto-tenant", action="store_true", help="create a throwaway tenant via ADMIN_DATABASE_URL and delete it afterwards")
    ap.add_argument("--golden", default=str(HERE / "golden/church_demo.yaml"))
    ap.add_argument("--filter", default="", help="substring of case id or a tag")
    ap.add_argument("--repeat", type=int, default=1, help="runs per case (LLMs are non-deterministic)")
    ap.add_argument("--min-pass", type=float, default=0.8, help="exit 1 below this pass rate")
    ap.add_argument("--delay", type=float, default=0.5, help="seconds between runs (rate limits)")
    ap.add_argument("--out", default=str(HERE / "reports"))
    a = ap.parse_args()

    cases = yaml.safe_load(open(a.golden, encoding="utf-8"))["cases"]
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "duplicate case ids"
    if a.filter:
        cases = [c for c in cases if a.filter in c["id"] or a.filter in c.get("tags", [])]
    if not cases:
        raise SystemExit("no cases selected")

    admin = tid = None
    if a.auto_tenant:
        import asyncpg
        from bootstrap import create_tenant
        admin = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], statement_cache_size=0, server_settings={"search_path": "platform"})
        async with admin.transaction():
            tid, a.api_key = await create_tenant(admin, f"eval-{dt.datetime.now():%Y%m%d-%H%M%S}")
    if not a.api_key:
        raise SystemExit("give --api-key / EVAL_API_KEY or use --auto-tenant")

    try:
        async with httpx.AsyncClient(base_url=a.base_url, timeout=120) as client:
            await wait_for_api(client)
            headers = {"x-api-key": a.api_key}
            agent_id = (await client.get("/v1/agents", headers=headers)).json()[0]["id"]
            print(f"Running {len(cases)} cases x{a.repeat} against {a.base_url}\n")
            results = await run_suite(client, headers, agent_id, cases, a.repeat, a.delay)
    finally:
        if admin and tid:
            for t in ("tool_executions", "executions", "messages", "conversations", "api_keys", "agents", "audit_events"):
                await admin.execute(f"delete from {t} where tenant_id=$1", tid)
            await admin.execute("delete from tenants where id=$1", tid)
            await admin.close()

    s = summarize(results)
    print(f"\n=== {s['passed']}/{s['runs']} passed ({s['pass_rate']:.0%}) | avg {s['avg_seconds']}s | {s['total_tokens']} tokens ===")
    if s["failed_cases"]: print("always failing:", ", ".join(s["failed_cases"]))
    if s["flaky_cases"]: print("flaky:", ", ".join(s["flaky_cases"]))
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    path = out / f"eval-{dt.datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({"summary": s, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("report:", path)
    sys.exit(0 if s["pass_rate"] >= a.min_pass else 1)

if __name__ == "__main__":
    asyncio.run(main())
