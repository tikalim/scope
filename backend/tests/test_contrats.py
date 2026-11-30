"""Contrats : création, lignes chiffrées, incohérences, mise en vigueur, avenant, version retirée conservée, résiliation."""
import pytest

from app.core.db import connect
from tests.test_catalogue import make_offre


@pytest.fixture
def setup(as_role):
    fin = as_role("finance")
    soc, soc_v = make_offre(fin, code="soc", champs=[
        {"code": "volume", "libelle": "Volume", "type": "decimal", "quantite_tarifee": True, "min": "1"},
        {"code": "revue", "libelle": "Revue", "type": "liste", "choix": ["trimestrielle", "mensuelle"], "defaut": "trimestrielle"}],
        tarif={"mode": "tranches", "periodicite": "mensuel", "paliers": [{"jusqua": "10", "prix_cents": 30000}, {"jusqua": None, "prix_cents": 20000}]})
    _, ast_v = make_offre(fin, "option", "astreinte", service_id=soc, tarif={"mode": "forfait", "periodicite": "annuel", "prix_cents": 1200000})
    _, mes_v = make_offre(fin, "option", "mes", service_id=soc, tarif={"mode": "ponctuel", "prix_cents": 450000}, dependances=["astreinte"])
    com = as_role("commerce")
    cid = com.post("/api/clients", json={"namespace": "client_fictif", "raison_sociale": "Client fictif"}).json()["client"]["id"]
    return {"fin": fin, "com": com, "client": cid, "soc": soc, "soc_v": soc_v, "ast_v": ast_v, "mes_v": mes_v}


def new_contract(s, client, ref="CT-001"):
    r = s.post("/api/contrats", json={"client_id": client, "reference": ref})
    assert r.status_code == 200, r.text
    c = r.json()["contrat"]
    return c["id"], c["brouillon"]["id"]


def test_contrat_initial_chiffre_et_mis_en_vigueur(setup):
    com = setup["com"]
    cid, vid = new_contract(com, setup["client"])
    r = com.put(f"/api/contrats/versions/{vid}", json={"date_debut": "2026-02-01", "lignes": [
        {"offre_version_id": setup["soc_v"], "params": {"volume": "35"}, "remise_pct": "10"},
        {"offre_version_id": setup["ast_v"]}, {"offre_version_id": setup["mes_v"]}]})
    assert r.status_code == 200, r.text
    v = r.json()["version"]
    assert v["problemes"] == []
    soc = v["lignes"][0]
    assert soc["params"] == {"volume": "35", "revue": "trimestrielle"}                  # défaut appliqué
    assert soc["prix"]["brut_cents"] == 800000 and soc["prix"]["net_cents"] == 720000   # 10 × 300 + 25 × 200, −10 %
    assert v["lignes"][1]["prix"]["mensuel_cents"] == 100000                              # 12 000 € par an
    assert v["totaux"] == {"mensuel_cents": 820000, "annuel_cents": 9840000, "ponctuel_cents": 450000}
    r = com.post(f"/api/contrats/versions/{vid}/vigueur")
    assert r.status_code == 200, r.text
    c = r.json()["contrat"]
    assert c["statut"] == "en_vigueur" and c["en_vigueur"]["differences"] == ["Contrat initial"]
    # en vigueur : figée
    assert com.put(f"/api/contrats/versions/{vid}", json={"lignes": []}).status_code == 409
    assert com.delete(f"/api/contrats/versions/{vid}").status_code == 409


def test_incoherences_bloquent_la_mise_en_vigueur(setup):
    com = setup["com"]
    _, vid = new_contract(com, setup["client"])
    r = com.put(f"/api/contrats/versions/{vid}", json={"date_debut": "2026-02-01", "lignes": [{"offre_version_id": setup["mes_v"]}]})
    pb = r.json()["version"]["problemes"]
    assert any("service socle" in p for p in pb) and any("exige « astreinte »" in p for p in pb) and any("sans son service" in p for p in pb)
    r = com.post(f"/api/contrats/versions/{vid}/vigueur")
    assert r.status_code == 400 and "Mise en vigueur impossible" in r.json()["detail"]


def test_date_d_effet_obligatoire_et_parametres_valides(setup):
    com = setup["com"]
    _, vid = new_contract(com, setup["client"])
    r = com.put(f"/api/contrats/versions/{vid}", json={"lignes": [{"offre_version_id": setup["soc_v"], "params": {"volume": "0"}}]})
    assert r.status_code == 400 and "minimum" in r.json()["detail"]
    r = com.put(f"/api/contrats/versions/{vid}", json={"lignes": [{"offre_version_id": setup["soc_v"], "params": {"volume": "5"}, "remise_pct": "101"}]})
    assert r.status_code == 400
    com.put(f"/api/contrats/versions/{vid}", json={"lignes": [{"offre_version_id": setup["soc_v"], "params": {"volume": "5"}}]})
    assert com.post(f"/api/contrats/versions/{vid}/vigueur").status_code == 400


def test_version_brouillon_d_offre_non_souscriptible(setup):
    fin, com = setup["fin"], setup["com"]
    draft = fin.post(f"/api/catalogue/offres/{setup['soc']}/versions").json()["version"]["id"]
    _, vid = new_contract(com, setup["client"])
    r = com.put(f"/api/contrats/versions/{vid}", json={"lignes": [{"offre_version_id": draft, "params": {"volume": "5"}}]})
    assert r.status_code == 400 and "non souscriptible" in r.json()["detail"]


def test_avenant_differences_et_version_retiree_conservee(setup):
    fin, com = setup["fin"], setup["com"]
    cid, vid = new_contract(com, setup["client"])
    com.put(f"/api/contrats/versions/{vid}", json={"date_debut": "2026-02-01", "lignes": [
        {"offre_version_id": setup["soc_v"], "params": {"volume": "5"}}, {"offre_version_id": setup["ast_v"]}]})
    assert com.post(f"/api/contrats/versions/{vid}/vigueur").status_code == 200
    # le catalogue publie une v2 du service et retire la v1 de la vente
    v2 = fin.post(f"/api/catalogue/offres/{setup['soc']}/versions").json()["version"]["id"]
    assert fin.post(f"/api/catalogue/versions/{v2}/publier", json={"date_effet": "2026-06-01"}).status_code == 200
    assert fin.post(f"/api/catalogue/versions/{setup['soc_v']}/retirer").status_code == 200
    usage = fin.get(f"/api/catalogue/versions/{setup['soc_v']}/contrats").json()["contrats"]
    assert [u["reference"] for u in usage] == ["CT-001"]
    # un nouveau contrat ne peut plus souscrire la v1 retirée…
    _, other = new_contract(com, setup["client"], "CT-002")
    assert com.put(f"/api/contrats/versions/{other}", json={"lignes": [{"offre_version_id": setup["soc_v"], "params": {"volume": "5"}}]}).status_code == 400
    # … mais l'avenant du contrat qui l'a souscrite la garde
    r = com.post(f"/api/contrats/{cid}/avenants")
    assert r.status_code == 200
    av = r.json()["version"]
    assert av["numero"] == 2 and av["origine"] == "avenant" and len(av["lignes"]) == 2
    assert com.post(f"/api/contrats/{cid}/avenants").status_code == 409          # un seul brouillon
    vente = com.get(f"/api/catalogue/vente?contrat_id={cid}").json()["versions"]
    assert setup["soc_v"] in [v["id"] for v in vente]
    r = com.put(f"/api/contrats/versions/{av['id']}", json={"date_debut": "2026-07-01", "lignes": [
        {"offre_version_id": setup["soc_v"], "params": {"volume": "12"}}]})
    assert r.status_code == 200, r.text
    assert com.put(f"/api/contrats/versions/{av['id']}", json={"date_debut": "2026-01-15", "lignes": [
        {"offre_version_id": setup["soc_v"], "params": {"volume": "12"}}]}).status_code == 200
    assert com.post(f"/api/contrats/versions/{av['id']}/vigueur").status_code == 400     # effet antérieur à la v1
    com.put(f"/api/contrats/versions/{av['id']}", json={"date_debut": "2026-07-01", "lignes": [
        {"offre_version_id": setup["soc_v"], "params": {"volume": "12"}}]})
    r = com.post(f"/api/contrats/versions/{av['id']}/vigueur")
    assert r.status_code == 200, r.text
    c = r.json()["contrat"]
    diff = c["en_vigueur"]["differences"]
    assert "Retrait de « astreinte »" in diff and "« soc », volume : 5 → 12" in diff
    assert [v["etat"] for v in c["versions"]] == ["en_vigueur", "remplacee"]


def test_resiliation(setup):
    com = setup["com"]
    cid, vid = new_contract(com, setup["client"])
    assert com.post(f"/api/contrats/{cid}/resilier", json={"date": "2026-03-01", "motif": "x"}).status_code == 409
    com.put(f"/api/contrats/versions/{vid}", json={"date_debut": "2026-02-01", "lignes": [{"offre_version_id": setup["soc_v"], "params": {"volume": "5"}}]})
    com.post(f"/api/contrats/versions/{vid}/vigueur")
    assert com.post(f"/api/contrats/{cid}/resilier", json={"date": "2026-01-01", "motif": "x"}).status_code == 400
    r = com.post(f"/api/contrats/{cid}/resilier", json={"date": "2026-12-31", "motif": "Fin de collaboration"})
    assert r.status_code == 200 and r.json()["contrat"]["statut"] == "resilie"
    assert com.post(f"/api/contrats/{cid}/avenants").status_code == 409


def test_statut_echu_calcule(setup):
    com = setup["com"]
    cid, vid = new_contract(com, setup["client"])
    com.put(f"/api/contrats/versions/{vid}", json={"date_debut": "2020-01-01", "date_fin": "2021-01-01", "reconduction": False,
                                                   "lignes": [{"offre_version_id": setup["soc_v"], "params": {"volume": "5"}}]})
    assert com.post(f"/api/contrats/versions/{vid}/vigueur").status_code == 200
    assert com.get(f"/api/contrats/{cid}").json()["contrat"]["statut_affiche"] == "echu"
    assert com.get("/api/contrats").json()["contrats"][0]["statut_affiche"] == "echu"


def test_suppression_du_brouillon_initial_supprime_le_contrat(setup):
    com = setup["com"]
    cid, vid = new_contract(com, setup["client"])
    r = com.delete(f"/api/contrats/versions/{vid}")
    assert r.status_code == 200 and r.json()["contrat_supprime"] is True
    assert com.get(f"/api/contrats/{cid}").status_code == 404


def test_operations_lit_sans_ecrire(setup, as_role):
    op = as_role("operations")
    assert op.get("/api/contrats").status_code == 200
    assert op.post("/api/contrats", json={"client_id": setup["client"], "reference": "X-1"}).status_code == 403


def test_reference_et_client_controles(setup):
    com = setup["com"]
    assert com.post("/api/contrats", json={"client_id": 999999, "reference": "CT-9"}).status_code == 400
    assert com.post("/api/contrats", json={"client_id": setup["client"], "reference": "<script>"}).status_code == 400
    new_contract(com, setup["client"], "CT-dup")
    assert com.post("/api/contrats", json={"client_id": setup["client"], "reference": "CT-dup"}).status_code == 409


def test_clients(setup):
    com = setup["com"]
    assert com.post("/api/clients", json={"namespace": "avec-tiret", "raison_sociale": "X"}).status_code == 400
    assert com.post("/api/clients", json={"namespace": "client_fictif", "raison_sociale": "X"}).status_code == 409
    r = com.put(f"/api/clients/{setup['client']}", json={"raison_sociale": "Nouveau nom", "statut": "inactif"})
    assert r.status_code == 200 and r.json()["client"]["statut"] == "inactif"
    assert com.put(f"/api/clients/{setup['client']}", json={"namespace": "autre", "raison_sociale": "X"}).status_code == 400


def test_lignes_en_table_pour_l_integrite(setup):
    com = setup["com"]
    _, vid = new_contract(com, setup["client"])
    com.put(f"/api/contrats/versions/{vid}", json={"lignes": [{"offre_version_id": setup["soc_v"], "params": {"volume": "5"}}]})
    with connect() as con:
        rows = con.execute("SELECT offre_version_id FROM contrat_lignes WHERE version_id = ?", (vid,)).fetchall()
    assert [r["offre_version_id"] for r in rows] == [setup["soc_v"]]
