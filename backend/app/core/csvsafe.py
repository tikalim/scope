"""Cellule de tableur neutralisée (injection de formules CSV), commune à tous les exports."""
from __future__ import annotations

import re

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_FORMULA = ("=", "+", "-", "@", "＝", "＋", "－", "＠")


def csv_cell(v) -> str:
    """Une valeur qui commence par = + - @ (y compris après des espaces, ou en pleine chasse), une tabulation ou un retour
    n'est pas interprétée comme formule par un tableur ; caractères de contrôle retirés."""
    s = "" if v is None else str(v)
    s = _CTRL.sub("", s)
    head = s.lstrip("  　")[:1]
    return "'" + s if s[:1] in ("\t", "\r") or head in _FORMULA else s
