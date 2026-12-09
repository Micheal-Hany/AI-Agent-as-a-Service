"""Safe executor for the BUSINESS database: read-only txn, timeout, row cap, bound params."""
from uuid import uuid4
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from app.core.config import settings

_data_engine = create_async_engine(
    settings.DATA_DATABASE_URL, pool_pre_ping=True, pool_size=5, max_overflow=2,
    # safe behind Supabase poolers (session OR transaction mode): no cached/named prepared statements
    connect_args={"statement_cache_size": 0, "prepared_statement_cache_size": 0,
                  "prepared_statement_name_func": lambda: f"__asyncpg_{uuid4()}__"},
) if settings.DATA_DATABASE_URL else None

async def run_query(sql: str, params: dict, timeout_s: int = 10, max_rows: int = 200) -> list[dict]:
    if _data_engine is None:
        raise RuntimeError("DATA_DATABASE_URL is not configured")
    async with _data_engine.connect() as conn:
        async with conn.begin():
            await conn.execute(text("set transaction read only"))
            await conn.execute(text(f"set local statement_timeout = {int(timeout_s) * 1000}"))
            res = await conn.execute(text(sql), params)
            return [dict(r) for r in res.mappings().fetchmany(max_rows)]
