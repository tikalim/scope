"""Jeu de démonstration **fictif** : catalogue, clients et contrats inventés (aucune donnée réelle de client).

Sert à la démonstration et aux captures ; refuse de s'exécuter sur une base qui contient déjà des offres ou des clients.
"""
from __future__ import annotations

from app.services import catalogue, clients, contrats

USER = "demo"


def _offre(con, kind, code, libelle, description, version, service_id=None, date="2026-01-01"):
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
    a = clients.create(con, USER, {"namespace": "client_demo_a", "raison_sociale": "Exemple Industrie (fictif)"})
    b = clients.create(con, USER, {"namespace": "client_demo_b", "raison_sociale": "Démo Services (fictif)"})
    c1 = contrats.create(con, USER, {"client_id": a["id"], "reference": "DEMO-2026-001"})
    sell = {v["code"]: v["id"] for v in catalogue.sellable(con)}
    v1 = c1["versions"][0]["id"]
    contrats.update_draft(con, USER, v1, {"date_debut": "2026-02-01", "date_fin": "2029-01-31", "reconduction": True, "preavis_mois": 3,
                                          "lignes": [{"offre_version_id": soc_v, "params": {"volume": "35", "actifs": 1200}, "remise_pct": "5"},
                                                     {"offre_version_id": sell["astreinte-247"], "params": {}},
                                                     {"offre_version_id": sell["mise-en-service"], "params": {}}]})
    contrats.put_in_force(con, USER, v1)
    c2 = contrats.create(con, USER, {"client_id": b["id"], "reference": "DEMO-2026-002"})
    contrats.update_draft(con, USER, c2["versions"][0]["id"], {"date_debut": "2026-03-01", "lignes": [
        {"offre_version_id": sell["supervision-edr"], "params": {"postes": 850}}]})
    return f"Jeu fictif chargé : 5 offres, 2 clients, 2 contrats ({edr['code']} en brouillon)"
