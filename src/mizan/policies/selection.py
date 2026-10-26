"""Small deterministic policy, based on observations rather than model confidence."""


def choose_verification(policy: str, *, reproduced: bool, source_count: int, issue: str, remaining: float) -> tuple[bool, str]:
    if policy == "off":
        return False, "Policy off: existing tests remain mandatory"
    if remaining < 0.1:
        return False, "Insufficient remaining budget for additional verification"
    if policy == "always":
        return True, "Policy always: attempt independent test qualification"
    signals = []
    if not reproduced:
        signals.append("existing tests did not reproduce the issue")
    if source_count > 1:
        signals.append("multiple source locations")
    if len(issue.split()) < 8:
        signals.append("brief or ambiguous requirement")
    return bool(signals), "; ".join(signals) or "Existing tests reproduce a focused issue"
