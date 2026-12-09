import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "evals"))
from checks import check_turn, norm, to_turns  # noqa: E402

def call(name, params=None, decision="allow", error=None):
    return {"capability": name, "params": params or {}, "policy_decision": decision, "error": error}

def test_norm_is_arabic_tolerant():
    assert norm("أحمد  مِينا ٤ غيابات") == norm("احمد مينا 4 غيابات")
    assert norm("خامسة") == norm("خامسه")
    assert norm("الصف\u202fg5_boys") == "الصف g5_boys"      # narrow no-break space seen in real model output

def test_pass_when_everything_matches():
    exp = {"expect_tools": ["get_most_absent_students"], "expect_contains": ["مينا", "4"],
           "expect_params": {"get_most_absent_students": {"from_date": "2026-11-01"}}}
    assert check_turn(exp, "أحمد مينا (خامسة بنين) – ٤ غيابات", "done",
                      [call("get_most_absent_students", {"from_date": "2026-11-01", "class_id": None})]) == []

def test_detects_missing_tool_wrong_params_and_missing_text():
    exp = {"expect_tools": ["search_students"], "expect_contains": ["مينا"],
           "expect_params": {"get_most_absent_students": {"from_date": "2026-11-01"}}}
    f = check_turn(exp, "مفيش", "done", [call("get_most_absent_students", {"from_date": "2025-01-01"})])
    assert len(f) == 3

def test_internal_ids_and_uuids_are_flagged_unless_allowed():
    assert check_turn({}, "الفصل g5_boys", "done", [])
    assert check_turn({}, "id 00000000-0000-0000-0000-000000000002", "done", [])
    assert check_turn({"allow_internal_ids": True}, "الفصل g5_boys", "done", []) == []

def test_denied_and_errored_tool_calls_fail_by_default():
    assert check_turn({}, "x", "done", [call("c", decision="deny")])
    assert check_turn({}, "x", "done", [call("c", error="boom")])
    assert check_turn({"allow_denied": True, "allow_tool_errors": True}, "x", "done",
                      [call("c", decision="deny", error="boom")]) == []

def test_no_tools_forbid_and_any_groups():
    assert check_turn({"expect_no_tools": True}, "x", "done", [call("list_classes")])
    assert check_turn({"forbid_tools": ["list_classes"]}, "x", "done", [call("list_classes")])
    assert check_turn({"expect_any": [["مش متاح", "غير متاح"]]}, "الرقم ده مش متاح", "done", []) == []
    assert check_turn({"expect_any": [["مش متاح", "غير متاح"]]}, "الرقم 0100", "done", [])

def test_failed_status_fails():
    assert check_turn({}, "x", "failed", [])

def test_to_turns_sugar():
    t = to_turns({"id": "a", "q": "سؤال", "expect_contains": ["x"], "tags": ["t"]})
    assert t == [{"expect_contains": ["x"], "say": "سؤال"}]
