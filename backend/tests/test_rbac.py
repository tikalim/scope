"""Contrôle d'accès : chaque route de l'API déclare son droit ; matrice des rôles ; coûts masqués sans couts.read."""
from fastapi.routing import APIRoute

from app.core import rbac

PUBLIC = {("POST", "/api/auth/login"), ("POST", "/api/auth/logout")}


def _protected(route: APIRoute) -> list:
    return [d.call for d in route.dependant.dependencies if getattr(d.call, "scope_protected", False)]


def test_chaque_route_api_declare_son_droit(app):
    missing = []
    for r in app.routes:
        if isinstance(r, APIRoute) and r.path.startswith("/api/"):
            for m in r.methods:
                if (m, r.path) in PUBLIC:
                    continue
                if not _protected(r):
                    missing.append(f"{m} {r.path}")
    assert not missing, missing


def test_routes_d_ecriture_metier_exigent_un_droit_d_ecriture(app):
    for r in app.routes:
        if isinstance(r, APIRoute) and r.path.startswith(("/api/clients", "/api/catalogue", "/api/contrats")) and r.methods & {"POST", "PUT", "DELETE"}:
            perm = _protected(r)[0].scope_perm
            assert perm and perm.endswith((".write", ".vigueur")), (r.path, perm)


def test_matrice_des_roles():
    assert rbac.allowed("operations", "contrats.read") and not rbac.allowed("operations", "contrats.write")
    assert not rbac.allowed("commerce", "catalogue.write") and rbac.allowed("commerce", "contrats.vigueur")
    assert rbac.allowed("finance", "catalogue.write") and rbac.allowed("finance", "couts.read")
    assert not rbac.allowed("direction", "contrats.write") and rbac.allowed("direction", "audit.read")
    assert not rbac.allowed("inconnu", "clients.read")


def test_refus_par_role(app, as_role):
    op = as_role("operations")
    assert op.get("/api/clients").status_code == 200
    assert op.post("/api/clients", json={"namespace": "x1", "raison_sociale": "X"}).status_code == 403
    assert op.get("/api/admin/users").status_code == 403
    assert op.get("/api/audit").status_code == 403
    com = as_role("commerce")
    assert com.post("/api/catalogue/offres", json={"kind": "service", "code": "s1", "libelle": "S"}).status_code == 403
    assert com.get("/api/catalogue/export").status_code == 403


def test_couts_previsionnels_masques_sans_droit(app, as_role):
    fin = as_role("finance")
    r = fin.post("/api/catalogue/offres", json={"kind": "service", "code": "svc", "libelle": "Service"})
    oid = r.json()["offre"]["id"]
    vid = fin.get(f"/api/catalogue/offres/{oid}").json()["offre"]["versions"][0]["id"]
    r = fin.put(f"/api/catalogue/versions/{vid}", json={"tarif": {"mode": "forfait", "periodicite": "mensuel", "prix_cents": 100},
                                                       "cout_prevu": [{"poste": "heure_analyste_n2", "quantite": "4", "base": "mois"}]})
    assert r.status_code == 200, r.text
    assert fin.post(f"/api/catalogue/versions/{vid}/publier", json={"date_effet": "2026-01-01"}).status_code == 200
    assert fin.get(f"/api/catalogue/offres/{oid}").json()["offre"]["versions"][0]["cout_prevu"][0]["quantite"] == "4"
    com = as_role("commerce")
    assert com.get(f"/api/catalogue/offres/{oid}").json()["offre"]["versions"][0]["cout_prevu"] is None
    assert all(v["cout_prevu"] is None for v in com.get("/api/catalogue/vente").json()["versions"])
