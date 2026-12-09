from app.core.passwords import hash_password, verify_password
from app.core.ratelimit import SlidingWindow
from app.core.security import scope_from, scopes_for

def test_password_hashing():
    h = hash_password("Correct-Horse-9")
    assert h.startswith("scrypt$") and "Correct" not in h
    assert verify_password("Correct-Horse-9", h)
    assert not verify_password("wrong", h) and not verify_password("x", None) and not verify_password("x", "garbage")
    assert hash_password("same") != hash_password("same")            # random salt

def test_sliding_window():
    t = {"now": 0.0}
    w = SlidingWindow(3, 10, now=lambda: t["now"])
    for _ in range(3): w.hit("k")
    assert w.blocked("k") and not w.blocked("other")
    t["now"] = 11
    assert not w.blocked("k")

def test_scope_is_fail_closed():
    assert scope_from("admin", {}) is None
    assert scope_from("servant", {"all": True}) is None
    assert scope_from("servant", {"all": False, "class_ids": ["g3_boys"]}) == ["g3_boys"]
    assert scope_from("servant", {}) == [] and scope_from("servant", None) == [] and scope_from("servant", "not json") == []
    assert scopes_for("admin") == ["chat", "admin"] and scopes_for("servant") == ["chat"]
