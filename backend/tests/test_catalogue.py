"""Catalogue : offres, versions (brouillon → publiée → retirée), règles de figement, grille, export et import."""
import json

import pytest


@pytest.fixture
def fin(as_role):
    return as_role("finance")


def make_offre(s, kind="service", code="soc", service_id=None, tarif=None, champs=None, publish="2026-01-01", **extra):
    r = s.post("/api/catalogue/offres", json={"kind": kind, "code": code, "libelle": code.upper(), "service_id": service_id})
    assert r.status_code == 200, r.text
    oid = r.json()["offre"]["id"]
    vid = s.get(f"/api/catalogue/offres/{oid}").json()["offre"]["versions"][0]["id"]
    body = {"champs": champs or [], "tarif": tarif or {"mode": "forfait", "periodicite": "mensuel", "prix_cents": 10000}, **extra}
    r = s.put(f"/api/catalogue/versions/{vid}", json=body)
    assert r.status_code == 200, r.text
    if publish:
        r = s.post(f"/api/catalogue/versions/{vid}/publier", json={"date_effet": publish})
        assert r.status_code == 200, r.text
    return oid, vid


def test_cycle_de_vie_d_une_version(fin):
    oid, vid = make_offre(fin)
    # publiée : figée
    r = fin.put(f"/api/catalogue/versions/{vid}", json={"tarif": {"mode": "forfait", "periodicite": "mensuel", "prix_cents": 1}})
    assert r.status_code == 409
    # nouvelle version : copie de la précédente, en brouillon
    r = fin.post(f"/api/catalogue/offres/{oid}/versions")
    assert r.status_code == 200
    v2 = r.json()["version"]
    assert v2["numero"] == 2 and v2["etat"] == "brouillon" and v2["tarif"]["prix_cents"] == 10000
    assert fin.post(f"/api/catalogue/offres/{oid}/versions").status_code == 409     # un seul brouillon
    # date d'effet antérieure à la version précédente : refusée
    assert fin.post(f"/api/catalogue/versions/{v2['id']}/publier", json={"date_effet": "2025-12-31"}).status_code == 400
    assert fin.post(f"/api/catalogue/versions/{v2['id']}/publier", json={"date_effet": "2026-07-01"}).status_code == 200
    assert fin.post(f"/api/catalogue/versions/{vid}/retirer").status_code == 200
    assert fin.post(f"/api/catalogue/versions/{vid}/retirer").status_code == 409
    vente = fin.get("/api/catalogue/vente").json()["versions"]
    assert [v["numero"] for v in vente] == [2]


def test_publication_exige_un_tarif(fin):
    r = fin.post("/api/catalogue/offres", json={"kind": "service", "code": "vide", "libelle": "Vide"})
    oid = r.json()["offre"]["id"]
    vid = fin.get(f"/api/catalogue/offres/{oid}").json()["offre"]["versions"][0]["id"]
    r = fin.post(f"/api/catalogue/versions/{vid}/publier", json={"date_effet": "2026-01-01"})
    assert r.status_code == 400 and "Tarif" in r.json()["detail"]


def test_brouillon_refuse_un_schema_invalide_sans_rien_ecrire(fin):
    oid, _ = make_offre(fin, publish=None)
    vid = fin.get(f"/api/catalogue/offres/{oid}").json()["offre"]["versions"][0]["id"]
    r = fin.put(f"/api/catalogue/versions/{vid}", json={"champs": [{"code": "x", "libelle": "X", "type": "entier"}],
                                                       "tarif": {"mode": "unitaire", "periodicite": "mensuel", "prix_cents": 5}})
    assert r.status_code == 400 and "quantité tarifée" in r.json()["detail"]
    v = fin.get(f"/api/catalogue/offres/{oid}").json()["offre"]["versions"][0]
    assert v["champs"] == [] and v["tarif"]["mode"] == "forfait"


def test_option_rattachee_et_dependances(fin):
    soc, _ = make_offre(fin)
    make_offre(fin, "option", "astreinte", service_id=soc)
    r = fin.post("/api/catalogue/offres", json={"kind": "option", "code": "orpheline", "libelle": "X", "service_id": 99999})
    assert r.status_code == 400
    oid = fin.post("/api/catalogue/offres", json={"kind": "option", "code": "retention", "libelle": "R", "service_id": soc}).json()["offre"]["id"]
    vid = fin.get(f"/api/catalogue/offres/{oid}").json()["offre"]["versions"][0]["id"]
    base = {"tarif": {"mode": "forfait", "periodicite": "mensuel", "prix_cents": 1}}
    assert fin.put(f"/api/catalogue/versions/{vid}", json={**base, "dependances": ["astreinte"], "incompatibilites": ["astreinte"]}).status_code == 400
    assert fin.put(f"/api/catalogue/versions/{vid}", json={**base, "dependances": ["inexistante"]}).status_code == 200
    assert fin.post(f"/api/catalogue/versions/{vid}/publier", json={"date_effet": "2026-01-01"}).status_code == 400
    assert fin.put(f"/api/catalogue/versions/{vid}", json={**base, "dependances": ["astreinte"]}).status_code == 200
    assert fin.post(f"/api/catalogue/versions/{vid}/publier", json={"date_effet": "2026-01-01"}).status_code == 200
    # un service socle n'a ni dépendance ni incompatibilité
    soc_v2 = fin.post(f"/api/catalogue/offres/{soc}/versions").json()["version"]["id"]
    assert fin.put(f"/api/catalogue/versions/{soc_v2}", json={**base, "dependances": ["astreinte"]}).status_code == 400


def test_code_unique_et_suppression_de_brouillon(fin):
    oid, _ = make_offre(fin, code="unique", publish=None)
    assert fin.post("/api/catalogue/offres", json={"kind": "service", "code": "unique", "libelle": "X"}).status_code == 409
    vid = fin.get(f"/api/catalogue/offres/{oid}").json()["offre"]["versions"][0]["id"]
    r = fin.delete(f"/api/catalogue/versions/{vid}")
    assert r.status_code == 200 and r.json()["offre_supprimee"] is True
    assert fin.get(f"/api/catalogue/offres/{oid}").status_code == 404


def test_grille_tarifaire_csv(fin):
    make_offre(fin, code="soc", publish="2026-01-01")
    make_offre(fin, code="futur", publish="2027-01-01")
    oid, _ = make_offre(fin, code="paliers", champs=[{"code": "n", "libelle": "Postes", "type": "entier", "quantite_tarifee": True, "unite": "postes"}],
                        tarif={"mode": "paliers", "periodicite": "mensuel", "paliers": [{"jusqua": "100", "prix_cents": 400}, {"jusqua": None, "prix_cents": 300}]})
    r = fin.get("/api/catalogue/grille.csv?date=2026-06-01")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    text = r.content.decode("utf-8-sig")
    assert "soc;" in text and "futur" not in text and "jusqu’à 100 : 4,00 €" in text and "postes" in text
    assert fin.get("/api/catalogue/grille.csv?date=2026-13-01").status_code == 400


def test_grille_neutralise_les_formules(fin):
    r = fin.post("/api/catalogue/offres", json={"kind": "service", "code": "formule", "libelle": "=HYPERLINK(\"x\")"})
    oid = r.json()["offre"]["id"]
    vid = fin.get(f"/api/catalogue/offres/{oid}").json()["offre"]["versions"][0]["id"]
    fin.put(f"/api/catalogue/versions/{vid}", json={"tarif": {"mode": "forfait", "periodicite": "mensuel", "prix_cents": 1}})
    fin.post(f"/api/catalogue/versions/{vid}/publier", json={"date_effet": "2026-01-01"})
    text = fin.get("/api/catalogue/grille.csv?date=2026-06-01").content.decode("utf-8-sig")
    assert "'=HYPERLINK" in text and ";=HYPERLINK" not in text and ';"=HYPERLINK' not in text


def test_export_import_aller_retour_et_conflit(fin, app):
    soc, _ = make_offre(fin, champs=[{"code": "v", "libelle": "Volume", "type": "decimal", "quantite_tarifee": True, "mesure": "volume_go_jour"}],
                        tarif={"mode": "unitaire", "periodicite": "mensuel", "prix_cents": 250},
                        cout_prevu=[{"poste": "go_ingere", "quantite": "1", "base": "unite"}])
    make_offre(fin, "option", "astreinte", service_id=soc)
    fin.post(f"/api/catalogue/offres/{soc}/versions")              # brouillon v2
    export = json.loads(fin.get("/api/catalogue/export").content)
    assert export["format"] == "scope-catalogue" and len(export["offres"]) == 2
    # réimport sur la même base : tout est identique ou brouillon remplacé, aucun conflit
    plan = fin.post("/api/catalogue/import/apercu", json=export).json()["plan"]
    assert plan["conflits"] == [] and plan["identiques"] == 2 and plan["brouillons_remplaces"] == ["soc v2"]
    # une version publiée modifiée dans le fichier : conflit, import refusé
    bad = json.loads(json.dumps(export))
    bad["offres"][0]["versions"][0]["tarif"]["prix_cents"] = 1
    plan = fin.post("/api/catalogue/import/apercu", json=bad).json()["plan"]
    assert plan["conflits"] and "jamais écrasée" in plan["conflits"][0]
    assert fin.post("/api/catalogue/import/appliquer", json=bad).status_code == 409
    # base vierge : l'import recrée tout
    from tests.conftest import _wipe, login
    _wipe()
    fin2 = login(app, "finance.deux", "finance")
    r = fin2.post("/api/catalogue/import/appliquer", json=export)
    assert r.status_code == 200, r.text
    assert sorted(r.json()["plan"]["offres_nouvelles"]) == ["astreinte", "soc"]
    again = json.loads(fin2.get("/api/catalogue/export").content)
    assert [o["versions"] for o in again["offres"]] == [o["versions"] for o in export["offres"]]


def test_import_refuse_un_fichier_etranger(fin):
    assert fin.post("/api/catalogue/import/apercu", json={"format": "autre"}).status_code == 400
