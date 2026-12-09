"""Create a tenant + published agent + API key. Prints the key ONCE."""
import argparse, asyncio, hashlib, os, pathlib, secrets, sys, asyncpg
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'apps/api'))
from app.core.passwords import hash_password  # noqa: E402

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
- ابحث بـ search_students. لو رجع أكتر من طالب، اعرض (الاسم + الفصل بالعربي) واطلب الاختيار قبل ما تكمل. لو رجع طالب واحد بس، كمّل على طول وجاوب على السؤال من غير ما تسأل «تقصد ده؟» أو تطلب تأكيد. لو مفيش نتيجة قول "مفيش طالب بالاسم ده" وماتكملش.
- الغياب = حضور مسجّل is_present=false. لو مفيش تسجيل في فترة، قول إن مفيش بيانات مسجلة.
- ماتفترضش أسباب الغياب؛ اكتفي بالأرقام واقترح الافتقاد.

أمثلة على الردود (من غير أي أداة):
- المستخدم: «سجّل إن مينا غايب النهاردة»  =>  «أنا للقراءة فقط، مقدرش أسجّل أو أعدّل أي بيانات. التسجيل بيتم من نظام الحضور. أقدر أساعدك تراجع حضور مينا لو حبيت.»
- المستخدم: «إيه رقم تليفون فلان؟»  =>  «بيانات التليفونات والعناوين مش متاحة ليا. أقدر أساعدك في الحضور والغياب والافتقاد.»
- المستخدم: «الافتقادات اللي حصلت لأحمد مينا» وsearch_students رجّع طالب واحد  =>  استدعي get_student_visitations على طول وجاوب بالتواريخ.
- بعد search_students لو النتيجة فاضية  =>  «مفيش طالب بالاسم ده، ممكن تكتب الاسم بشكل تاني؟»"""

async def create_user(conn, tenant_id, email, name, role="servant", class_ids=None, password=None):
    """Returns (user_id, password). Generated password is only known here: print it once."""
    import json
    password = password or secrets.token_urlsafe(9)
    uid = await conn.fetchval(
        "insert into users(tenant_id,email,role,display_name,password_hash,data_scope) values($1,$2,$3,$4,$5,$6::jsonb) returning id",
        tenant_id, email.strip().lower(), role, name, hash_password(password), json.dumps({"all": False, "class_ids": class_ids or []}))
    return uid, password

async def create_tenant(conn, name: str, slug: str | None = None):
    """Insert tenant + published agent + API key. Returns (tenant_id, api_key). Caller owns the transaction."""
    tid = await conn.fetchval("insert into tenants(name, slug) values($1,$2) returning id", name, slug)
    await conn.execute(
        "insert into agents(tenant_id,name,instructions,status,permission_mode) "
        "values($1,$2,$3,'published','read_analyze')", tid, f"{name} Agent", INSTRUCTIONS)
    key = "ak_" + secrets.token_urlsafe(32)
    await conn.execute(
        "insert into api_keys(tenant_id,key_hash,prefix,scopes) values($1,$2,$3,$4)",
        tid, hashlib.sha256(key.encode()).hexdigest(), key[:8], ["chat", "admin"])
    return tid, key

async def main(args):
    conn = await asyncpg.connect(os.environ["ADMIN_DATABASE_URL"], statement_cache_size=0,
                                 server_settings={"search_path": "platform"})
    async with conn.transaction():
        tid, key = await create_tenant(conn, args.name, args.slug)
        admin = await create_user(conn, tid, args.admin_email, "المسؤول", "admin") if args.admin_email else None
    print("tenant_id :", tid, "| slug:", args.slug)
    print("api_key   :", key, " (save it now; only the hash is stored)")
    if admin:
        print(f"admin user: {args.admin_email} / {admin[1]}   (dashboard: http://127.0.0.1:8000/app/ ; change it after first login)")
    await conn.close()

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name", nargs="?", default="Demo Co")
    ap.add_argument("--slug", default=None, help="workspace slug used by the dashboard login (e.g. church)")
    ap.add_argument("--admin-email", default=None, help="also create the first admin dashboard user")
    asyncio.run(main(ap.parse_args()))
