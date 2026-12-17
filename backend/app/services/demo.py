"""Jeu de démonstration **fictif** : catalogue, clients et contrats inventés (aucune donnée réelle de client).

Sert à la démonstration et aux captures ; refuse de s'exécuter sur une base qui contient déjà des offres ou des clients.
"""
from __future__ import annotations

import datetime as dt
import math
import time

from app.services import bleuet, catalogue, clients, contrats, documents, pdf
from app.services import portefeuille as PF

USER = "demo"


def _offre(con, kind, code, libelle, description, version, service_id=None, date="2025-01-01"):
    o = catalogue.create_offre(con, USER, {"kind": kind, "code": code, "libelle": libelle, "description": description,
                                           "service_id": service_id})
    vid = con.execute("SELECT id FROM offre_versions WHERE offre_id = ?", (o["id"],)).fetchone()["id"]
    catalogue.update_version(con, USER, vid, version)
    catalogue.publish(con, USER, vid, date)
    return o, vid


def load(con) -> str:
    if con.execute("SELECT 1 FROM offres").fetchone() or con.execute("SELECT 1 FROM clients").fetchone():
        return "Base non vide : jeu de démonstration non chargé"
    soc, soc_v = _offre(con, "service", "soc-elastic", "SOC managé Elastic", "Supervision 8x5 sur Elastic Security, détection et qualification.", {
        "champs": [
            {"code": "volume", "libelle": "Volumétrie souscrite", "type": "decimal", "unite": "Go/jour", "min": "1", "max": "2000",
             "quantite_tarifee": True, "mesure": "volume_go_jour", "ecart_pct": 10},
            {"code": "actifs", "libelle": "Actifs surveillés", "type": "entier", "unite": "actifs", "min": "1", "max": "100000",
             "mesure": "actifs_hotes", "ecart_pct": 15},
            {"code": "revue", "libelle": "Fréquence de la revue client", "type": "liste", "choix": ["trimestrielle", "mensuelle"],
             "defaut": "trimestrielle"},
        ],
        "tarif": {"mode": "tranches", "periodicite": "mensuel", "paliers": [
            {"jusqua": "10", "prix_cents": 30000}, {"jusqua": "50", "prix_cents": 20000}, {"jusqua": None, "prix_cents": 12000}]},
        "cout_prevu": [{"poste": "heure_analyste_n1", "quantite": "2", "base": "unite", "note": "qualification"},
                       {"poste": "heure_analyste_n2", "quantite": "6", "base": "mois", "note": "revue et réglage"},
                       {"poste": "go_ingere", "quantite": "30", "base": "unite"}],
    })
    _offre(con, "option", "astreinte-247", "Astreinte 24/7", "Traitement des alertes critiques la nuit et le week-end.", {
        "champs": [], "tarif": {"mode": "forfait", "periodicite": "mensuel", "prix_cents": 250000},
        "cout_prevu": [{"poste": "heure_astreinte", "quantite": "20", "base": "mois"}],
    }, service_id=soc["id"])
    _offre(con, "option", "retention-longue", "Rétention prolongée", "Conservation des journaux au-delà de 90 jours.", {
        "champs": [{"code": "mois", "libelle": "Durée de rétention", "type": "duree_mois", "defaut": 12},
                   {"code": "stockage", "libelle": "Stockage supplémentaire", "type": "decimal", "unite": "Go", "quantite_tarifee": True,
                    "mesure": "stockage_go", "ecart_pct": 20}],
        "tarif": {"mode": "unitaire", "periodicite": "mensuel", "prix_cents": 3},
        "cout_prevu": [{"poste": "go_stocke", "quantite": "1", "base": "unite"}],
    }, service_id=soc["id"])
    _offre(con, "option", "mise-en-service", "Mise en service", "Raccordement des sources et réglage initial.", {
        "champs": [], "tarif": {"mode": "ponctuel", "prix_cents": 450000},
        "cout_prevu": [{"poste": "heure_analyste_n3", "quantite": "24", "base": "mois"}],
    }, service_id=soc["id"])
    edr, _ = _offre(con, "service", "supervision-edr", "Supervision EDR éditeur", "Surveillance des consoles EDR du client.", {
        "champs": [{"code": "postes", "libelle": "Postes couverts", "type": "entier", "unite": "postes", "min": "10", "max": "50000",
                    "quantite_tarifee": True, "mesure": "postes_couverts", "ecart_pct": 10}],
        "tarif": {"mode": "paliers", "periodicite": "mensuel", "paliers": [
            {"jusqua": "500", "prix_cents": 400}, {"jusqua": "2000", "prix_cents": 320}, {"jusqua": None, "prix_cents": 250}]},
        "cout_prevu": [{"poste": "heure_analyste_n1", "quantite": "0.01", "base": "unite"}],
    })
    sell = {v["code"]: v["id"] for v in catalogue.sellable(con)}
    today = dt.date.today()
    m = lambda n: PF._add_months(today, n).isoformat()  # noqa: E731

    def client(ns, nom):
        return clients.create(con, USER, {"namespace": ns, "raison_sociale": f"{nom} (fictif)"})["id"]

    def contrat(cid, ref, debut, lignes, fin=None, recon=True, vigueur=True):
        c = contrats.create(con, USER, {"client_id": cid, "reference": ref})
        vid = c["versions"][0]["id"]
        contrats.update_draft(con, USER, vid, {"date_debut": debut, "date_fin": fin, "reconduction": recon, "preavis_mois": 3, "lignes": lignes})
        if vigueur:
            contrats.put_in_force(con, USER, vid)
            _dater(con, vid, debut)
        return c["id"], vid

    soc = lambda go, actifs, remise=None: {"offre_version_id": soc_v, "params": {"volume": str(go), "actifs": actifs}, "remise_pct": remise}  # noqa: E731
    opt = lambda code, **params: {"offre_version_id": sell[code], "params": params}  # noqa: E731

    a = client("client_demo_a", "Exemple Industrie")
    _, v1 = contrat(a, "DEMO-2026-001", "2026-02-01", [soc(35, 1200, "5"), opt("astreinte-247"), opt("mise-en-service")], fin="2029-01-31")
    b = client("client_demo_b", "Démo Services")
    contrat(b, "DEMO-2026-002", m(-9), [opt("supervision-edr", postes=850)], fin=m(4))                  # préavis dans un mois
    c = client("client_demo_c", "Modèle Logistique")
    contrat(c, "DEMO-2026-003", m(-11), [soc(12, 300), opt("retention-longue", mois=12, stockage="4000")], fin=m(2), recon=False)
    d = client("client_demo_d", "Spécimen Santé")
    d_id, d_v = contrat(d, "DEMO-2026-004", m(-7), [soc(60, 2500), opt("astreinte-247")])
    av = contrats.new_amendment(con, USER, d_id)["id"]                                   # avenant : montée en volume
    contrats.update_draft(con, USER, av, {"date_debut": m(-2), "reconduction": True, "preavis_mois": 3, "lignes": [soc(80, 2500), opt("astreinte-247")]})
    contrats.put_in_force(con, USER, av)
    _dater(con, av, m(-2))
    _, d_edr = contrat(d, "DEMO-2026-005", m(-3), [opt("supervision-edr", postes=2400)])
    e = client("client_demo_e", "Gabarit Énergie")
    e_id, _ = contrat(e, "DEMO-2025-006", m(-13), [soc(20, 500)])
    contrats.terminate(con, USER, e_id, {"date": m(-2), "motif": "Service repris en interne (exemple fictif)"})
    con.execute("UPDATE contrats SET resilie_le = ? WHERE id = ?", (_ts(m(-2)) - 30 * 86400, e_id))
    f = client("client_demo_f", "Échantillon Distribution")
    contrat(f, "DEMO-2026-007", m(1), [soc(25, 700), opt("mise-en-service")], fin=m(37))               # signé, effet le mois prochain
    g = client("client_demo_g", "Prototype Conseil")
    _, brouillon = contrat(g, "DEMO-2026-008", m(1), [opt("supervision-edr", postes=400)], vigueur=False)
    con.execute("UPDATE contrat_versions SET saisi_le = ?, maj_le = NULL WHERE id = ?", (time.time() - 47 * 86400, brouillon))

    for vid in (v1, av, d_edr):                    # exemplaires signés déposés pour une partie des contrats (PDF généré par SCOPE)
        _signer(con, vid)
    bleuet.store(con, _mesures(today))
    return f"Jeu fictif chargé : 5 offres, 7 clients, 8 contrats ({edr['code']} en brouillon), mesures de Bleuet simulées sur 30 jours"


def _ts(iso: str) -> float:
    return dt.datetime.fromisoformat(iso).timestamp()


def _dater(con, vid: int, debut: str) -> None:
    """Date la mise en vigueur une semaine avant l'effet (au plus tard maintenant) : la démonstration a un historique."""
    con.execute("UPDATE contrat_versions SET vigueur_le = ? WHERE id = ?", (min(time.time(), _ts(debut) - 7 * 86400), vid))


def _signer(con, vid: int) -> None:
    v = contrats.get_version(con, vid)
    c = contrats.get(con, v["contrat_id"])
    data = pdf.contrat_pdf(con, c, v, USER)
    ok = documents.validate_meta(con, vid, {"nature": "avenant_signe" if v["origine"] == "avenant" else "contrat_signe",
                                            "nom": f"{c['reference']}-signe.pdf", "date_signature": None, "note": "Exemple fictif"})
    fichier, key = documents.encrypt_to_disk(data)
    documents.insert(con, USER, ok, data, fichier, key)


def _mesures(today: dt.date) -> dict:
    """Mesures simulées (format 2 de Bleuet) : suites déterministes, sans aléa, pour quatre clients fictifs."""
    def serie(base: float, i: int, k: int) -> float:
        return base * (1 + 0.12 * math.sin(i * 0.9 + k) + 0.004 * i) * (0.72 if (today - dt.timedelta(days=30 - i)).weekday() >= 5 else 1)

    def jours(k, go, ev, postes, alertes, editeurs, cas):
        out = []
        for i in range(30):
            jour = (today - dt.timedelta(days=30 - i)).isoformat()
            cell = lambda v, **x: {"valeur": v, "etat": "complet", "raison": None, **x}  # noqa: E731
            j = {"jour": jour, "volume_go_jour": cell(round(serie(go, i, k), 2), estime=True), "evenements": cell(int(serie(ev, i, k))),
                 "integrations_actives": cell(6 + k), "postes_vus": cell(int(serie(postes, i, k + 2) / (0.72 if serie(1, i, 0) < 0.8 else 1) * 0.98)),
                 "alertes_recues": cell(int(serie(alertes, i, k + 1)), par_gravite={"high": int(alertes * 0.2), "medium": int(alertes * 0.8)}),
                 "alertes_editeurs": cell(int(serie(editeurs, i, k + 3)), par_plateforme={"CrowdStrike": int(editeurs)}) if editeurs
                 else {"valeur": None, "etat": "absent", "raison": "aucune plateforme d'éditeur suivie pour ce client"},
                 "cas_ouverts": cell(cas if i % 3 == k % 3 else 0)}
            out.append(j)
        return out

    def inst(stock, postes, comptes, integ):
        return {"stockage_go": {"valeur": stock, "etat": "complet", "raison": None},
                "postes_couverts": ({"valeur": postes, "etat": "complet", "par_solution": {"crowdstrike": postes}, "releve_le": today.isoformat()}
                                    if postes else {"valeur": None, "etat": "absent", "par_solution": {}, "raison": "aucune solution EDR relevée"}),
                "comptes_actifs": {"valeur": comptes, "etat": "complet", "active_directory": int(comptes * 0.9), "entra_id": comptes - int(comptes * 0.9),
                                   "jours": 30},
                "integrations": {"valeur": len(integ), "etat": "complet", "noms": integ, "jours": 7}}

    base = ["windows", "system", "fortinet_fortigate", "o365", "auditd", "netskope", "sysmon_linux", "panw"]
    return {"version": 2, "clients": [
        {"id_client": "client_demo_a", "jours": jours(0, 33, 41_000_000, 1150, 18, 0, 1), "instantane": inst(2900, None, 1340, base[:6])},
        {"id_client": "client_demo_b", "jours": jours(1, 0.4, 300_000, 0, 0, 9, 1), "instantane": inst(None, 905, 610, base[:2])},
        {"id_client": "client_demo_c", "jours": jours(2, 4.1, 5_200_000, 260, 6, 0, 0), "instantane": inst(3600, None, 280, base[:4])},
        {"id_client": "client_demo_d", "jours": jours(3, 93, 118_000_000, 2380, 44, 21, 2), "instantane": inst(7900, 2960, 3100, base)},
    ]}
