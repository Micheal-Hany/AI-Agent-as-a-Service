from contextlib import asynccontextmanager
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from .config import settings

engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)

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
