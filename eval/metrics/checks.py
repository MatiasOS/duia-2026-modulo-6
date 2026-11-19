"""Shape of a check result, shared by conformance and per-case checks.

A check is ``{"passed": bool, "detail": str, "hard": bool}``. Hard checks
decide the verdict; soft ones are reported but never fail a case.
"""
from __future__ import annotations


def check(passed: bool, detail: str, hard: bool = True) -> dict:
    return {"passed": bool(passed), "detail": detail, "hard": hard}


def from_failures(failures: list[str], hard: bool = True) -> dict:
    """A check that passes when nothing was found wrong."""
    return check(not failures, "; ".join(failures) if failures else "ok", hard)


def hard_checks_pass(checks: dict[str, dict]) -> bool:
    """True when every hard check passed."""
    return all(c["passed"] for c in checks.values() if c["hard"])
