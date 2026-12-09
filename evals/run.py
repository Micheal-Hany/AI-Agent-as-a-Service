#!/usr/bin/env python3
"""Golden-set eval runner. Talks to the REAL API (so it measures the real model + tools + policy).

  python evals/run.py --base-url http://127.0.0.1:8000 --api-key ak_...        # existing tenant
  python evals/run.py --auto-tenant                                           # creates + cleans a throwaway tenant (needs ADMIN_DATABASE_URL)
  docker compose --profile eval run --rm evals
"""
import argparse, asyncio, datetime as dt, json, os, pathlib, secrets, sys, time
import httpx, yaml

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))
from checks import check_turn, to_turns  # noqa: E402

async def get_trace(client: httpx.AsyncClient, headers: dict, execution_id: str):
    for attempt in range(5):                       # tolerate a briefly-unavailable trace instead of crashing the run
        r = await client.get(f"/v1/executions/{execution_id}", headers=headers)
        if r.status_code == 200 and "tool_calls" in r.json():
            return r.json()
        await asyncio.sleep(0.3 * (attempt + 1))
    return None

async def run_case(client: httpx.AsyncClient, headers: dict, agent_id: str, case: dict, theaders: dict | None = None) -> dict:
    theaders = theaders or headers          # traces need admin rights: when chatting as a servant, pass an admin API key here
    rc = await client.post("/v1/conversations", json={"agent_id": agent_id}, headers=headers)
    if rc.status_code != 200:
        return {"id": case["id"], "tags": case.get("tags", []), "passed": False, "tokens": 0, "seconds": 0.0, "turns": [],
                "failures": [f"could not create conversation: HTTP {rc.status_code} {rc.text[:120]}"]}
    cid = rc.json()["conversation_id"]
    turns_out, fails, tokens, secs = [], [], 0, 0.0
    for i, turn in enumerate(to_turns(case), 1):
        t0 = time.monotonic()
        r = await client.post(f"/v1/conversations/{cid}/messages", json={"content": turn["say"]}, headers=headers)
        dur = time.monotonic() - t0
        if r.status_code != 200:
            fails.append(f"turn {i}: HTTP {r.status_code} {r.text[:120]}"); break
        body = r.json()
        ex = await get_trace(client, theaders, body["execution_id"])
        if ex is None:
            fails.append(f"turn {i}: trace of execution {body['execution_id']} not available"); break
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

class Pacer:
    """Keeps token usage under a tokens-per-minute budget by waiting BEFORE starting the next case."""
    def __init__(self, tpm: int, window: float = 60.0, now=time.monotonic):
        self.tpm, self.window, self.now, self.events = tpm, window, now, []   # events: (timestamp, tokens)

    def record(self, tokens: int):
        self.events.append((self.now(), tokens))

    def estimate(self) -> int:
        return int(sum(k for _, k in self.events) / len(self.events)) if self.events else 4000

    def wait_needed(self, estimate: int | None = None) -> float:
        est = self.estimate() if estimate is None else estimate
        if not self.tpm or est >= self.tpm:
            return 0.0
        t = self.now()
        self.events = [(ts, k) for ts, k in self.events if t - ts < self.window]
        over = sum(k for _, k in self.events) + est - self.tpm
        if over <= 0:
            return 0.0
        acc = 0
        for ts, k in sorted(self.events):
            acc += k
            if acc >= over:
                return max(0.0, ts + self.window - t)
        return self.window

async def run_suite(client, headers, agent_id, cases, repeat=1, delay=0.0, log=print, pacer: "Pacer | None" = None, theaders: dict | None = None) -> list[dict]:
    results = []
    for case in cases:
        for n in range(repeat):
            if pacer:
                w = pacer.wait_needed()
                if w > 0.5:
                    log(f"      (pacing: waiting {w:.0f}s to stay under {pacer.tpm} tokens/min)")
                    await asyncio.sleep(w)
            try:
                res = await run_case(client, headers, agent_id, case, theaders)
            except Exception as e:                  # one broken case must not kill the whole run
                res = {"id": case["id"], "tags": case.get("tags", []), "passed": False, "tokens": 0, "seconds": 0.0,
                       "turns": [], "failures": [f"runner exception: {type(e).__name__}: {e}"[:300]]}
            if pacer:
                pacer.record(res["tokens"])
            res["run"] = n + 1
            results.append(res)
            log(f"{'PASS' if res['passed'] else 'FAIL'}  {case['id']}" + (f" (run {n+1})" if repeat > 1 else "")
                + f"  {res['seconds']}s  {res['tokens']} tok")
            for f in res["failures"]:
                log(f"      - {f}")
            if not res["passed"]:
                for t in res["turns"]:
                    log(f"      Q: {t['say']}")
                    log(f"      tools: {[x['name'] for x in t['tools']]}")
                    log(f"      A: {t['answer'][:300]!r}")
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
    ap.add_argument("--as", dest="as_", choices=["api", "servant", "admin"], default="api",
                    help="who chats: api = API key (full access); servant/admin = a dashboard user logged in with a session cookie")
    ap.add_argument("--servant-class", default="g3_boys", help="class id given to the throwaway servant (with --auto-tenant --as servant)")
    ap.add_argument("--login", default=os.environ.get("EVAL_LOGIN"), help="EMAIL:PASSWORD of an existing dashboard user (needs --api-key for traces)")
    ap.add_argument("--tenant-slug", default=os.environ.get("EVAL_TENANT_SLUG", "church"))
    ap.add_argument("--golden", default=None, help="default: church_demo.yaml, or church_servant_g3_boys.yaml with --as servant")
    ap.add_argument("--filter", default="", help="substring of case id or a tag")
    ap.add_argument("--repeat", type=int, default=1, help="runs per case (LLMs are non-deterministic)")
    ap.add_argument("--min-pass", type=float, default=0.8, help="exit 1 below this pass rate")
    ap.add_argument("--delay", type=float, default=0.5, help="seconds between runs (rate limits)")
    ap.add_argument("--tpm", type=int, default=int(os.environ.get("EVAL_TPM", "0")),
                    help="stay under N tokens/minute (e.g. 6000 on Groq free tier); 0 = no pacing")
    ap.add_argument("--out", default=str(HERE / "reports"))
    a = ap.parse_args()

    a.golden = a.golden or str(HERE / ("golden/church_servant_g3_boys.yaml" if a.as_ == "servant" else "golden/church_demo.yaml"))
    cases = yaml.safe_load(open(a.golden, encoding="utf-8"))["cases"]
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "duplicate case ids"
    if a.filter:
        cases = [c for c in cases if a.filter in c["id"] or a.filter in c.get("tags", [])]
    if not cases:
        raise SystemExit("no cases selected")

    admin = tid = creds = None
    if a.auto_tenant:
        import asyncpg
        from bootstrap import create_tenant, create_user
        admin = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], statement_cache_size=0, server_settings={"search_path": "platform"})
        async with admin.transaction():
            slug = f"eval{dt.datetime.now():%Y%m%d%H%M%S}"
            tid, a.api_key = await create_tenant(admin, f"eval-{slug}", slug)
            if a.as_ != "api":
                pw = secrets.token_urlsafe(12)
                classes = [a.servant_class] if a.as_ == "servant" else []
                await create_user(admin, tid, f"{a.as_}@eval.test", f"eval {a.as_}", a.as_, classes, pw)
                creds, a.tenant_slug = (f"{a.as_}@eval.test", pw), slug
    elif a.login:
        creds = tuple(a.login.split(":", 1))
    if a.as_ != "api" and not creds:
        raise SystemExit("--as servant/admin needs --auto-tenant, or --login EMAIL:PASSWORD (+ --api-key for traces)")
    if not a.api_key:
        raise SystemExit("give --api-key / EVAL_API_KEY (used for traces) or use --auto-tenant")

    try:
        async with httpx.AsyncClient(base_url=a.base_url, timeout=120) as client:
            await wait_for_api(client)
            theaders = {"x-api-key": a.api_key}                       # traces: always an admin API key
            if creds:
                r = await client.post("/v1/auth/login", json={"email": creds[0], "password": creds[1], "tenant": a.tenant_slug})
                if r.status_code != 200:
                    raise SystemExit(f"login failed: HTTP {r.status_code} {r.text[:100]}")
                headers = {}                                         # the session cookie lives in the client
                principal = f"{a.as_} ({creds[0]})" + (f" classes={r.json().get('classes')}" if a.as_ == "servant" else "")
            else:
                headers, principal = theaders, "api key (full access)"
            agent_id = (await client.get("/v1/agents", headers=headers)).json()[0]["id"]
            print(f"Running {len(cases)} cases x{a.repeat} as {principal}\n  golden: {pathlib.Path(a.golden).name}\n")
            results = await run_suite(client, headers, agent_id, cases, a.repeat, a.delay, pacer=Pacer(a.tpm) if a.tpm else None, theaders=theaders)
    finally:
        if admin and tid:
            for t in ("tool_executions", "executions", "messages", "conversations", "user_sessions", "api_keys", "agents", "users", "audit_events"):
                await admin.execute(f"delete from {t} where tenant_id=$1", tid)
            await admin.execute("delete from tenants where id=$1", tid)
            await admin.close()

    s = summarize(results)
    print(f"\n=== {s['passed']}/{s['runs']} passed ({s['pass_rate']:.0%}) | avg {s['avg_seconds']}s | {s['total_tokens']} tokens ===")
    if s["failed_cases"]: print("always failing:", ", ".join(s["failed_cases"]))
    if s["flaky_cases"]: print("flaky:", ", ".join(s["flaky_cases"]))
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    path = out / f"eval-{dt.datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({"summary": {**s, "principal": principal, "golden": pathlib.Path(a.golden).name}, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("report:", path)
    sys.exit(0 if s["pass_rate"] >= a.min_pass else 1)

if __name__ == "__main__":
    asyncio.run(main())
