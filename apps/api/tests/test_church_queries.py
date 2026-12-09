"""Needs: CHURCH_ADMIN_URL (seed, superuser) + DATA_DATABASE_URL (agent_readonly, asyncpg url).
Creates/destroys its own tables in the target DB -> use a THROWAWAY database."""
import os, pathlib, asyncpg, pytest

ADMIN = os.environ.get("CHURCH_ADMIN_URL")
pytestmark = [pytest.mark.skipif(not ADMIN or not os.environ.get("DATA_DATABASE_URL"), reason="church DB env not set")]
FIX = pathlib.Path(__file__).parent / "fixtures"
VIEWS = pathlib.Path(__file__).parents[1] / "data_views/agent_views.sql"
S2, S1 = "00000000-0000-0000-0000-000000000002", "00000000-0000-0000-0000-000000000001"

async def call(cap_name, /, **kw):
    from app.modules.capabilities.registry import REGISTRY
    import app.modules.capabilities.queries  # noqa
    cap = REGISTRY[cap_name]
    p = cap.input_model(**kw)
    rows = await cap.handler(None, p)
    return [cap.output_model(**r).model_dump(mode="json") for r in rows]

async def test_name_search_is_spelling_tolerant():
    rows = await call("search_students", name="احمد")        # matches أحمد x2 and احمد x1
    assert len(rows) == 3
    assert {r["class_name_ar"] for r in rows} == {"تالتة بنين", "خامسة بنين"}

async def test_search_escapes_wildcards():
    assert await call("search_students", name="%%") == []

async def test_student_summary():
    r = await call("get_student_attendance_summary", student_id=S2, from_date="2026-11-01", to_date="2026-11-30")
    assert r == [{"session_type": "sunday_school", "present": 1, "marked": 5, "attendance_rate": 20.0}]

async def test_most_absent_and_last_visit():
    r = await call("get_most_absent_students", from_date="2026-11-01", to_date="2026-11-30")
    assert [x["absences"] for x in r] == [4, 2]
    assert r[0]["last_visit_date"] == "2026-11-15" and r[1]["last_visit_date"] is None
    assert r[0]["class_name_ar"] == "خامسة بنين"
    assert "student_id" in r[0] and not ({"phone", "parent_phone", "address", "notes"} & set(r[0]))

async def test_class_trend():
    r = await call("get_class_attendance_trend", class_id="g3_boys", from_date="2026-11-01", to_date="2026-11-30")
    assert len(r) == 5 and [x["present"] for x in r] == [2, 1, 1, 2, 2]

async def test_visitations_have_no_free_text():
    r = await call("get_student_visitations", student_id=S2)
    assert r == [{"visit_date": "2026-11-15", "was_home": True, "visited_by": "servant1"}]

async def test_agent_user_cannot_read_raw_tables():
    from app.modules.capabilities.executor import run_query
    for sql in ("select phone from public.students", "select * from public.students",
                "insert into agent_ro.visitations values (null,null,null,null)"):
        with pytest.raises(Exception):
            await run_query(sql, {})
