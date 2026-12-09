import hashlib, json
from dataclasses import dataclass
from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader, HTTPBearer
from sqlalchemy import text
from .db import anon_session

COOKIE_NAME = "session"
api_key_header = APIKeyHeader(name="x-api-key", auto_error=False)
bearer = HTTPBearer(auto_error=False)

@dataclass
class TenantCtx:
    id: str
    scopes: list[str]
    safe_mode: bool
    user_id: str | None = None               # set for dashboard users, None for API keys
    role: str | None = None                  # 'admin' | 'servant'
    display_name: str | None = None
    class_scope: list[str] | None = None     # None = all classes; [] = none; else only these class ids

def sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()

def scope_from(role: str, data_scope) -> list[str] | None:
    """admin -> everything. servant -> only listed class ids (fail-closed: missing/invalid scope = no classes)."""
    if role in ("admin", "owner"):
        return None
    try:
        ds = json.loads(data_scope) if isinstance(data_scope, str) else (data_scope or {})
        if ds.get("all") is True:
            return None
        return [str(c) for c in ds.get("class_ids", [])]
    except Exception:
        return []

def scopes_for(role: str) -> list[str]:
    return ["chat", "admin"] if role in ("admin", "owner") else ["chat"]

async def current_tenant(request: Request, key: str | None = Security(api_key_header),
                         creds=Security(bearer)) -> TenantCtx:
    if key:                                                    # service principal (API key)
        async with anon_session() as s:
            row = (await s.execute(text("select * from auth_lookup_api_key(:h)"), {"h": sha256(key)})).mappings().first()
        if not row:
            raise HTTPException(401, "invalid api key")
        if row["status"] != "active":
            raise HTTPException(403, "tenant suspended")
        return TenantCtx(id=str(row["tenant_id"]), scopes=list(row["scopes"]), safe_mode=row["safe_mode"])

    token = (creds.credentials if creds else None) or request.cookies.get(COOKIE_NAME)   # human principal (session)
    if not token:
        raise HTTPException(401, "authentication required")
    async with anon_session() as s:
        row = (await s.execute(text("select * from auth_lookup_session(:h)"), {"h": sha256(token)})).mappings().first()
    if not row:
        raise HTTPException(401, "session expired or invalid")
    if row["status"] != "active":
        raise HTTPException(403, "tenant suspended")
    return TenantCtx(id=str(row["tenant_id"]), scopes=scopes_for(row["role"]), safe_mode=row["safe_mode"],
                     user_id=str(row["user_id"]), role=row["role"], display_name=row["display_name"],
                     class_scope=scope_from(row["role"], row["data_scope"]))

def require_scope(ctx: TenantCtx, scope: str):
    if scope not in ctx.scopes:
        raise HTTPException(403, f"scope '{scope}' required")
