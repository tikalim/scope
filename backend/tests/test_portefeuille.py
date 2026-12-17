"""Portefeuille : revenu récurrent, évolution et projection, échéances, points à surveiller, recherche. Données fictives."""
import datetime as dt

from app.core.db import connect
from app.services import portefeuille as PF
from tests.test_contrats import new_contract, setup  # noqa: F401  (fixture)
from tests.test_documents import deposer

TODAY = dt.date.today()


def _contrat(setup, ref, debut, fin=None, recon=True, volume="12", client=None):  # noqa: F811
    com = setup["com"]
    cid, vid = new_contract(com, client or setup["client"], ref)
    r = com.put(f"/api/contrats/versions/{vid}", json={"date_debut": debut, "date_fin": fin, "reconduction": recon, "preavis_mois": 3,
                                                       "lignes": [{"offre_version_id": setup["soc_v"], "params": {"volume": volume}}]})
    assert r.status_code == 200, r.text
    assert com.post(f"/api/contrats/versions/{vid}/vigueur").status_code == 200
    return cid, vid, r.json()["version"]["totaux"]["mensuel_cents"]


def test_indicateurs_evolution_et_projection(setup):  # noqa: F811
    com = setup["com"]
    il_y_a_6_mois = PF._add_months(TODAY, -6).isoformat()
    fin_dans_2_mois = PF._add_months(TODAY, 2).isoformat()
    _, _, a = _contrat(setup, "CT-A", il_y_a_6_mois)
    autre = com.post("/api/clients", json={"namespace": "autre_fictif", "raison_sociale": "Autre fictif"}).json()["client"]["id"]
    _, _, b = _contrat(setup, "CT-B", PF._add_months(TODAY, -2).isoformat(), fin_dans_2_mois, recon=False, volume="30", client=autre)
    r = com.get("/api/portefeuille")
    assert r.status_code == 200, r.text
    p = r.json()
    k = p["indicateurs"]
    assert k["rrm_cents"] == a + b and k["annuel_cents"] == (a + b) * 12 and k["clients_sous_contrat"] == 2
    assert k["rrm_il_y_a_12_mois_cents"] == 0 and k["rrm_dans_6_mois_cents"] == a        # CT-B finit sans reconduction
    assert k["rrm_a_echeance_cents"] == b and k["contrats"]["en_vigueur"] == 2
    ev = p["evolution"]
    assert len(ev) == 18 and [x["projection"] for x in ev].count(True) == 6
    assert ev[11]["rrm_cents"] == a + b and ev[11]["au"] == TODAY.isoformat()
    assert ev[7]["rrm_cents"] == a                                                        # il y a 4 mois : CT-A seul
    assert [c["client"] for c in p["par_client"]] == ["Autre fictif", "Client fictif"]
    assert p["par_service"][0]["code"] == "soc" and p["par_service"][0]["clients"] == 2 and p["par_service"][0]["rrm_cents"] == a + b
    e = p["echeances"]
    assert len(e) == 1 and e[0]["type"] == "fin" and e[0]["reference"] == "CT-B"
    types = {x["type"] for x in p["a_surveiller"]}
    assert {"fin", "signe_manquant"} <= types
    assert p["a_surveiller"][0]["gravite"] == "haute"                                     # les plus graves d'abord
    assert [m["type"] for m in p["mouvements"]] == ["contrat", "contrat"] and p["mouvements"][0]["variation_cents"] in (a, b)


def test_preavis_signe_depose_resiliation_et_avenant(setup):  # noqa: F811
    com = setup["com"]
    fin = PF._add_months(TODAY, 4).isoformat()                    # préavis de 3 mois : limite dans environ un mois
    cid, vid, a = _contrat(setup, "CT-P", PF._add_months(TODAY, -8).isoformat(), fin, recon=True)
    assert deposer(com, vid).status_code == 200
    p = com.get("/api/portefeuille").json()
    pre = [x for x in p["a_surveiller"] if x["type"] == "preavis"]
    assert len(pre) == 1 and pre[0]["date"] == PF._add_months(dt.date.fromisoformat(fin), -3).isoformat()
    assert not [x for x in p["a_surveiller"] if x["type"] == "signe_manquant"]
    assert p["clients"][0]["prochaine_echeance"]["type"] == "preavis"
    # avenant à effet futur : la projection en tient compte, pas le présent
    av = com.post(f"/api/contrats/{cid}/avenants").json()["version"]["id"]
    futur = PF._add_months(TODAY, 2).isoformat()
    r = com.put(f"/api/contrats/versions/{av}", json={"date_debut": futur, "date_fin": fin, "reconduction": True, "preavis_mois": 3,
                                                      "lignes": [{"offre_version_id": setup["soc_v"], "params": {"volume": "40"}}]})
    b = r.json()["version"]["totaux"]["mensuel_cents"]
    assert com.post(f"/api/contrats/versions/{av}/vigueur").status_code == 200
    p = com.get("/api/portefeuille").json()
    assert p["indicateurs"]["rrm_cents"] == a and p["indicateurs"]["rrm_dans_6_mois_cents"] == b and b > a
    assert p["mouvements"][0]["type"] == "avenant" and p["mouvements"][0]["variation_cents"] == b - a
    # résiliation datée dans le futur : le revenu court jusque-là, la projection tombe à zéro
    assert com.post(f"/api/contrats/{cid}/resilier", json={"date": futur, "motif": "Test"}).status_code == 200
    p = com.get("/api/portefeuille").json()
    assert p["indicateurs"]["rrm_cents"] == a and p["indicateurs"]["rrm_dans_6_mois_cents"] == 0
    assert p["indicateurs"]["contrats"]["resilie"] == 1
    assert p["mouvements"][0]["type"] == "resiliation" and p["mouvements"][0]["variation_cents"] == -b


def test_brouillon_ancien(setup):  # noqa: F811
    cid, _ = new_contract(setup["com"], setup["client"], "CT-VIEUX")
    with connect() as con:
        con.execute("UPDATE contrat_versions SET saisi_le = saisi_le - ?, maj_le = NULL WHERE contrat_id = ?", (45 * 86400, cid))
        p = PF.synthese(con)
    b = [x for x in p["a_surveiller"] if x["type"] == "brouillon_ancien"]
    assert len(b) == 1 and "45 jours" in b[0]["titre"] and p["indicateurs"]["contrats"]["brouillon"] == 1


def test_recherche_selon_les_droits(setup, as_role):  # noqa: F811
    _contrat(setup, "CT-RECH", "2026-01-01")
    com = setup["com"]
    r = com.get("/api/recherche", params={"q": "fictif"}).json()["resultats"]
    assert {x["type"] for x in r} == {"client", "contrat"}
    assert com.get("/api/recherche", params={"q": "ct-rech"}).json()["resultats"][0]["lien"].startswith("#/contrats/")
    assert [x["type"] for x in com.get("/api/recherche", params={"q": "soc"}).json()["resultats"]] == ["offre"]
    assert com.get("/api/recherche", params={"q": "%"}).json()["resultats"] == []                  # trop court
    assert com.get("/api/recherche", params={"q": "%%"}).json()["resultats"] == []                 # joker neutralisé
    assert com.get("/api/recherche", params={"q": "x" * 81}).status_code == 422


def test_mois():
    assert PF._add_months(dt.date(2026, 3, 31), -1) == dt.date(2026, 2, 28)
    assert PF._add_months(dt.date(2026, 11, 30), 3) == dt.date(2027, 2, 28)
    assert PF._num("1234.50") == "1\u202f234,5" and PF._num("60.00") == "60"
