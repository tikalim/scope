"""Primitives de sécurité : mots de passe, sessions, CSRF, TOTP, limitation de débit, contrôle d'accès.

Reprend les choix de Bleuet : Argon2id, cookie de session HttpOnly + SameSite=Strict (préfixe __Host-), jeton CSRF en
en-tête sur toute requête modifiante, TOTP anti-rejeu, sessions bornées (inactivité et durée maximale).
"""
from __future__ import annotations

import contextlib
import hashlib
import re
import secrets
import threading
import time
from collections import defaultdict, deque

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response

from app.core import rbac
from app.core.audit import bind_user
from app.core.config import settings
from app.core.db import connect

ph = PasswordHasher()  # argon2id, paramètres par défaut (OWASP)
_DUMMY_HASH = ph.hash("valeur-factice-pour-temps-constant")
USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,64}$")
PRE_MFA_TTL = 300


def cookie_name() -> str:
    return "__Host-scope_session" if settings.cookie_secure else "scope_session"


# ---------- Mots de passe ----------
# Argon2id réserve 64 Mo par calcul : deux calculs à la fois au plus, les autres attendent (refus au-delà de 30 s).
_hash_slots = threading.BoundedSemaphore(2)


@contextlib.contextmanager
def _hash_slot():
    if not _hash_slots.acquire(timeout=30):
        raise HTTPException(503, "Trop de connexions simultanées : réessayez dans quelques secondes")
    try:
        yield
    finally:
        _hash_slots.release()


def hash_password(pw: str) -> str:
    with _hash_slot():
        return ph.hash(pw)


def verify_password(pw_hash: str | None, pw: str) -> bool:
    with _hash_slot():
        try:
            return ph.verify(pw_hash or _DUMMY_HASH, pw) and pw_hash is not None
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False


def password_problems(pw: str, username: str) -> list[str]:
    problems = []
    if len(pw) < 14:
        problems.append("14 caractères minimum")
    if len(pw) > 256:
        problems.append("256 caractères maximum")
    classes = sum([any(c.islower() for c in pw), any(c.isupper() for c in pw),
                   any(c.isdigit() for c in pw), any(not c.isalnum() for c in pw)])
    if classes < 3:
        problems.append("au moins 3 types parmi minuscules, majuscules, chiffres, symboles")
    if username and username.lower() in pw.lower():
        problems.append("ne doit pas contenir l'identifiant")
    return problems


def temp_password() -> str:
    """Mot de passe temporaire (20 caractères aléatoires) ; le changement est imposé à la première connexion."""
    while True:
        pw = secrets.token_urlsafe(15) + "!7a"
        if not password_problems(pw, ""):
            return pw


# ---------- Sessions ----------
def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def new_session(con, user_id: int, mfa_ok: bool, request: Request) -> tuple[str, str]:
    token, csrf, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), time.time()
    con.execute("INSERT INTO sessions(token_hash, user_id, created, last_seen, csrf, mfa_ok, ip, ua) VALUES (?,?,?,?,?,?,?,?)",
                (_hash_token(token), user_id, now, now, csrf, int(mfa_ok), client_ip(request),
                 request.headers.get("user-agent", "")[:200]))
    return token, csrf


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(cookie_name(), token, httponly=True, secure=settings.cookie_secure, samesite="strict", path="/")


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(cookie_name(), path="/", secure=settings.cookie_secure, httponly=True, samesite="strict")


def session_token(request: Request) -> str | None:
    token = request.cookies.get(cookie_name())
    return token if token and len(token) <= 100 else None


def load_session(request: Request, con) -> dict | None:
    token = session_token(request)
    if not token:
        return None
    row = con.execute("SELECT s.*, u.username, u.role, u.active, u.must_change_pw, u.mfa_enabled "
                      "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?", (_hash_token(token),)).fetchone()
    if not row:
        return None
    now = time.time()
    idle = settings.session_idle if row["mfa_ok"] else PRE_MFA_TTL
    if now - row["last_seen"] > idle or now - row["created"] > settings.session_abs or not row["active"]:
        con.execute("DELETE FROM sessions WHERE token_hash = ?", (row["token_hash"],))
        return None
    if now - row["last_seen"] > 5:
        con.execute("UPDATE sessions SET last_seen = ? WHERE token_hash = ?", (now, row["token_hash"]))
    s = dict(row)
    s["perms"] = sorted(rbac.perms_of(s["role"]))
    bind_user(s["username"])
    return s


CANON_ID = re.compile(r"0|[1-9][0-9]{0,17}")


def canonical_ids(request: Request) -> None:
    """Identifiants entiers du chemin écrits en chiffres seulement (« 5 », jamais « +5 », « 05 » ni « 1_0 »)."""
    dep = getattr(request.scope.get("route"), "dependant", None)
    for p in getattr(dep, "path_params", ()) or ():
        if p.field_info.annotation is int and not CANON_ID.fullmatch(str(request.path_params.get(p.name, ""))):
            raise HTTPException(404, "Ressource introuvable")


def require(request: Request, con, perm: str | None, *, mfa: bool = True, allow_pw_change: bool = False) -> dict:
    """Contrôle d'accès centralisé : session valide, MFA validée, mot de passe à jour, droit, jeton CSRF."""
    s = load_session(request, con)
    if not s:
        raise HTTPException(401, "Session absente ou expirée")
    canonical_ids(request)
    if mfa and not s["mfa_ok"]:
        raise HTTPException(401, "Vérification MFA requise")
    if mfa and s["must_change_pw"] and not allow_pw_change:
        raise HTTPException(403, "Changement de mot de passe requis")
    if perm and not rbac.allowed(s["role"], perm):
        raise HTTPException(403, "Droit insuffisant")
    if request.method not in ("GET", "HEAD"):
        sent = request.headers.get("x-csrf-token", "")
        if not secrets.compare_digest(sent.encode(), s["csrf"].encode()):
            raise HTTPException(403, "Jeton CSRF invalide")
    return s


def need(perm: str | None, *, mfa: bool = True, allow_pw_change: bool = False):
    """Dépendance FastAPI d'une route protégée : renvoie la session. ``perm=None`` : compte authentifié seulement
    (routes du compte lui-même). Le droit est porté par la fonction (``scope_perm``) pour le test de couverture RBAC."""
    if perm is not None and perm not in rbac.PERMS:
        raise ValueError(f"Droit inconnu : {perm}")

    def dep(request: Request) -> dict:
        with connect() as con:
            return require(request, con, perm, mfa=mfa, allow_pw_change=allow_pw_change)
    dep.scope_perm = perm  # type: ignore[attr-defined]
    dep.scope_protected = True  # type: ignore[attr-defined]
    return Depends(dep)


# ---------- TOTP (RFC 6238) avec protection anti-rejeu ----------
def totp_check(secret: str, code: str, last_step: int) -> int | None:
    if not re.fullmatch(r"\d{6}", code or ""):
        return None
    totp, now_step = pyotp.TOTP(secret), int(time.time()) // 30
    for step in (now_step - 1, now_step, now_step + 1):
        if step > last_step and secrets.compare_digest(totp.at(step * 30), code):
            return step
    return None


def claim_totp_step(con, user_id: int, step: int) -> bool:
    """Consomme un pas TOTP de façon atomique : faux si un autre appel a déjà utilisé ce pas ou un pas plus récent."""
    return con.execute("UPDATE users SET last_totp_step = ? WHERE id = ? AND last_totp_step < ?", (step, user_id, step)).rowcount == 1


# ---------- Limitation de débit (mémoire, par clé) ----------
class RateLimiter:
    def __init__(self, limit: int, window_s: int):
        self.limit, self.window = limit, window_s
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 5000:
                for k in [k for k, q in self._hits.items() if not q or now - q[-1] > self.window]:
                    del self._hits[k]
            q = self._hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


login_limiter = RateLimiter(20, 300)
mfa_limiter = RateLimiter(30, 300)
password_limiter = RateLimiter(10, 900)
LIMITERS = (login_limiter, mfa_limiter, password_limiter)
