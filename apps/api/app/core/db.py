from contextlib import asynccontextmanager
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from .config import settings

engine = create_async_engine(
    settings.DATABASE_URL, pool_pre_ping=True, pool_size=10, max_overflow=5,
    # safe behind Supabase poolers (session or transaction mode). Tenant id is set with
    # set_config(..., is_local=true) inside the request transaction, so it never leaks across pooled connections.
    connect_args={"statement_cache_size": 0, "prepared_statement_cache_size": 0,
                  "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__"},
)

@asynccontextmanager
async def tenant_session(tenant_id):
    """One transaction per request; app.tenant_id is LOCAL to it (RLS enforces isolation)."""
    async with AsyncSession(engine, expire_on_commit=False) as s:
        async with s.begin():
            await s.execute(text("select set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
            yield s

@asynccontextmanager
async def anon_session():
    """No tenant set -> RLS returns nothing. Only for calling auth_lookup_api_key()."""
    async with AsyncSession(engine) as s:
        async with s.begin():
            yield s
