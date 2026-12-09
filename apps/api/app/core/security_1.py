import hashlib
from dataclasses import dataclass
from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyHeader
from sqlalchemy import text
from .db import anon_session, tenant_session

api_key_header = APIKeyHeader(name="x-api-key", auto_error=False)

@dataclass
class TenantCtx:
    id: str
    scopes: list[str]
    safe_mode: bool

async def current_tenant(key: str | None = Security(api_key_header)) -> TenantCtx:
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
