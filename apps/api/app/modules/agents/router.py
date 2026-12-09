import json
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from app.core.db import tenant_session
from app.core.security import TenantCtx, current_tenant, require_scope

# Same rule as conversations: commit (leave the `async with`) BEFORE returning the response.
router = APIRouter(prefix="/v1/agents")

class AgentIn(BaseModel):
    name: str
    instructions: str
    model: str = "default"
    permission_mode: str = "read_only"
    config: dict = {}

class AgentPatch(BaseModel):
    name: str | None = None
    instructions: str | None = None
    model: str | None = None
    permission_mode: Literal["read_only", "read_analyze", "read_write"] | None = None
    config: dict | None = None

@router.post("")
async def create_agent(body: AgentIn, ctx: TenantCtx = Depends(current_tenant)):
    require_scope(ctx, "admin")
    async with tenant_session(ctx.id) as db:
        r = await db.execute(text(
            "insert into agents(tenant_id,name,instructions,model,permission_mode,config) "
            "values(:t,:n,:i,:m,:p,cast(:c as jsonb)) returning id"),
            {"t": ctx.id, "n": body.name, "i": body.instructions, "m": body.model,
             "p": body.permission_mode, "c": json.dumps(body.config)})
        aid = r.scalar_one()
    return {"agent_id": str(aid), "status": "draft"}

@router.post("/{aid}/publish")
async def publish(aid: str, ctx: TenantCtx = Depends(current_tenant)):
    require_scope(ctx, "admin")
    async with tenant_session(ctx.id) as db:
        r = await db.execute(text("update agents set status='published' where id=:i returning id"), {"i": aid})
        if not r.first():
            raise HTTPException(404)
    return {"agent_id": aid, "status": "published"}

@router.get("")
async def list_agents(ctx: TenantCtx = Depends(current_tenant)):
    async with tenant_session(ctx.id) as db:
        rows = (await db.execute(text("select id,name,status,permission_mode from agents order by created_at"))).mappings().all()
    return [dict(r) for r in rows]

@router.patch("/{aid}")
async def patch_agent(aid: str, body: AgentPatch, ctx: TenantCtx = Depends(current_tenant)):
    require_scope(ctx, "admin")
    fields = body.model_dump(exclude_none=True)
    if not fields:
        raise HTTPException(400, "nothing to update")
    sets, params = [], {"i": aid}
    for k, v in fields.items():                      # keys come from the model above, never from the client
        sets.append("config = cast(:config as jsonb)" if k == "config" else f"{k} = :{k}")
        params[k] = json.dumps(v) if k == "config" else v
    async with tenant_session(ctx.id) as db:
        r = await db.execute(text(f"update agents set {', '.join(sets)} where id = :i returning id"), params)
        if not r.first():
            raise HTTPException(404)
        await db.execute(text("insert into audit_events(tenant_id,actor,action,details) values(:t,'api_key','agent.update',cast(:d as jsonb))"),
                         {"t": ctx.id, "d": json.dumps({"agent_id": aid, "fields": sorted(fields)})})
    return {"agent_id": aid, "updated": sorted(fields)}
