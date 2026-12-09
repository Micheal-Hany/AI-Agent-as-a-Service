from types import SimpleNamespace as NS
from app.modules.policy import engine

def cap(**kw): return NS(**{"name": "c", "is_write": False, "sends_external": False, **kw})
T = NS(safe_mode=False)

def test_unassigned_denied():
    assert engine.evaluate(tenant=T, agent={"permission_mode": "read_analyze"}, capability=cap(), allowed=[], tainted=False).outcome == "deny"

def test_write_readonly_denied():
    d = engine.evaluate(tenant=T, agent={"permission_mode": "read_only"}, capability=cap(is_write=True), allowed=["c"], tainted=False)
    assert d.outcome == "deny"

def test_write_needs_approval():
    d = engine.evaluate(tenant=T, agent={"permission_mode": "read_write"}, capability=cap(is_write=True), allowed=["c"], tainted=False)
    assert d.outcome == "require_approval"

def test_safe_mode_blocks_writes():
    d = engine.evaluate(tenant=NS(safe_mode=True), agent={"permission_mode": "read_write"}, capability=cap(is_write=True), allowed=["c"], tainted=False)
    assert d.outcome == "deny"

def test_egress_after_taint_denied():
    d = engine.evaluate(tenant=T, agent={"permission_mode": "read_analyze"}, capability=cap(sends_external=True), allowed=["c"], tainted=True)
    assert d.outcome == "deny"

def test_read_allowed():
    assert engine.evaluate(tenant=T, agent={"permission_mode": "read_only"}, capability=cap(), allowed=["c"], tainted=False).outcome == "allow"
