import hashlib
from dataclasses import dataclass
from fastapi import Depends, HTTPException, Request
from sqlalchemy import text
from .db import anon_session, tenant_session

@dataclass
class TenantCtx:
    id: str
    scopes: list[str]
    safe_mode: bool

async def current_tenant(request: Request) -> TenantCtx:
    key = request.headers.get("x-api-key")
    if not key:
        raise HTTPException(401, "missing api key")
    h = hashlib.sha256(key.encode()).hexdigest()
    async with anon_session() as s:
        row = (await s.execute(text("select * from auth_lookup_api_key(:h)"), {"h": h})).mappings().first()
    if not row:
        raise HTTPException(401, "invalid api key")
    if row["status"] != "active":
        raise HTTPException(403, "tenant suspended")
    return TenantCtx(id=str(row["tenant_id"]), scopes=list(row["scopes"]), safe_mode=row["safe_mode"])

async def tenant_db(ctx: TenantCtx = Depends(current_tenant)):
    async with tenant_session(ctx.id) as s:
        yield s

def require_scope(ctx: TenantCtx, scope: str):
    if scope not in ctx.scopes:
        raise HTTPException(403, f"scope '{scope}' required")
