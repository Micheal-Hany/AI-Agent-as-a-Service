"""Run against the REAL church DB with the agent's URL. Read-only checks; changes nothing.
   DATA_DATABASE_URL=postgresql+asyncpg://agent_readonly:...@host:5432/postgres?ssl=require python scripts/verify_data_access.py
"""
import asyncio, os, sys, asyncpg

async def expect_fail(conn, sql, label):
    try:
        async with conn.transaction():
            await conn.execute(sql)
    except Exception as e:
        print(f"  OK   {label}: blocked ({type(e).__name__})"); return True
    print(f"  FAIL {label}: was ALLOWED"); return False

async def main():
    url = os.environ["DATA_DATABASE_URL"].replace("postgresql+asyncpg", "postgresql")
    conn = await asyncpg.connect(url, statement_cache_size=0)
    ok = True
    print("server  :", await conn.fetchval("select version()"))
    print("user    :", await conn.fetchval("select current_user"), "| port/host via URL")
    print("pooler? :", "pooler" in url, "(session pooler host contains 'pooler'; port 6543 = transaction pooler)")
    print("default_transaction_read_only =", await conn.fetchval("show default_transaction_read_only"))
    async with conn.transaction():
        await conn.execute("set transaction read only")
        print("read-only txn works; transaction_read_only =", await conn.fetchval("show transaction_read_only"))
    print("agent_ro.students rows :", await conn.fetchval("select count(*) from agent_ro.students"))
    print("agent_ro.attendance    :", await conn.fetch("select is_present, count(*) from agent_ro.attendance group by 1 order by 1"))
    print("must be blocked:")
    ok &= await expect_fail(conn, "select * from public.students limit 1", "raw public.students")
    ok &= await expect_fail(conn, "select password_plain from public.servants limit 1", "servants.password_plain")
    ok &= await expect_fail(conn, "select * from public.app_users limit 1", "public.app_users")
    ok &= await expect_fail(conn, "select * from public.donations limit 1", "public.donations")
    ok &= await expect_fail(conn, "update agent_ro.students set full_name = full_name", "write via view")
    ok &= await expect_fail(conn, "create table public.agent_probe(x int)", "create table")
    await conn.close()
    print("RESULT:", "ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED - do not go live")
    sys.exit(0 if ok else 1)

asyncio.run(main())
