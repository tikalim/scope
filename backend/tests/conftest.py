"""Banc de test : base jetable (SQLite, ou PostgreSQL si SCOPE_TEST_DATABASE_URL est fourni), clé maître de test,
comptes de chaque rôle connectés par le vrai parcours (mot de passe, enrôlement TOTP, code, changement du mot de passe).

Données fictives seulement.
"""
from __future__ import annotations

import base64
import os
import tempfile

import pyotp
import pytest

_TMP = tempfile.mkdtemp(prefix="scope-tests-")
os.environ["SCOPE_DATA_DIR"] = _TMP
os.environ["SCOPE_MASTER_KEY"] = base64.b64encode(b"k" * 32).decode()
os.environ["SCOPE_COOKIE_SECURE"] = "false"
if os.environ.get("SCOPE_TEST_DATABASE_URL"):
    os.environ["SCOPE_DATABASE_URL"] = os.environ["SCOPE_TEST_DATABASE_URL"]

from fastapi.testclient import TestClient  # noqa: E402

from app.core import config, crypto  # noqa: E402
from app.core.db import connect, init_db, is_pg  # noqa: E402
from app.core.security import LIMITERS, hash_password  # noqa: E402

config.reload()
crypto.reset()

PASSWORD = "Mot-de-passe-de-test-42!"
TABLES = ["mesures", "mesures_instant", "contrat_documents", "contrat_lignes", "contrat_versions", "contrats", "offre_versions", "offres", "clients", "sessions", "audit", "users", "settings"]


def _wipe() -> None:
    with connect() as con:
        if is_pg():
            con.execute(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
        else:
            for t in TABLES:
                con.execute(f"DELETE FROM {t}")  # noms de tables fixes


@pytest.fixture(scope="session", autouse=True)
def _db():
    if is_pg():
        from app.core import pg
        with connect() as con:
            for t in TABLES:
                con.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
        pg.forget_catalog()
    init_db()
    yield


@pytest.fixture(autouse=True)
def _clean():
    _wipe()
    docs = config.settings.data_dir / "documents"
    if docs.exists():
        for f in docs.iterdir():
            f.unlink()
    for lim in LIMITERS:
        lim.reset()
    yield
    for lim in LIMITERS:
        lim.reset()


@pytest.fixture
def app():
    from app.main import app as fastapi_app
    return fastapi_app


def make_user(username: str, role: str, *, password: str = PASSWORD, must_change: bool = False) -> int:
    with connect() as con:
        return con.execute("INSERT INTO users(username, pw_hash, role, must_change_pw, created_at, created_by) VALUES (?,?,?,?,?, 'test')",
                           (username, hash_password(password), role, int(must_change), 1.0)).lastrowid


def code_for(secret: str, last_step_reset: str | None = None) -> str:
    if last_step_reset:
        with connect() as con:
            con.execute("UPDATE users SET last_totp_step = 0 WHERE username = ?", (last_step_reset,))
    return pyotp.TOTP(secret).now()


class Session:
    """Client connecté : ajoute le jeton CSRF aux requêtes modifiantes."""

    def __init__(self, client: TestClient, csrf: str, username: str):
        self.c, self.csrf, self.username = client, csrf, username

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def _w(self, method, url, **kw):
        headers = {"X-CSRF-Token": self.csrf, **kw.pop("headers", {})}
        return self.c.request(method, url, headers=headers, **kw)

    def post(self, url, **kw):
        return self._w("POST", url, **kw)

    def put(self, url, **kw):
        return self._w("PUT", url, **kw)

    def delete(self, url, **kw):
        return self._w("DELETE", url, **kw)


def login(app, username: str, role: str = "admin", *, create: bool = True) -> Session:
    if create:
        make_user(username, role)
    client = TestClient(app)
    r = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    csrf = r.json()["csrf"]
    r = client.get("/api/auth/mfa/enrol")
    assert r.status_code == 200, r.text
    secret = r.json()["secret"]
    r = client.post("/api/auth/mfa", json={"code": code_for(secret, username)}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200, r.text
    return Session(client, r.json()["csrf"], username)


@pytest.fixture
def admin(app):
    with TestClient(app):     # démarrage (lifespan) : clé maître et schéma
        pass
    return login(app, "admin.test", "admin")


@pytest.fixture
def as_role(app):
    def _f(role: str) -> Session:
        return login(app, f"{role}.test", role)
    return _f
