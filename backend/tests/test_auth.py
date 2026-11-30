"""Authentification locale : mot de passe, MFA obligatoire, anti-rejeu, verrouillage, CSRF, changement imposé."""
import pyotp
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.db import connect
from tests.conftest import PASSWORD, code_for, login, make_user


def _start(app, username):
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200
    return c, r.json()["csrf"]


def test_parcours_complet_et_session(app, admin):
    r = admin.get("/api/auth/me")
    assert r.status_code == 200 and r.json()["mfa_ok"] and r.json()["role"] == "admin"
    assert "users.admin" in r.json()["perms"]


def test_session_avant_mfa_ne_donne_acces_a_rien(app):
    make_user("pre.mfa", "admin")
    c, _csrf = _start(app, "pre.mfa")
    assert c.get("/api/clients").status_code == 401
    assert c.get("/api/auth/me").json()["mfa_ok"] is False


def test_cookie_httponly_samesite(app):
    make_user("cookie.test", "operations")
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": "cookie.test", "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie


def test_mauvais_mot_de_passe_puis_verrouillage(app):
    make_user("lock.test", "commerce")
    c = TestClient(app)
    for _ in range(settings.max_failed):
        assert c.post("/api/auth/login", json={"username": "lock.test", "password": "faux"}).status_code == 401
    # verrouillé : même le bon mot de passe est refusé, avec le même message (pas d'énumération)
    r = c.post("/api/auth/login", json={"username": "lock.test", "password": PASSWORD})
    assert r.status_code == 401 and r.json()["detail"] == "Identifiant ou mot de passe incorrect"
    with connect() as con:
        assert con.execute("SELECT locked_until FROM users WHERE username = 'lock.test'").fetchone()["locked_until"] > 0


def test_compte_inconnu_meme_reponse(app):
    r = TestClient(app).post("/api/auth/login", json={"username": "personne", "password": "x"})
    assert r.status_code == 401 and r.json()["detail"] == "Identifiant ou mot de passe incorrect"


def test_mfa_code_faux_puis_rejeu_refuse(app):
    make_user("totp.test", "commerce")
    c, csrf = _start(app, "totp.test")
    secret = c.get("/api/auth/mfa/enrol").json()["secret"]
    assert c.post("/api/auth/mfa", json={"code": "000000"}, headers={"X-CSRF-Token": csrf}).status_code == 401
    code = code_for(secret, "totp.test")
    r = c.post("/api/auth/mfa", json={"code": code}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200
    # nouvelle connexion avec le même code (même pas de 30 s) : rejeu refusé
    c2, csrf2 = _start(app, "totp.test")
    assert c2.post("/api/auth/mfa", json={"code": code}, headers={"X-CSRF-Token": csrf2}).status_code == 401


def test_graine_totp_chiffree_en_base(app):
    make_user("seed.test", "commerce")
    c, _ = _start(app, "seed.test")
    secret = c.get("/api/auth/mfa/enrol").json()["secret"]
    with connect() as con:
        stored = con.execute("SELECT totp_secret FROM users WHERE username = 'seed.test'").fetchone()["totp_secret"]
    assert stored.startswith("v1:") and secret not in stored
    # graine recopiée sur une autre ligne : indéchiffrable (AAD liée au compte)
    from app.core.crypto import DecryptError, box
    try:
        box().decrypt(stored, "totp:999999")
        raise AssertionError("déchiffrement inattendu")
    except DecryptError:
        pass


def test_csrf_exige_sur_les_ecritures(app, admin):
    r = admin.c.post("/api/clients", json={"namespace": "abc", "raison_sociale": "X"})
    assert r.status_code == 403 and "CSRF" in r.json()["detail"]
    r = admin.c.post("/api/clients", json={"namespace": "abc", "raison_sociale": "X"}, headers={"X-CSRF-Token": "faux"})
    assert r.status_code == 403


def test_mot_de_passe_temporaire_a_changer(app):
    make_user("temp.test", "commerce", must_change=True)
    s = login(app, "temp.test", create=False)
    assert s.get("/api/clients").status_code == 403
    r = s.post("/api/auth/password", json={"current": PASSWORD, "new": "court"})
    assert r.status_code == 422
    r = s.post("/api/auth/password", json={"current": PASSWORD, "new": "Un-nouveau-mot-de-passe-solide-7"})
    assert r.status_code == 200
    assert s.get("/api/clients").status_code == 200


def test_logout_ferme_la_session(app, admin):
    assert admin.post("/api/auth/logout").status_code == 200
    assert admin.get("/api/auth/me").status_code == 401


def test_compte_desactive_coupe_les_sessions(app, admin, as_role):
    op = as_role("operations")
    with connect() as con:
        uid = con.execute("SELECT id FROM users WHERE username = 'operations.test'").fetchone()["id"]
    r = admin.put(f"/api/admin/users/{uid}", json={"role": "operations", "active": False})
    assert r.status_code == 200
    assert op.get("/api/clients").status_code == 401


def test_admin_cree_compte_et_reinitialise(app, admin):
    r = admin.post("/api/admin/users", json={"username": "nouveau.compte", "role": "finance"})
    assert r.status_code == 200
    pw = r.json()["temp_password"]
    assert len(pw) >= 20
    with connect() as con:
        row = con.execute("SELECT pw_hash, must_change_pw FROM users WHERE username = 'nouveau.compte'").fetchone()
    assert row["must_change_pw"] == 1 and pw not in row["pw_hash"]
    assert admin.get("/api/admin/users").status_code == 200
    assert "temp_password" not in str(admin.get("/api/admin/users").json())
    uid = r.json()["user"]["id"]
    assert admin.post(f"/api/admin/users/{uid}/reset").status_code == 200
    # jamais son propre compte
    me = admin.get("/api/admin/users").json()["users"]
    my_id = next(u["id"] for u in me if u["username"] == "admin.test")
    assert admin.put(f"/api/admin/users/{my_id}", json={"role": "operations", "active": True}).status_code == 409


def test_pyotp_present():
    assert len(pyotp.random_base32()) >= 16
