"""Écarts entre ce qu'un client a souscrit et ce que Bleuet mesure (lot 3).

Pour chaque ligne du contrat en vigueur, chaque paramètre lié à une mesure de Bleuet (constructeur de champs) est comparé
à la valeur mesurée sur la période (30 jours par défaut, jours connus seulement) :

| Mesure de SCOPE | Mesure de Bleuet (format 2) | Valeur comparée |
|---|---|---|
| volume_go_jour | volume_go_jour (estimé) | moyenne des jours connus |
| evenements | evenements | moyenne des jours connus |
| stockage_go | stockage_go | valeur à l'instant (format 1 : dernier jour connu) |
| integrations_actives | integrations | valeur à l'instant (actives sur 7 jours) |
| actifs_hotes | postes_vus | maximum des jours connus |
| actifs_comptes | comptes_actifs | valeur à l'instant (vus sur 30 jours) |
| postes_couverts | postes_couverts | valeur à l'instant |
| alertes_recues | alertes_recues | total ramené à 30 jours |
| alertes_editeurs | alertes_editeurs | total ramené à 30 jours |
| incidents | cas_ouverts | total ramené à 30 jours (cas DFIR-IRIS) |

Les autres mesures du catalogue (agents, temps de traitement, astreinte) ne sont pas encore fournies par Bleuet :
l'écart est « non mesuré ». Un écart au-delà de la tolérance du paramètre (``ecart_pct``) est un dépassement.
Calculs en ``Decimal`` ; aucune valeur inconnue n'est remplacée par 0.
"""
from __future__ import annotations

import datetime as dt
import json
from decimal import ROUND_HALF_UP, Decimal

CORRESPONDANCE = {
    "volume_go_jour": ("volume_go_jour", "moyenne"),
    "evenements": ("evenements", "moyenne"),
    "stockage_go": ("stockage_go", "instant_ou_dernier"),
    "integrations_actives": ("integrations", "instant"),
    "actifs_hotes": ("postes_vus", "maximum"),
    "actifs_comptes": ("comptes_actifs", "instant"),
    "postes_couverts": ("postes_couverts", "instant"),
    "alertes_recues": ("alertes_recues", "total_30j"),
    "alertes_editeurs": ("alertes_editeurs", "total_30j"),
    "incidents": ("cas_ouverts", "total_30j"),
}


def _q(d: Decimal, n: str = "0.01") -> str:
    return format(d.quantize(Decimal(n), rounding=ROUND_HALF_UP), "f")


def mesures_client(con, client_id: int, jours: int = 30, today: dt.date | None = None) -> dict:
    """Mesures reçues de Bleuet pour un client : jours [today - jours, today[ et valeurs à l'instant."""
    today = today or dt.datetime.now(dt.UTC).date()
    du = (today - dt.timedelta(days=jours)).isoformat()
    rows: dict[str, dict] = {}
    for r in con.execute("SELECT * FROM mesures WHERE client_id = ? AND jour >= ? AND jour < ? ORDER BY jour", (client_id, du, today.isoformat())):
        d = rows.setdefault(r["jour"], {"jour": r["jour"]})
        d[r["mesure"]] = {"valeur": r["valeur"], "etat": r["etat"], "raison": r["raison"],
                          **({"detail": json.loads(r["detail"])} if r["detail"] else {})}
    inst = {r["mesure"]: {"valeur": r["valeur"], "detail": json.loads(r["detail"] or "{}"), "releve_le": r["releve_le"], "recu_le": r["recu_le"],
                          "etat": r["etat"] or ("complet" if r["valeur"] is not None else "absent"), "raison": r["raison"]}
            for r in con.execute("SELECT * FROM mesures_instant WHERE client_id = ?", (client_id,))}
    return {"du": du, "au": today.isoformat(), "jours": [rows[k] for k in sorted(rows, reverse=True)], "instantane": inst}


def _mesure(m: dict, code: str, mode: str, jours: int) -> tuple[Decimal | None, str]:
    if mode in ("instant", "instant_ou_dernier"):
        c = m["instantane"].get(code) or {}
        if c.get("valeur") is not None:
            return Decimal(c["valeur"]), "valeur à l'instant"
        if mode == "instant" or c:
            if c.get("etat") == "non_attribuable":
                return None, "non attribuable chez Bleuet (client cloisonné par organization.id sur une infrastructure mutualisée)"
            return None, c.get("raison") or "non relevé"
        mode = "dernier"            # format 1 de Bleuet : stockage par jour
    vals = [Decimal(j[code]["valeur"]) for j in m["jours"] if (j.get(code) or {}).get("valeur") is not None]
    if not vals:
        etats = {(j.get(code) or {}).get("etat") for j in m["jours"]}
        if "non_attribuable" in etats:
            return None, "non attribuable chez Bleuet (client cloisonné par organization.id sur une infrastructure mutualisée)"
        return None, "aucun jour mesuré sur la période"
    if mode == "maximum":
        return max(vals), f"maximum de {len(vals)} jour(s) mesuré(s)"
    if mode == "dernier":
        return vals[0], "dernier jour mesuré"           # jours triés du plus récent au plus ancien
    if mode == "moyenne":
        return sum(vals) / len(vals), f"moyenne de {len(vals)} jour(s) mesuré(s)"
    return sum(vals) * 30 / len(vals), f"total ramené à 30 jours ({len(vals)} jour(s) mesuré(s))"


def ecarts(con, client_id: int, jours: int = 30, today: dt.date | None = None) -> dict:
    """Écarts souscrit / mesuré des contrats en vigueur du client."""
    m = mesures_client(con, client_id, jours, today)
    out = []
    for c in con.execute("SELECT c.id, c.reference, v.lignes FROM contrats c JOIN contrat_versions v ON v.contrat_id = c.id "
                         "AND v.etat = 'en_vigueur' WHERE c.client_id = ? AND c.statut = 'en_vigueur' ORDER BY c.reference", (client_id,)):
        for ln in json.loads(c["lignes"]):
            ov = con.execute("SELECT champs FROM offre_versions WHERE id = ?", (ln["offre_version_id"],)).fetchone()
            for f in json.loads(ov["champs"]) if ov else []:
                if not f.get("mesure") or f["code"] not in ln["params"]:
                    continue
                souscrit = Decimal(str(ln["params"][f["code"]]))
                item = {"contrat": c["reference"], "contrat_id": c["id"], "offre": ln["code"], "parametre": f["libelle"], "unite": f.get("unite") or "",
                        "mesure": f["mesure"], "souscrit": format(souscrit.normalize(), "f"), "mesure_valeur": None, "base": None,
                        "ecart_pct": None, "tolerance_pct": f.get("ecart_pct"), "etat": "non_mesure"}
                corr = CORRESPONDANCE.get(f["mesure"])
                if corr is None:
                    item["base"] = "mesure pas encore fournie par Bleuet"
                else:
                    val, base = _mesure(m, corr[0], corr[1], jours)
                    item["base"] = base
                    if val is not None:
                        item["mesure_valeur"] = _q(val)
                        if souscrit > 0:
                            pct = (val - souscrit) * 100 / souscrit
                            item["ecart_pct"] = _q(pct, "0.1")
                            tol = Decimal(f.get("ecart_pct") if f.get("ecart_pct") is not None else 10)
                            item["etat"] = "depassement" if pct > tol else "conforme"
                        else:
                            item["etat"] = "depassement" if val > 0 else "conforme"
                out.append(item)
    return {"periode": {"du": m["du"], "au": m["au"]}, "ecarts": out}
