import secrets
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import text
from app.core.config import settings
from app.core.db import anon_session, tenant_session
from app.core.passwords import DUMMY_HASH, verify_password
from app.core.ratelimit import login_by_email, login_by_ip
from app.core.security import COOKIE_NAME, TenantCtx, current_tenant, scope_from, scopes_for, sha256
from app.modules.capabilities.executor import run_query

router = APIRouter(prefix="/v1/auth")

class LoginIn(BaseModel):
    email: str
    password: str
    tenant: str | None = None        # optional workspace slug; defaults to DEFAULT_TENANT_SLUG

async def class_names(ids: list[str]) -> list[str]:
    if not ids:
        return []
    try:
        rows = await run_query("select name_ar from agent_ro.classes where id = any(cast(:ids as text[])) order by sort_order", {"ids": ids})
        return [r["name_ar"] for r in rows]
    except Exception:
        return []

@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response):
    email = body.email.strip().lower()
    ip = request.client.host if request.client else "?"
    if login_by_email.blocked(email) or login_by_ip.blocked(ip):
        raise HTTPException(429, "محاولات كتير غلط، جرّب تاني بعد شوية")
    async with anon_session() as s:
        row = (await s.execute(text("select * from auth_login_lookup(:slug, :email)"),
                               {"slug": body.tenant or settings.DEFAULT_TENANT_SLUG, "email": email})).mappings().first()
    pw_ok = verify_password(body.password, row["password_hash"] if row else DUMMY_HASH)   # always hash: no timing leak
    if not (row and pw_ok and row["is_active"]):
        login_by_email.hit(email); login_by_ip.hit(ip)
        raise HTTPException(401, "الإيميل أو كلمة السر غلط")
    login_by_email.reset(email)
    token = secrets.token_urlsafe(32)
    async with tenant_session(str(row["tenant_id"])) as db:
        await db.execute(text("insert into user_sessions(tenant_id,user_id,token_hash,expires_at) "
                              "values(:t,:u,:h, now() + make_interval(hours => :hrs))"),
                         {"t": str(row["tenant_id"]), "u": str(row["user_id"]), "h": sha256(token), "hrs": settings.SESSION_HOURS})
        await db.execute(text("update users set last_login_at = now() where id = :u"), {"u": str(row["user_id"])})
    response.set_cookie(COOKIE_NAME, token, httponly=True, samesite="strict", secure=settings.COOKIE_SECURE,
                        max_age=settings.SESSION_HOURS * 3600, path="/")
    scope = scope_from(row["role"], row["data_scope"])
    return {"name": row["display_name"], "role": row["role"], "all_classes": scope is None,
            "classes": await class_names(scope or [])}

@router.get("/me")
async def me(ctx: TenantCtx = Depends(current_tenant)):
    if not ctx.user_id:
        return {"service": True, "scopes": ctx.scopes}
    return {"name": ctx.display_name, "role": ctx.role, "is_admin": "admin" in ctx.scopes,
            "all_classes": ctx.class_scope is None, "classes": await class_names(ctx.class_scope or [])}

@router.post("/logout")
async def logout(request: Request, response: Response, ctx: TenantCtx = Depends(current_tenant)):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        auth = request.headers.get("authorization", "")
        token = auth[7:] if auth.lower().startswith("bearer ") else None
    if token:
        async with tenant_session(ctx.id) as db:
            await db.execute(text("delete from user_sessions where token_hash = :h"), {"h": sha256(token)})
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}
