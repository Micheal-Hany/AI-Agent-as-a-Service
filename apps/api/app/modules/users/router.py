import json, secrets
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from app.core.db import tenant_session
from app.core.passwords import hash_password
from app.core.security import TenantCtx, current_tenant, require_scope
from app.modules.capabilities.executor import run_query

router = APIRouter(prefix="/v1/users")

class UserIn(BaseModel):
    email: str = Field(min_length=5, max_length=120)
    display_name: str = Field(min_length=1, max_length=80)
    role: Literal["admin", "servant"] = "servant"
    class_ids: list[str] = []
    password: str | None = Field(default=None, min_length=10, max_length=100)

class UserPatch(BaseModel):
    display_name: str | None = None
    role: Literal["admin", "servant"] | None = None
    class_ids: list[str] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=10, max_length=100)

async def _validate_classes(ids: list[str]):
    """Reject unknown class ids when the church DB is reachable (best effort: skipped if it is not)."""
    if not ids:
        return
    try:
        rows = await run_query("select id from agent_ro.classes where id = any(cast(:ids as text[]))", {"ids": ids})
    except Exception:
        return
    unknown = sorted(set(ids) - {r["id"] for r in rows})
    if unknown:
        raise HTTPException(422, f"unknown class ids: {unknown}")

def _scope_json(ids): return json.dumps({"all": False, "class_ids": ids})

@router.post("")
async def create_user(body: UserIn, ctx: TenantCtx = Depends(current_tenant)):
    require_scope(ctx, "admin")
    await _validate_classes(body.class_ids)
    password = body.password or secrets.token_urlsafe(9)
    async with tenant_session(ctx.id) as db:
        dup = (await db.execute(text("select 1 from users where lower(email)=lower(:e)"), {"e": body.email})).first()
        if dup:
            raise HTTPException(409, "email already exists")
        r = await db.execute(text(
            "insert into users(tenant_id,email,role,display_name,password_hash,data_scope) "
            "values(:t,:e,:r,:n,:p,cast(:d as jsonb)) returning id"),
            {"t": ctx.id, "e": body.email.strip().lower(), "r": body.role, "n": body.display_name,
             "p": hash_password(password), "d": _scope_json(body.class_ids)})
        uid = r.scalar_one()
        await db.execute(text("insert into audit_events(tenant_id,actor,action,details) values(:t,:a,'user.create',cast(:d as jsonb))"),
                         {"t": ctx.id, "a": ctx.user_id or "api_key", "d": json.dumps({"user_id": str(uid), "role": body.role})})
    return {"user_id": str(uid), "email": body.email.strip().lower(), "role": body.role,
            **({"generated_password": password} if not body.password else {})}      # shown ONCE

@router.get("")
async def list_users(ctx: TenantCtx = Depends(current_tenant)):
    require_scope(ctx, "admin")
    async with tenant_session(ctx.id) as db:
        rows = (await db.execute(text("select id,email,display_name,role,data_scope,is_active,last_login_at from users order by created_at"))).mappings().all()
    return [dict(r) for r in rows]

@router.patch("/{uid}")
async def patch_user(uid: str, body: UserPatch, ctx: TenantCtx = Depends(current_tenant)):
    require_scope(ctx, "admin")
    f = body.model_dump(exclude_none=True)
    if not f:
        raise HTTPException(400, "nothing to update")
    if uid == ctx.user_id and (f.get("is_active") is False or f.get("role") == "servant"):
        raise HTTPException(400, "you cannot deactivate or demote yourself")
    if "class_ids" in f:
        await _validate_classes(f["class_ids"])
    sets, params = [], {"i": uid}
    for k, v in f.items():
        if k == "class_ids":   sets.append("data_scope = cast(:ds as jsonb)"); params["ds"] = _scope_json(v)
        elif k == "password":  sets.append("password_hash = :ph"); params["ph"] = hash_password(v)
        else:                  sets.append(f"{k} = :{k}"); params[k] = v         # keys come from the model, never the client
    async with tenant_session(ctx.id) as db:
        r = await db.execute(text(f"update users set {', '.join(sets)} where id = :i returning id"), params)
        if not r.first():
            raise HTTPException(404)
        if f.get("is_active") is False or "password" in f or "role" in f or "class_ids" in f:
            await db.execute(text("delete from user_sessions where user_id = :i"), {"i": uid})   # force re-login with new rights
        await db.execute(text("insert into audit_events(tenant_id,actor,action,details) values(:t,:a,'user.update',cast(:d as jsonb))"),
                         {"t": ctx.id, "a": ctx.user_id or "api_key", "d": json.dumps({"user_id": uid, "fields": sorted(f)})})
    return {"user_id": uid, "updated": sorted(f)}
