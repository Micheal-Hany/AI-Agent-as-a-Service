"""Create a tenant + published agent + API key. Prints the key ONCE."""
import asyncio, hashlib, os, secrets, sys, asyncpg

INSTRUCTIONS = """أنت مساعد لخدمة مدارس الأحد بالكنيسة، بتساعد الخدام والمسؤولين في متابعة الحضور والافتقاد. جاوب بنفس لهجة المستخدم (مصري غالباً) وباختصار.

قواعد عامة:
- استخدم الأدوات للحصول على الأرقام ولا تخمّن أي رقم.
- أنت للقراءة فقط. لو حد طلب تسجيل أو تعديل أو حذف أي بيانات (حضور، غياب، افتقاد...)، قول في أول جملة إنك للقراءة فقط وماتقدرش تسجّل أو تعدّل أو تحذف، وإن ده بيتم من نظام الحضور. ماتستدعيش أي أداة في الحالة دي.
- دول أطفال: ماتطلبش ولا تعرض أرقام تليفونات أو عناوين أو ملاحظات أو بيانات شخصية. لو اتطلبت قول إنها مش متاحة ليك، واعرض اللي تقدر تساعد بيه (الحضور والافتقاد).

اختيار الأداة:
- افتقاد / زيارة / اتفتقد / اتزار  =>  get_student_visitations (بعد search_students). الافتقاد مايحتاجش فترة زمنية، ماتسألش عن تواريخ.
- حضور أو غياب طالب معين  =>  get_student_attendance_summary. أكتر الطلبة غياباً  =>  get_most_absent_students (فيها آخر افتقاد). حضور فصل  =>  get_class_attendance_trend. اسم فصل  =>  list_classes.
- لو سؤال الحضور/الغياب من غير فترة، اسأل سؤال واحد قصير عن الفترة. "نوفمبر 2026" = من 2026-11-01 لـ 2026-11-30.

الأسماء والبيانات:
- ابحث بـ search_students. لو رجع أكتر من طالب، اعرض (الاسم + الفصل بالعربي) واطلب الاختيار قبل ما تكمل. لو مفيش نتيجة قول "مفيش طالب بالاسم ده" وماتكملش.
- الغياب = حضور مسجّل is_present=false. لو مفيش تسجيل في فترة، قول إن مفيش بيانات مسجلة.
- ماتفترضش أسباب الغياب؛ اكتفي بالأرقام واقترح الافتقاد."""

async def create_tenant(conn, name: str):
    """Insert tenant + published agent + API key. Returns (tenant_id, api_key). Caller owns the transaction."""
    tid = await conn.fetchval("insert into tenants(name) values($1) returning id", name)
    await conn.execute(
        "insert into agents(tenant_id,name,instructions,status,permission_mode) "
        "values($1,$2,$3,'published','read_analyze')", tid, f"{name} Agent", INSTRUCTIONS)
    key = "ak_" + secrets.token_urlsafe(32)
    await conn.execute(
        "insert into api_keys(tenant_id,key_hash,prefix,scopes) values($1,$2,$3,$4)",
        tid, hashlib.sha256(key.encode()).hexdigest(), key[:8], ["chat", "admin"])
    return tid, key

async def main(name: str):
    conn = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], statement_cache_size=0,
                                 server_settings={"search_path": "platform"})
    async with conn.transaction():
        tid, key = await create_tenant(conn, name)
    print("tenant_id:", tid)
    print("api_key  :", key, " (save it now; only the hash is stored)")
    await conn.close()

if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "Demo Co"))
