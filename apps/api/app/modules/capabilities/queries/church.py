"""Tier-1 registered queries for the church service DB. All read from the agent_ro.* views only.
Every query enforces the caller's class scope (ctx.class_scope: None = all classes) inside the backend."""
from datetime import date
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, Field
from ..registry import ScopeError, capability
from ..executor import run_query

SessionType = Literal["mass", "sunday_school", "tasbeha"]

# Arabic spelling normalisation (أإآ->ا ى->ي ة->ه ؤ->و ئ->ي), applied on both sides of a name match.
_FROM, _TO = "أإآىةؤئ", "ااايهوي"
_TBL = str.maketrans(_FROM, _TO)

def _norm(s: str) -> str:
    return s.translate(_TBL).lower().strip()

def _like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

def _scope(ctx) -> list[str] | None:
    s = getattr(ctx, "class_scope", None)
    return None if s is None else list(s)

def _in_scope_sql(col: str) -> str:
    return f"(cast(:scope as text[]) is null or {col} = any(cast(:scope as text[])))"

def _check_class(ctx, class_id: str | None):
    scope = _scope(ctx)
    if scope is not None and class_id is not None and class_id not in scope:
        raise ScopeError("الفصل ده مش من الفصول المسموحة ليك")

async def _check_student(ctx, student_id: UUID):
    scope = _scope(ctx)
    if scope is None:
        return
    rows = await run_query("select class_id from agent_ro.students where id = :sid", {"sid": student_id})
    if not rows or rows[0]["class_id"] not in scope:
        raise ScopeError("الطالب ده مش من الفصول المسموحة ليك")

# ---------- list_classes ----------
class NoParams(BaseModel):
    pass

class ClassRow(BaseModel):
    id: str
    name_ar: str
    grade: int
    gender: str
    stage_id: str

@capability("list_classes", "List the classes the user may see (id, Arabic name, grade, gender, stage). Use it to map a class name the user said to its class id.",
            NoParams, ClassRow)
async def list_classes(ctx, p: NoParams):
    return await run_query(
        f"select id, name_ar, grade, gender, stage_id from agent_ro.classes where {_in_scope_sql('id')} order by sort_order",
        {"scope": _scope(ctx)})

# ---------- search_students ----------
class SearchStudentsIn(BaseModel):
    name: str = Field(min_length=2, max_length=60, description="Part of the student's name (Arabic).")
    class_id: str | None = Field(default=None, description="Optional class id to narrow the search.")

class StudentRow(BaseModel):
    id: UUID
    full_name: str
    class_id: str
    class_name_ar: str | None = None
    grade: int
    is_active: bool | None = None

@capability("search_students", "Search ACTIVE students by name (spelling-tolerant). Returns up to 10 matches; if more than one, ask the user which one.",
            SearchStudentsIn, StudentRow)
async def search_students(ctx, p: SearchStudentsIn):
    return await run_query(f"""
        select s.id, s.full_name, s.class_id, c.name_ar as class_name_ar, s.grade, s.is_active
        from agent_ro.students s left join agent_ro.classes c on c.id = s.class_id
        where s.is_active
          and translate(lower(s.full_name), :f, :t) like '%' || :name || '%' escape '\\'
          and (cast(:class_id as text) is null or s.class_id = :class_id)
          and {_in_scope_sql('s.class_id')}
        order by s.full_name limit 10""",
        {"f": _FROM, "t": _TO, "name": _like_escape(_norm(p.name)), "class_id": p.class_id, "scope": _scope(ctx)})

# ---------- get_student_attendance_summary ----------
class RangeStudentIn(BaseModel):
    student_id: UUID
    from_date: date
    to_date: date

class AttSummaryRow(BaseModel):
    session_type: str
    present: int
    marked: int
    attendance_rate: float | None = None

@capability("get_student_attendance_summary",
            "ATTENDANCE / ABSENCE of one student (حضور / غياب) per session type (mass / sunday_school / tasbeha): present, recorded (marked) and rate %. Needs a date range. NOT for home visits.",
            RangeStudentIn, AttSummaryRow)
async def get_student_attendance_summary(ctx, p: RangeStudentIn):
    await _check_student(ctx, p.student_id)
    return await run_query("""
        select a.session_type,
               count(*) filter (where a.is_present) as present,
               count(*) as marked,
               round(100.0 * count(*) filter (where a.is_present) / nullif(count(*), 0), 1) as attendance_rate
        from agent_ro.attendance a
        where a.student_id = :student_id and a.attendance_date between :from_date and :to_date
        group by a.session_type order by a.session_type""", p.model_dump())

# ---------- get_class_attendance_trend ----------
class ClassTrendIn(BaseModel):
    class_id: str
    from_date: date
    to_date: date
    session_type: SessionType | None = None

class TrendRow(BaseModel):
    attendance_date: date
    session_type: str
    present: int
    marked: int

@capability("get_class_attendance_trend", "Per date and session type: how many students of the class were present vs recorded. Inclusive date range.",
            ClassTrendIn, TrendRow)
async def get_class_attendance_trend(ctx, p: ClassTrendIn):
    _check_class(ctx, p.class_id)
    return await run_query(f"""
        select a.attendance_date, a.session_type,
               count(*) filter (where a.is_present) as present, count(*) as marked
        from agent_ro.attendance a join agent_ro.students s on s.id = a.student_id
        where s.class_id = :class_id and a.attendance_date between :from_date and :to_date
          and (cast(:session_type as text) is null or a.session_type = :session_type)
          and {_in_scope_sql('s.class_id')}
        group by a.attendance_date, a.session_type order by a.attendance_date, a.session_type""",
        {**p.model_dump(), "scope": _scope(ctx)})

# ---------- get_most_absent_students ----------
class MostAbsentIn(BaseModel):
    from_date: date
    to_date: date
    class_id: str | None = None
    session_type: SessionType | None = None

class AbsentRow(BaseModel):
    student_id: UUID
    full_name: str
    class_id: str
    class_name_ar: str | None = None
    absences: int
    marked: int
    last_visit_date: date | None = None

@capability("get_most_absent_students",
            "Top 15 active students with the most recorded absences in the range (optionally one class / session type), with their last visitation date (null = never visited).",
            MostAbsentIn, AbsentRow)
async def get_most_absent_students(ctx, p: MostAbsentIn):
    _check_class(ctx, p.class_id)
    return await run_query(f"""
        select s.id as student_id, s.full_name, s.class_id, c.name_ar as class_name_ar,
               count(*) filter (where not a.is_present) as absences,
               count(*) as marked,
               (select max(v.visit_date) from agent_ro.visitations v where v.student_id = s.id) as last_visit_date
        from agent_ro.students s join agent_ro.attendance a on a.student_id = s.id
        left join agent_ro.classes c on c.id = s.class_id
        where s.is_active and a.attendance_date between :from_date and :to_date
          and (cast(:class_id as text) is null or s.class_id = :class_id)
          and (cast(:session_type as text) is null or a.session_type = :session_type)
          and {_in_scope_sql('s.class_id')}
        group by s.id, s.full_name, s.class_id, c.name_ar
        having count(*) filter (where not a.is_present) > 0
        order by absences desc, s.full_name limit 15""", {**p.model_dump(), "scope": _scope(ctx)})

# ---------- get_student_visitations ----------
class StudentIdIn(BaseModel):
    student_id: UUID

class VisitRow(BaseModel):
    visit_date: date
    was_home: bool | None = None
    visited_by: str

@capability("get_student_visitations", "Home visitations of one student (الافتقاد / الزيارات المنزلية): date, was he home, who visited; latest 20. Use for ANY question about افتقاد or زيارة. Needs only student_id, NO dates. Free-text notes are not available.",
            StudentIdIn, VisitRow)
async def get_student_visitations(ctx, p: StudentIdIn):
    await _check_student(ctx, p.student_id)
    return await run_query("""
        select visit_date, was_home, visited_by from agent_ro.visitations
        where student_id = :student_id order by visit_date desc limit 20""", p.model_dump())
