"""Assistant d'intégration : aperçu sans écriture, création en une opération, rien d'écrit en cas d'erreur, droits."""
from app.core.db import connect
from tests.test_contrats import setup  # noqa: F401  (fixture)


def corps(setup, **x):  # noqa: F811
    return {"namespace": "nouveau_fictif", "raison_sociale": "Nouveau fictif", "reference": "CT-2026-001", "date_debut": "2026-06-01",
            "date_fin": "2029-05-31", "lignes": [{"offre_version_id": setup["soc_v"], "params": {"volume": "12"}, "remise_pct": "10"},
                                                  {"offre_version_id": setup["ast_v"]}], **x}


def _compte(table):
    with connect() as con:
        return con.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]


def test_apercu_par_etape_sans_ecriture(setup):  # noqa: F811
    com = setup["com"]
    assert com.get("/api/onboarding/reference").json()["reference"].startswith("CT-")
    r = com.post("/api/onboarding/apercu?jusqua=client", json={"namespace": "Pas-Valide", "raison_sociale": "x", "reference": "CT-1"})
    assert r.status_code == 400 and "namespace" in r.json()["detail"]
    r = com.post("/api/onboarding/apercu?jusqua=client", json={"namespace": "client_fictif", "raison_sociale": "x", "reference": "CT-1"})
    assert r.status_code == 409                                                     # identifiant déjà pris
    r = com.post("/api/onboarding/apercu?jusqua=services", json=corps(setup, lignes=[]))
    assert r.status_code == 400 and "au moins un service" in r.json()["detail"]
    r = com.post("/api/onboarding/apercu?jusqua=services", json=corps(setup))
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["client"]["nouveau"] and a["totaux"]["mensuel_cents"] > 0 and a["problemes"] == [] and "conditions" not in a
    assert com.post("/api/onboarding/apercu", json=corps(setup, date_debut=None)).status_code == 400
    assert com.post("/api/onboarding/apercu", json=corps(setup, date_fin="2026-01-01")).status_code == 400
    assert _compte("clients") == 1 and _compte("contrats") == 0


def test_creation_en_preparation_puis_en_vigueur(setup):  # noqa: F811
    com = setup["com"]
    r = com.post("/api/onboarding", json=corps(setup))
    assert r.status_code == 200, r.text
    out = r.json()
    c = out["contrat"]
    assert out["client_cree"] and c["statut"] == "brouillon" and c["namespace"] == "nouveau_fictif"
    assert c["brouillon"]["date_fin"] == "2029-05-31" and len(c["brouillon"]["lignes"]) == 2
    # client existant, mise en vigueur directe
    r = com.post("/api/onboarding?vigueur=true", json=corps(setup, client_id=out["client_id"], namespace=None, raison_sociale=None, reference="CT-2026-002"))
    assert r.status_code == 200, r.text
    assert r.json()["contrat"]["statut"] == "en_vigueur" and not r.json()["client_cree"]
    assert _compte("clients") == 2 and _compte("contrats") == 2
    with connect() as con:
        assert con.execute("SELECT COUNT(*) AS n FROM audit WHERE action = 'onboarding'").fetchone()["n"] == 2


def test_erreur_n_ecrit_rien(setup):  # noqa: F811
    com = setup["com"]
    # option sans son service : mise en vigueur refusée, ni client ni contrat créés
    r = com.post("/api/onboarding?vigueur=true", json=corps(setup, lignes=[{"offre_version_id": setup["ast_v"]}]))
    assert r.status_code == 400 and "Mise en vigueur impossible" in r.json()["detail"]
    r = com.post("/api/onboarding", json=corps(setup, lignes=[{"offre_version_id": setup["soc_v"], "params": {}}]))
    assert r.status_code == 400                                                     # quantité tarifée manquante
    assert com.post("/api/onboarding", json=corps(setup, inconnu=1)).status_code == 422
    assert _compte("clients") == 1 and _compte("contrats") == 0


def test_droits(setup, as_role):  # noqa: F811
    assert as_role("operations").post("/api/onboarding", json=corps(setup)).status_code == 403
    assert as_role("direction").post("/api/onboarding/apercu", json=corps(setup)).status_code == 403
    assert _compte("contrats") == 0


def test_reference_suggeree():
    import datetime as dt

    from app.services import onboarding
    with connect() as con:
        for ref in ("CT-2031-007", "CT-2031-012", "AUTRE-2031-099"):
            cid = con.execute("INSERT INTO clients(namespace, raison_sociale, cree_par, cree_le) VALUES (?,?,?,0)", (ref.lower().replace("-", "_"), "x", "t")).lastrowid
            con.execute("INSERT INTO contrats(client_id, reference, cree_par, cree_le) VALUES (?,?,?,0)", (cid, ref, "t"))
        assert onboarding.reference_suggeree(con, dt.date(2031, 5, 1)) == "CT-2031-013"
        assert onboarding.reference_suggeree(con, dt.date(2032, 1, 1)) == "CT-2032-001"
