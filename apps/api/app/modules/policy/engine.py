from dataclasses import dataclass

@dataclass
class Decision:
    outcome: str      # allow | deny | require_approval
    reason: str = ""

def allow(): return Decision("allow")
def deny(r): return Decision("deny", r)
def require_approval(r): return Decision("require_approval", r)

def evaluate(*, tenant, agent: dict, capability, allowed: list[str], tainted: bool, params: dict | None = None) -> Decision:
    """Fail-closed: any exception => deny."""
    try:
        if capability.name not in allowed:
            return deny("capability not assigned to agent")
        scope = getattr(tenant, "class_scope", None)           # None = unrestricted
        if scope is not None and params and params.get("class_id") is not None and params["class_id"] not in scope:
            return deny("class outside the user's scope")
        if capability.is_write:
            if tenant.safe_mode:
                return deny("tenant in safe mode")
            if agent["permission_mode"] in ("read_only", "read_analyze"):
                return deny("agent is read-only")
            return require_approval("write operations require approval")
        if tainted and capability.sends_external:
            return deny("external egress blocked after untrusted data")
        return allow()
    except Exception as e:  # noqa
        return deny(f"policy error: {e}")
