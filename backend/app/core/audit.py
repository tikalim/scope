"""Journal d'audit : en base (consultable par les rôles autorisés) et en JSON sur stdout pour être collecté par le SIEM
(``event.dataset`` = ``scope.audit``).

Chaque ligne porte l'identifiant de la requête HTTP (en-tête X-Request-ID) et l'agent utilisateur. Le détail ne contient
jamais de secret ni de mot de passe. La garde d'audit (main.AuditGuard) inscrit toute requête modifiante d'un compte
authentifié qu'aucune route n'a déjà inscrite."""
from __future__ import annotations

import contextvars
import json
import logging
import time

log = logging.getLogger("scope.audit")

# Requête HTTP en cours : {rid, ua, ip, user, audited, exempt}
REQUEST: contextvars.ContextVar = contextvars.ContextVar("scope_request", default=None)


def bind_user(username: str) -> None:
    ctx = REQUEST.get()
    if ctx is not None:
        ctx["user"] = username


def audit(con, username: str | None, ip: str | None, action: str, outcome: str = "ok", **detail) -> None:
    payload = json.dumps(detail, ensure_ascii=False, default=str)[:4000]
    ctx = REQUEST.get() or {}
    row = (time.time(), username, ip, action, outcome, payload, ctx.get("rid"), ctx.get("ua"))
    con.execute("INSERT INTO audit(ts, username, ip, action, outcome, detail, rid, ua) VALUES (?,?,?,?,?,?,?,?)", row)
    if ctx and username and username == ctx.get("user"):
        ctx["audited"] = True
    log.info(json.dumps({"event": {"action": action, "outcome": outcome, "dataset": "scope.audit"},
                         "user": {"name": username}, "source": {"ip": ip}, "scope": {"detail": detail, "rid": ctx.get("rid")},
                         **({"user_agent": {"original": ctx["ua"]}} if ctx.get("ua") else {})},
                        ensure_ascii=False, default=str))
