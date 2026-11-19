"""Shape of a check result, shared by conformance and per-case checks.

A check is ``{"paso": bool, "detalle": str, "dura": bool}``. Hard checks
(``dura``) decide the verdict; soft ones are reported but never fail a case.
"""
from __future__ import annotations


def chequeo(paso: bool, detalle: str, dura: bool = True) -> dict:
    return {"paso": bool(paso), "detalle": detalle, "dura": dura}


def desde_fallas(fallas: list[str], dura: bool = True) -> dict:
    """A check that passes when nothing was found wrong."""
    return chequeo(not fallas, "; ".join(fallas) if fallas else "ok", dura)


def aprobado(checks: dict[str, dict]) -> bool:
    """True when every hard check passed."""
    return all(c["paso"] for c in checks.values() if c["dura"])
