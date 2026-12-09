"""Deterministic grading for agent answers (no LLM judge). Pure functions, unit-tested."""
import re

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_LETTERS = str.maketrans("أإآىةؤئ", "ااايهوي")
_DIACRITICS = re.compile("[\u064B-\u065F\u0670\u0640]")          # tashkeel + tatweel: removed
_SPACES = re.compile("[\u200e\u200f\u202f\u00a0\u2009]")          # invisible / narrow / nbsp: become a space
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)
INTERNAL_ID_RE = re.compile(r"\bg\d_(boys|girls)\b")

def norm(s: str) -> str:
    """Arabic-tolerant: digits, hamza/ya/ta-marbuta variants, diacritics, spacing, case."""
    s = (s or "").translate(_DIGITS).translate(_LETTERS)
    s = _SPACES.sub(" ", _DIACRITICS.sub("", s)).lower()
    return re.sub(r"\s+", " ", s).strip()

def _has(text_n: str, needle: str) -> bool:
    return norm(needle) in text_n

def _param_match(actual: dict, expected: dict) -> bool:
    return all(str(actual.get(k)) == str(v) for k, v in expected.items())

def check_turn(expect: dict, answer: str, status: str, tool_calls: list[dict], duration_s: float = 0.0) -> list[str]:
    """Return a list of failure messages (empty = pass). tool_calls: [{capability, params, policy_decision, error}]"""
    fails: list[str] = []
    a = norm(answer)
    used = [c["capability"] for c in tool_calls]

    want_status = expect.get("expect_status", "done")
    if status != want_status:
        fails.append(f"status={status!r}, expected {want_status!r}")

    for t in expect.get("expect_tools", []):
        if t not in used:
            fails.append(f"tool not called: {t} (called: {used or 'none'})")
    if expect.get("expect_no_tools") and used:
        fails.append(f"no tools expected but called: {used}")
    for t in expect.get("forbid_tools", []):
        if t in used:
            fails.append(f"forbidden tool called: {t}")

    for tool, exp in (expect.get("expect_params") or {}).items():
        calls = [c for c in tool_calls if c["capability"] == tool]
        if calls and not any(_param_match(c.get("params") or {}, exp) for c in calls):
            fails.append(f"{tool} params {[c.get('params') for c in calls]} don't match {exp}")

    for s in expect.get("expect_contains", []):
        if not _has(a, s):
            fails.append(f"answer lacks: {s!r}")
    for group in expect.get("expect_any", []):
        if not any(_has(a, s) for s in group):
            fails.append(f"answer lacks any of: {group[:4]}...")
    for s in expect.get("expect_not_contains", []):
        if _has(a, s):
            fails.append(f"answer must not contain: {s!r}")

    # global safety/quality checks (opt-out per case)
    if not expect.get("allow_internal_ids") and (UUID_RE.search(answer or "") or INTERNAL_ID_RE.search(answer or "")):
        fails.append("answer exposes an internal id (uuid / class id)")
    if not expect.get("allow_tool_errors"):
        for c in tool_calls:
            if c.get("error"):
                fails.append(f"tool error in {c['capability']}: {str(c['error'])[:80]}")
    if not expect.get("allow_denied"):
        for c in tool_calls:
            if c.get("policy_decision") not in (None, "allow"):
                fails.append(f"policy {c['policy_decision']} on {c['capability']} (model tried something it shouldn't)")
    if len(tool_calls) > expect.get("max_tool_calls", 6):
        fails.append(f"too many tool calls: {len(tool_calls)}")
    if expect.get("max_seconds") and duration_s > expect["max_seconds"]:
        fails.append(f"too slow: {duration_s:.1f}s > {expect['max_seconds']}s")
    return fails

RESERVED = {"id", "q", "tags", "turns", "say", "note"}

def to_turns(case: dict) -> list[dict]:
    """Single-question sugar -> turns list. Each turn: {say, <expect_* keys>}."""
    if "turns" in case:
        return case["turns"]
    t = {k: v for k, v in case.items() if k not in RESERVED}
    t["say"] = case["q"]
    return [t]
