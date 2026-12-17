"""Lot 3 : liaison avec Bleuet (réglages, appel durci, rangement des mesures) et écarts souscrit / mesuré. Faux serveur."""
import json

import httpx
import pytest

from app.core.db import connect
from app.services import bleuet
from tests.test_catalogue import make_offre

KEY = "bk_0123456789ab_" + "A" * 43
NOW = 1_790_000_000.0
DAY = "2026-09-20"


def payload(**over):
    jour = {"jour": DAY, "volume_go_jour": {"valeur": 40.25, "etat": "complet", "raison": None},
            "stockage_go": {"valeur": 812.5, "etat": "complet", "raison": None},
            "alertes_recues": {"valeur": 12, "etat": "complet", "raison": None, "par_gravite": {"high": 10, "low": 2}},
            "cas_ouverts": {"valeur": None, "etat": "absent", "raison": "jour non calculé"}}
    data = {"version": 1, "clients": [
        {"id_client": "client_fictif", "jours": [jour], "instantane": {"postes_couverts": {"valeur": 900, "par_solution": {"visionone": 900},
                                                                                              "releve_le": "2026-09-21T02:00:00+00:00"}}},
        {"id_client": "inconnu_scope", "jours": [jour]}]}
    data["clients"][0]["namespaces"] = ["client_fictif"]
    data.update(over)
    return data


def transport(status=200, body=None, headers=None, seen=None):
    def handler(request: httpx.Request):
        if seen is not None:
            seen.append(request)
        content = body if isinstance(body, bytes) else json.dumps(body if body is not None else payload()).encode()
        return httpx.Response(status, content=content, headers=headers or {})
    return httpx.MockTransport(handler)


@pytest.fixture
def configured(admin):
    r = admin.put("/api/admin/bleuet", json={"url": "https://bleuet.soc.example", "key": KEY})
    assert r.status_code == 200, r.text
    assert admin.post("/api/clients", json={"namespace": "client_fictif", "raison_sociale": "Client fictif"}).status_code == 200
    return admin


def test_reglages_cle_jamais_renvoyee_et_ressaisie_si_adresse_changee(configured):
    a = configured
    v = a.get("/api/admin/bleuet").json()
    assert v["cle"] is True and v["cle_prefixe"] == KEY[:15] and KEY not in json.dumps(v)
    with connect() as con:
        stored = con.execute("SELECT value FROM settings WHERE key = 'bleuet.key_enc'").fetchone()["value"]
    assert stored.startswith("v1:") and KEY not in stored
    assert a.put("/api/admin/bleuet", json={"url": "https://bleuet.soc.example"}).status_code == 200            # clé conservée
    r = a.put("/api/admin/bleuet", json={"url": "https://autre.example"})
    assert r.status_code == 400 and "ressaisissez" in r.json()["detail"]
    for bad in ({"url": "http://bleuet.example", "key": KEY}, {"url": "https://u:p@bleuet.example", "key": KEY},
                {"url": "https://bleuet.example?x=1", "key": KEY}, {"url": "https://bleuet.example", "key": "pas-une-cle"},
                {"url": "https://bleuet.example", "key": KEY, "ca_pem": "nimporte"}):
        assert a.put("/api/admin/bleuet", json=bad).status_code == 400, bad


def test_releve_range_les_mesures_et_ignore_les_inconnus(configured):
    seen = []
    etat = bleuet.sync(7, transport=transport(seen=seen), now=NOW)
    assert etat["erreur"] is None and etat["clients"] == 1 and etat["inconnus"] == 1 and etat["jours"] == 1
    req = seen[0]
    assert req.url.path == "/api/mesures/v1" and req.headers["authorization"] == f"Bearer {KEY}"
    assert req.url.params["du"] == "2026-09-14" and req.url.params["au"] == "2026-09-21"
    with connect() as con:
        rows = {r["mesure"]: r for r in con.execute("SELECT * FROM mesures")}
        inst = con.execute("SELECT * FROM mesures_instant").fetchone()
    assert rows["volume_go_jour"]["valeur"] == "40.25" and rows["stockage_go"]["valeur"] == "812.5"
    assert rows["cas_ouverts"]["valeur"] is None and rows["cas_ouverts"]["etat"] == "absent"
    assert json.loads(rows["alertes_recues"]["detail"]) == {"par_gravite": {"high": 10, "low": 2}}
    assert "evenements" not in rows                                         # format 1 : mesure absente, rien d'inventé
    assert inst["valeur"] == "900" and json.loads(inst["detail"]) == {"par_solution": {"visionone": "900"}} and inst["etat"] == "complet"
    # Nouvelle lecture du même jour : remplace (Bleuet recalcule ses jours)
    p = payload()
    p["clients"][0]["jours"][0]["volume_go_jour"]["valeur"] = 41
    bleuet.sync(7, transport=transport(body=p), now=NOW + 3600)
    with connect() as con:
        assert con.execute("SELECT valeur FROM mesures WHERE mesure = 'volume_go_jour'").fetchone()["valeur"] == "41"


@pytest.mark.parametrize("status,body,headers,msg", [
    (401, {}, None, "refuse la clé"),
    (403, {}, None, "Mesures pour SCOPE"),
    (302, b"", {"location": "https://ailleurs.example"}, "redirection"),
    (500, {}, None, "500"),
    (200, b"<html>", None, "illisible"),
    (200, {"version": 3, "clients": []}, None, "format 1 ou 2"),
])
def test_reponses_refusees(configured, status, body, headers, msg):
    etat = bleuet.sync(7, transport=transport(status, body, headers), now=NOW)
    assert msg in etat["erreur"]
    with connect() as con:
        assert con.execute("SELECT COUNT(*) AS n FROM mesures").fetchone()["n"] == 0


def test_rapprochement_sur_un_namespace_secondaire(configured):
    p = payload()
    p["clients"][0]["id_client"], p["clients"][0]["namespaces"] = "autre_ns", ["autre_ns", "client_fictif"]
    assert bleuet.sync(7, transport=transport(body=p), now=NOW)["clients"] == 1


def test_valeurs_hostiles_neutralisees(configured):
    p = payload()
    j = p["clients"][0]["jours"][0]
    j["volume_go_jour"] = {"valeur": "1e999", "etat": "complet"}
    j["stockage_go"] = {"valeur": -5, "etat": "inventé"}
    j["alertes_recues"] = "pas un objet"
    p["clients"].append({"id_client": "../../etc", "jours": [j]})
    bleuet.sync(7, transport=transport(body=p), now=NOW)
    with connect() as con:
        rows = {r["mesure"]: r for r in con.execute("SELECT * FROM mesures")}
    assert rows["volume_go_jour"]["valeur"] is None and rows["stockage_go"]["valeur"] is None
    assert rows["stockage_go"]["etat"] == "absent" and rows["alertes_recues"]["etat"] == "absent"


def test_ssrf_adresses_interdites():
    for host in ("127.0.0.1", "169.254.169.254", "0.0.0.0", "[::1]"):
        with pytest.raises(bleuet.BleuetError, match="interdite"):
            bleuet.check_host(f"https://{host}")


def test_non_configure():
    etat = bleuet.sync(7, transport=transport(), now=NOW)
    assert "non configurée" in etat["erreur"]


def test_ecarts_souscrit_mesure(configured, as_role):
    fin = as_role("finance")
    _, soc_v = make_offre(fin, code="soc", champs=[
        {"code": "volume", "libelle": "Volume", "type": "decimal", "unite": "Go/jour", "quantite_tarifee": True, "mesure": "volume_go_jour", "ecart_pct": 10},
        {"code": "postes", "libelle": "Postes", "type": "entier", "mesure": "postes_couverts", "ecart_pct": 20},
        {"code": "hotes", "libelle": "Hôtes", "type": "entier", "mesure": "actifs_hotes"},
        {"code": "agents", "libelle": "Agents", "type": "entier", "mesure": "agents"}],
        tarif={"mode": "unitaire", "periodicite": "mensuel", "prix_cents": 100})
    com = as_role("commerce")
    cid = com.get("/api/clients").json()["clients"][0]["id"]
    c = com.post("/api/contrats", json={"client_id": cid, "reference": "CT-ECART"}).json()["contrat"]
    vid = c["brouillon"]["id"]
    assert com.put(f"/api/contrats/versions/{vid}", json={"date_debut": "2026-01-01", "lignes": [
        {"offre_version_id": soc_v, "params": {"volume": "35", "postes": 1000, "hotes": 50, "agents": 10}}]}).status_code == 200
    assert com.post(f"/api/contrats/versions/{vid}/vigueur").status_code == 200
    import datetime as dt
    today = dt.date.today()
    p = payload()
    p["clients"][0]["jours"] = [
        {**p["clients"][0]["jours"][0], "jour": (today - dt.timedelta(days=1)).isoformat(), "volume_go_jour": {"valeur": 38, "etat": "complet"}},
        {**p["clients"][0]["jours"][0], "jour": (today - dt.timedelta(days=2)).isoformat(), "volume_go_jour": {"valeur": 42, "etat": "complet"}}]
    bleuet.sync(7, transport=transport(body=p))
    r = com.get(f"/api/clients/{cid}/mesures")
    assert r.status_code == 200, r.text
    e = {x["parametre"]: x for x in r.json()["ecarts"]}
    assert e["Volume"]["mesure_valeur"] == "40.00" and e["Volume"]["ecart_pct"] == "14.3" and e["Volume"]["etat"] == "depassement"
    assert e["Postes"]["mesure_valeur"] == "900.00" and e["Postes"]["etat"] == "conforme"           # −10 % : sous la tolérance
    assert e["Hôtes"]["etat"] == "non_mesure" and e["Hôtes"]["base"] == "aucun jour mesuré sur la période"    # format 1 : pas de postes vus
    assert e["Agents"]["etat"] == "non_mesure" and "pas encore fournie" in e["Agents"]["base"]
    assert len(r.json()["mesures"]["jours"]) == 2


def test_droits(configured, as_role):
    op = as_role("operations")
    assert op.get("/api/admin/bleuet").status_code == 403
    assert op.post("/api/admin/bleuet/releve").status_code == 403
    cid = op.get("/api/clients").json()["clients"][0]["id"]
    assert op.get(f"/api/clients/{cid}/mesures").status_code == 200


def payload_v2(today):
    import datetime as dt
    def jour(d, go, vus, ev_cs):
        return {"jour": (today - dt.timedelta(days=d)).isoformat(),
                "volume_go_jour": {"valeur": go, "etat": "complet", "raison": None, "estime": True},
                "evenements": {"valeur": 1_200_000, "etat": "complet", "raison": None},
                "integrations_actives": {"valeur": 4, "etat": "complet", "raison": None},
                "postes_vus": {"valeur": vus, "etat": "partiel", "raison": "jour incomplet dans Bleuet"},
                "alertes_recues": {"valeur": 3, "etat": "complet", "raison": None, "par_gravite": {"high": 3}},
                "alertes_editeurs": {"valeur": ev_cs, "etat": "complet", "raison": None, "par_plateforme": {"CrowdStrike": ev_cs, "Vision One": 0}},
                "cas_ouverts": {"valeur": 1, "etat": "complet", "raison": None}}
    return {"version": 2, "clients": [{"id_client": "client_fictif", "namespaces": ["client_fictif"],
                                       "jours": [jour(1, 20, 55, 4), jour(2, 30, 60, 2)],
                                       "instantane": {
                                           "stockage_go": {"valeur": None, "etat": "non_attribuable", "raison": "non attribuable : client cloisonné"},
                                           "postes_couverts": {"valeur": 120, "par_solution": {"crowdstrike": 120}, "releve_le": "2026-12-16T02:00:00+00:00"},
                                           "comptes_actifs": {"valeur": 310, "etat": "complet", "active_directory": 300, "entra_id": 10, "jours": 30},
                                           "integrations": {"valeur": 3, "etat": "complet", "noms": ["windows", "fortinet_fortigate", "<script>", "system"],
                                                            "jours": 7}}}]}


def test_format_2_nouvelles_mesures_et_ecarts(configured, as_role):
    import datetime as dt
    today = dt.date.today()
    fin = as_role("finance")
    _, soc_v = make_offre(fin, code="soc2", champs=[
        {"code": "hotes", "libelle": "Hôtes", "type": "entier", "mesure": "actifs_hotes", "ecart_pct": 5},
        {"code": "comptes", "libelle": "Comptes", "type": "entier", "mesure": "actifs_comptes", "ecart_pct": 10},
        {"code": "edit", "libelle": "Alertes éditeurs", "type": "entier", "mesure": "alertes_editeurs", "ecart_pct": 10},
        {"code": "stock", "libelle": "Stockage", "type": "decimal", "mesure": "stockage_go"},
        {"code": "integ", "libelle": "Intégrations", "type": "entier", "mesure": "integrations_actives", "ecart_pct": 0}],
        tarif={"mode": "forfait", "periodicite": "mensuel", "prix_cents": 100})
    com = as_role("commerce")
    cid = com.get("/api/clients").json()["clients"][0]["id"]
    c = com.post("/api/contrats", json={"client_id": cid, "reference": "CT-V2"}).json()["contrat"]
    vid = c["brouillon"]["id"]
    assert com.put(f"/api/contrats/versions/{vid}", json={"date_debut": "2026-01-01", "lignes": [
        {"offre_version_id": soc_v, "params": {"hotes": 50, "comptes": 300, "edit": 100, "stock": "500", "integ": 3}}]}).status_code == 200
    assert com.post(f"/api/contrats/versions/{vid}/vigueur").status_code == 200
    etat = bleuet.sync(7, transport=transport(body=payload_v2(today)))
    assert etat["erreur"] is None and etat["jours"] == 2
    with connect() as con:
        inst = {r["mesure"]: r for r in con.execute("SELECT * FROM mesures_instant")}
        rows = con.execute("SELECT * FROM mesures WHERE mesure = 'alertes_editeurs' ORDER BY jour").fetchall()
    assert json.loads(inst["integrations"]["detail"])["noms"] == ["fortinet_fortigate", "system", "windows"]    # nom hostile écarté
    assert inst["stockage_go"]["etat"] == "non_attribuable" and inst["stockage_go"]["valeur"] is None
    assert json.loads(rows[0]["detail"]) == {"par_plateforme": {"CrowdStrike": 2, "Vision One": 0}}
    r = com.get(f"/api/clients/{cid}/mesures").json()
    e = {x["parametre"]: x for x in r["ecarts"]}
    assert e["Hôtes"]["mesure_valeur"] == "60.00" and e["Hôtes"]["etat"] == "depassement" and "maximum" in e["Hôtes"]["base"]
    assert e["Comptes"]["mesure_valeur"] == "310.00" and e["Comptes"]["etat"] == "conforme"
    assert e["Alertes éditeurs"]["mesure_valeur"] == "90.00" and e["Alertes éditeurs"]["etat"] == "conforme"      # 6 sur 2 jours → 90 / 30 j
    assert e["Stockage"]["etat"] == "non_mesure" and "non attribuable" in e["Stockage"]["base"]
    assert e["Intégrations"]["mesure_valeur"] == "3.00" and e["Intégrations"]["etat"] == "conforme"
