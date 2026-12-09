import json, re
from sqlalchemy import text

_SECRET = re.compile(r"(pass|secret|token|key|authorization)", re.I)

def redact(obj):
    if isinstance(obj, dict):
        return {k: "***" if _SECRET.search(k) else redact(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    return obj

async def start_execution(db, ctx, agent, conversation_id, model) -> str:
    r = await db.execute(text(
        "insert into executions(tenant_id,conversation_id,agent_id,model) "
        "values(:t,:c,:a,:m) returning id"),
        {"t": ctx.id, "c": str(conversation_id), "a": str(agent["id"]), "m": model})
    return str(r.scalar_one())

async def log_tool(db, ctx, execution_id, cap_name, version, params, decision, result_summary, error, duration_ms):
    await db.execute(text(
        "insert into tool_executions(tenant_id,execution_id,capability,capability_version,params,"
        "policy_decision,policy_reason,result_summary,error,duration_ms) "
        "values(:t,:e,:c,:v,cast(:p as jsonb),:d,:r,cast(:s as jsonb),:err,:ms)"),
        {"t": ctx.id, "e": execution_id, "c": cap_name, "v": version,
         "p": json.dumps(redact(params), default=str), "d": decision.outcome, "r": decision.reason,
         "s": json.dumps(result_summary, default=str) if result_summary is not None else None,
         "err": error, "ms": duration_ms})

async def finish_execution(db, execution_id, status, prompt_tokens, completion_tokens, duration_ms, reasoning_summary=None, error=None):
    await db.execute(text(
        "update executions set status=:s, prompt_tokens=:p, completion_tokens=:c, "
        "duration_ms=:d, reasoning_summary=:r, error=:e where id=:id"),
        {"s": status, "p": prompt_tokens, "c": completion_tokens, "d": duration_ms,
         "r": reasoning_summary, "e": error, "id": execution_id})
