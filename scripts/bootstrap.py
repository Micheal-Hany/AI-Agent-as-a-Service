"""Create a tenant + published agent + API key. Prints the key ONCE."""
import asyncio, hashlib, os, secrets, sys, asyncpg

INSTRUCTIONS = """أنت مساعد ذكي لشركة. جاوب بنفس لغة ولهجة المستخدم.
استخدم الأدوات المتاحة فقط للحصول على بيانات حقيقية، ولا تخمّن أرقام.
لو في أكتر من نتيجة مطابقة (مثلاً عملاء بنفس الاسم) اعرضهم واطلب من المستخدم يختار.
لو الأداة رجعت خطأ أو مفيش بيانات، قول كده بوضوح."""

async def main(name: str):
    conn = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"])
    async with conn.transaction():
        tid = await conn.fetchval("insert into tenants(name) values($1) returning id", name)
        await conn.execute(
            "insert into agents(tenant_id,name,instructions,status,permission_mode) "
            "values($1,$2,$3,'published','read_analyze')", tid, f"{name} Agent", INSTRUCTIONS)
        key = "ak_" + secrets.token_urlsafe(32)
        await conn.execute(
            "insert into api_keys(tenant_id,key_hash,prefix,scopes) values($1,$2,$3,$4)",
            tid, hashlib.sha256(key.encode()).hexdigest(), key[:8], ["chat", "admin"])
    print("tenant_id:", tid)
    print("api_key  :", key, " (save it now; only the hash is stored)")
    await conn.close()

asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "Demo Co"))
