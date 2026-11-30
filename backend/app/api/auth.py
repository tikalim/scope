"""Authentification locale : identifiant et mot de passe (Argon2id), puis code TOTP obligatoire.

Parcours : POST /login → session « avant MFA » (5 minutes) → enrôlement TOTP la première fois → POST /mfa → nouvelle
session complète (jeton renouvelé : pas de fixation de session) → changement du mot de passe temporaire si exigé.
"""
from __future__ import annotations

import base64
import time

import pyotp
import segno
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core import rbac
from app.core.audit import audit
from app.core.config import settings
from app.core.crypto import box
from app.core.db import connect
from app.core.security import (
    _hash_token,
    claim_totp_step,
    clear_session_cookie,
    client_ip,
    hash_password,
    load_session,
    login_limiter,
    mfa_limiter,
    need,
    new_session,
    password_limiter,
    password_problems,
    require,
    session_token,
    set_session_cookie,
    totp_check,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["authentification"])


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class Code(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(pattern=r"^\d{6}$")


class Password(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current: str = Field(min_length=1, max_length=256)
    new: str = Field(min_length=1, max_length=256)


@router.post("/login", openapi_extra={"x-scope-public": True})
def login(body: Login, request: Request, response: Response):
    """Première étape : identifiant et mot de passe. Ouvre une session limitée à la vérification MFA."""
    ip = client_ip(request)
    if not login_limiter.allow(ip):
        raise HTTPException(429, "Trop de tentatives : réessayez dans quelques minutes")
    username = body.username.strip().lower()
    with connect() as con:
        u = con.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        now = time.time()
        ok = verify_password(u["pw_hash"] if u else None, body.password)
        if not u or not u["active"] or u["locked_until"] > now or not ok:
            if u and ok is False and u["active"] and u["locked_until"] <= now:
                failed = u["failed"] + 1
                locked = now + settings.lockout_s if failed >= settings.max_failed else 0
                con.execute("UPDATE users SET failed = ?, locked_until = ? WHERE id = ?", (0 if locked else failed, locked, u["id"]))
                if locked:
                    audit(con, username, ip, "auth.verrouillage", "failure")
            audit(con, username, ip, "auth.login", "failure")
            raise HTTPException(401, "Identifiant ou mot de passe incorrect")
        con.execute("UPDATE users SET failed = 0 WHERE id = ?", (u["id"],))
        token, csrf = new_session(con, u["id"], False, request)
        audit(con, username, ip, "auth.password_ok")
    set_session_cookie(response, token)
    return {"mfa_required": True, "enrol": not u["mfa_enabled"], "csrf": csrf}


@router.get("/mfa/enrol")
def mfa_enrol(request: Request, s: dict = need(None, mfa=False, allow_pw_change=True)):
    """Enrôlement TOTP (première connexion) : graine chiffrée en base, QR code en image SVG."""
    if s["mfa_enabled"]:
        raise HTTPException(409, "MFA déjà enrôlée")
    secret = pyotp.random_base32()
    with connect() as con:
        con.execute("UPDATE users SET totp_secret = ? WHERE id = ? AND mfa_enabled = 0",
                    (box().encrypt(secret, f"totp:{s['user_id']}"), s["user_id"]))
    uri = pyotp.TOTP(secret).provisioning_uri(name=s["username"], issuer_name=settings.issuer)
    svg = segno.make(uri, error="m").svg_inline(scale=4)
    return {"secret": secret, "qr": "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()}


@router.post("/mfa")
def mfa_verify(body: Code, request: Request, response: Response, s: dict = need(None, mfa=False, allow_pw_change=True)):
    """Deuxième étape : code TOTP. Remplace la session par une session complète (nouveau jeton)."""
    ip = client_ip(request)
    if not mfa_limiter.allow(ip) or not mfa_limiter.allow(f"u:{s['user_id']}"):
        raise HTTPException(429, "Trop de tentatives : réessayez dans quelques minutes")
    with connect() as con:
        u = con.execute("SELECT * FROM users WHERE id = ?", (s["user_id"],)).fetchone()
        if not u["totp_secret"]:
            raise HTTPException(409, "Enrôlement MFA à faire d'abord")
        secret = box().decrypt(u["totp_secret"], f"totp:{u['id']}")
        step = totp_check(secret, body.code, u["last_totp_step"])
        if step is None or not claim_totp_step(con, u["id"], step):
            failed = u["failed"] + 1
            locked = time.time() + settings.lockout_s if failed >= settings.max_failed else 0
            con.execute("UPDATE users SET failed = ?, locked_until = ? WHERE id = ?", (0 if locked else failed, locked, u["id"]))
            if locked:
                con.execute("DELETE FROM sessions WHERE user_id = ?", (u["id"],))
            audit(con, u["username"], ip, "auth.mfa", "failure")
            raise HTTPException(401, "Code incorrect")
        con.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(session_token(request) or ""),))
        con.execute("UPDATE users SET mfa_enabled = 1, failed = 0, last_login = ? WHERE id = ?", (time.time(), u["id"]))
        token, csrf = new_session(con, u["id"], True, request)
        audit(con, u["username"], ip, "auth.login", enrolement=not u["mfa_enabled"])
    set_session_cookie(response, token)
    return {"ok": True, "csrf": csrf, "must_change_pw": bool(u["must_change_pw"])}


@router.get("/me")
def me(request: Request, s: dict = need(None, mfa=False, allow_pw_change=True)):
    """Compte connecté : rôle, droits, état de la session (MFA, mot de passe à changer) et jeton CSRF de la page."""
    return {"username": s["username"], "role": s["role"], "role_libelle": rbac.ROLES[s["role"]]["libelle"] if s["role"] in rbac.ROLES else s["role"],
            "perms": s["perms"], "mfa_ok": bool(s["mfa_ok"]), "mfa_enabled": bool(s["mfa_enabled"]),
            "must_change_pw": bool(s["must_change_pw"]), "csrf": s["csrf"]}


@router.post("/password")
def change_password(body: Password, request: Request, s: dict = need(None, allow_pw_change=True)):
    """Changement du mot de passe (imposé après un mot de passe temporaire). Ferme les autres sessions du compte."""
    ip = client_ip(request)
    if not password_limiter.allow(f"u:{s['user_id']}"):
        raise HTTPException(429, "Trop de tentatives : réessayez plus tard")
    pb = password_problems(body.new, s["username"])
    if pb:
        raise HTTPException(422, "Mot de passe refusé : " + ", ".join(pb))
    if body.new == body.current:
        raise HTTPException(422, "Le nouveau mot de passe doit être différent")
    with connect() as con:
        u = con.execute("SELECT pw_hash FROM users WHERE id = ?", (s["user_id"],)).fetchone()
        if not verify_password(u["pw_hash"], body.current):
            audit(con, s["username"], ip, "auth.password_change", "failure")
            raise HTTPException(403, "Mot de passe actuel incorrect")
        con.execute("UPDATE users SET pw_hash = ?, must_change_pw = 0 WHERE id = ?", (hash_password(body.new), s["user_id"]))
        con.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash <> ?", (s["user_id"], s["token_hash"]))
        audit(con, s["username"], ip, "auth.password_change")
    return {"ok": True}


@router.post("/logout", openapi_extra={"x-scope-public": True})
def logout(request: Request, response: Response):
    """Fermeture de la session (jeton CSRF exigé si la session existe encore)."""
    with connect() as con:
        s = load_session(request, con)
        if s:
            require(request, con, None, mfa=False, allow_pw_change=True)
            con.execute("DELETE FROM sessions WHERE token_hash = ?", (s["token_hash"],))
            audit(con, s["username"], client_ip(request), "auth.logout")
    clear_session_cookie(response)
    return {"ok": True}
