"""En-têtes de sécurité, limites de requête, identifiants canoniques, garde d'audit, page d'accueil."""
from fastapi.testclient import TestClient

from app.core.db import connect


def test_en_tetes_de_securite(app):
    c = TestClient(app)
    for path in ("/", "/healthz", "/api/auth/me", "/static/js/app.js"):
        r = c.get(path)
        csp = r.headers["content-security-policy"]
        assert "default-src 'none'" in csp and "trusted-types 'none'" in csp and "unsafe-inline" not in csp
        assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-request-id"]
    assert TestClient(app).get("/api/auth/me").headers["cache-control"] == "no-store"
    assert TestClient(app).get("/static/js/app.js").headers["cache-control"] == "no-cache"


def test_pas_de_documentation_openapi_publique(app):
    c = TestClient(app)
    assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404


def test_corps_trop_volumineux(app, admin):
    r = admin.post("/api/catalogue/import/apercu", content=b"{" + b" " * 2_100_000 + b"}", headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_proprietes_inconnues_refusees(app, admin):
    r = admin.post("/api/clients", json={"namespace": "abc", "raison_sociale": "X", "role": "admin"})
    assert r.status_code == 422


def test_identifiant_non_canonique(app, admin):
    assert admin.get("/api/clients/+1").status_code in (404, 422)
    assert admin.get("/api/clients/01").status_code == 404


def test_garde_d_audit_et_actions_tracees(app, admin):
    assert admin.post("/api/clients", json={"namespace": "audit_ns", "raison_sociale": "Client fictif"}).status_code == 200
    with connect() as con:
        actions = [r["action"] for r in con.execute("SELECT action FROM audit ORDER BY id")]
    assert "clients.create" in actions and "auth.login" in actions
    r = admin.get("/api/audit?q=clients")
    assert r.status_code == 200 and r.json()["items"][0]["action"] == "clients.create"
