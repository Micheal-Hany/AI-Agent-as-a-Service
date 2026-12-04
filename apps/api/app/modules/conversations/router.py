from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from app.core.security import TenantCtx, current_tenant, tenant_db, require_scope
from app.modules.runtime.loop import run_turn

router = APIRouter(prefix="/v1")

class NewConversation(BaseModel):
    agent_id: str
    channel: str = "api"
    external_user_ref: str | None = None

class NewMessage(BaseModel):
    content: str = Field(min_length=1, max_length=4000)

async def _agent(db, agent_id):
    r = (await db.execute(text("select * from agents where id=:i and status='published'"),
                          {"i": agent_id})).mappings().first()
    if not r:
        raise HTTPException(404, "agent not found or not published")
    return dict(r)

@router.post("/conversations")
async def create_conversation(body: NewConversation, ctx: TenantCtx = Depends(current_tenant), db=Depends(tenant_db)):
    require_scope(ctx, "chat")
    await _agent(db, body.agent_id)
    r = await db.execute(text(
        "insert into conversations(tenant_id,agent_id,channel,external_user_ref) "
        "values(:t,:a,:c,:e) returning id"),
        {"t": ctx.id, "a": body.agent_id, "c": body.channel, "e": body.external_user_ref})
    return {"conversation_id": str(r.scalar_one())}

@router.post("/conversations/{cid}/messages")
async def send_message(cid: str, body: NewMessage, ctx: TenantCtx = Depends(current_tenant), db=Depends(tenant_db)):
    require_scope(ctx, "chat")
    conv = (await db.execute(text("select agent_id from conversations where id=:i"), {"i": cid})).mappings().first()
    if not conv:
        raise HTTPException(404, "conversation not found")
    agent = await _agent(db, str(conv["agent_id"]))
    res = await run_turn(ctx, db, agent, cid, body.content)
    return {"message_id": res.message_id, "execution_id": res.execution_id,
            "content": res.content, "status": res.status, "needs": None}

@router.get("/conversations/{cid}/messages")
async def list_messages(cid: str, ctx: TenantCtx = Depends(current_tenant), db=Depends(tenant_db)):
    rows = (await db.execute(text(
        "select id, role, content, created_at from messages where conversation_id=:c order by created_at"),
        {"c": cid})).mappings().all()
    return [dict(r) for r in rows]

@router.get("/executions/{eid}")
async def get_execution(eid: str, ctx: TenantCtx = Depends(current_tenant), db=Depends(tenant_db)):
    require_scope(ctx, "admin")
    ex = (await db.execute(text("select * from executions where id=:i"), {"i": eid})).mappings().first()
    if not ex:
        raise HTTPException(404)
    tools = (await db.execute(text(
        "select capability, capability_version, params, policy_decision, policy_reason, "
        "result_summary, error, duration_ms from tool_executions where execution_id=:i order by created_at"),
        {"i": eid})).mappings().all()
    return {"execution": dict(ex), "tool_calls": [dict(t) for t in tools]}
