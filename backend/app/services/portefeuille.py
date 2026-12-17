"""Portefeuille : vue d'ensemble des contrats pour la direction, le pilotage du service et le commerce.

Tout est calculé à la lecture, à partir des contrats (versions en vigueur et remplacées), des documents et des mesures
de Bleuet déjà reçues ; rien n'est stocké. Argent en centimes entiers (règle 4) : aucune division de montant ici, seulement
des sommes de ``totaux.mensuel_cents`` déjà arrondis ligne par ligne.

- **Revenu récurrent mensuel** (RRM) : somme des récurrents mensuels des contrats en vigueur à une date (version dont la
  date d'effet est la plus récente à cette date ; contrat ni résilié ni échu à cette date). L'annuel est RRM × 12.
- **Évolution** : RRM au dernier jour de chacun des 12 derniers mois (aujourd'hui pour le mois en cours), puis
  **projection** sur 6 mois d'après ce qui est déjà signé (avenants à effet futur, résiliations datées, fins sans
  reconduction). La projection n'est pas une prévision commerciale.
- **À surveiller** : préavis et fins de contrat à venir, exemplaires signés manquants, brouillons qui traînent,
  dépassements et sous-utilisations (souscrit / mesuré), clients actifs sans contrat, mesures de Bleuet absentes.
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import time
from decimal import Decimal

from app.services import documents, ecarts

HORIZON_JOURS = 180              # échéances affichées
BROUILLON_JOURS = 30             # un brouillon non modifié depuis ce délai est signalé
SOUS_UTILISATION_PCT = Decimal(-50)
MOIS_PASSES, MOIS_FUTURS = 12, 6
GRAVITES = {"haute": 0, "moyenne": 1, "info": 2}
MAX_A_SURVEILLER = 200


def _add_months(d: dt.date, n: int) -> dt.date:
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return dt.date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def _month_end(y: int, m: int) -> dt.date:
    return dt.date(y, m, calendar.monthrange(y, m)[1])


def _load(con) -> list[dict]:
    """Contrats avec leurs versions passées en vigueur (en vigueur ou remplacées), triées par numéro."""
    out = {}
    for r in con.execute("SELECT c.id, c.client_id, c.reference, c.statut, c.date_resiliation, cl.raison_sociale, cl.namespace "
                         "FROM contrats c JOIN clients cl ON cl.id = c.client_id"):
        out[r["id"]] = {**dict(r), "versions": [], "brouillon": None}
    for v in con.execute("SELECT id, contrat_id, numero, etat, date_debut, date_fin, reconduction, preavis_mois, lignes, totaux, origine, "
                         "saisi_le, maj_le, vigueur_le, vigueur_par FROM contrat_versions ORDER BY contrat_id, numero"):
        c = out.get(v["contrat_id"])
        if c is None:
            continue
        d = dict(v)
        d["totaux"] = json.loads(v["totaux"] or "{}")
        d["reconduction"] = bool(v["reconduction"])
        if v["etat"] == "brouillon":
            c["brouillon"] = d
        elif v["date_debut"]:
            d["lignes"] = json.loads(v["lignes"] or "[]")
            c["versions"].append(d)
    return list(out.values())


def _version_at(c: dict, day: str) -> dict | None:
    """Version qui s'applique au contrat ce jour-là, ou None (pas encore d'effet, résilié, échu)."""
    if c["date_resiliation"] and c["date_resiliation"] <= day:
        return None
    cur = None
    for v in c["versions"]:
        if v["date_debut"] <= day:
            cur = v
    if cur is None or (cur["date_fin"] and not cur["reconduction"] and cur["date_fin"] < day):
        return None
    return cur


def _rrm(c: dict, day: str) -> int:
    v = _version_at(c, day)
    return int(v["totaux"].get("mensuel_cents") or 0) if v else 0


def _evolution(contrats: list[dict], today: dt.date) -> list[dict]:
    pts = []
    for k in range(-(MOIS_PASSES - 1), MOIS_FUTURS + 1):
        ref = _add_months(today.replace(day=1), k)
        day = today if k == 0 else _month_end(ref.year, ref.month)
        iso = day.isoformat()
        pts.append({"mois": f"{ref.year:04d}-{ref.month:02d}", "au": iso, "projection": k > 0,
                    "rrm_cents": sum(_rrm(c, iso) for c in contrats),
                    "contrats": sum(1 for c in contrats if _version_at(c, iso) is not None)})
    return pts


def _echeance(c: dict, v: dict, today: dt.date) -> dict | None:
    """Prochaine date qui compte pour un contrat en vigueur : limite de préavis (reconduction tacite) ou fin."""
    if not v["date_fin"]:
        return None
    fin = dt.date.fromisoformat(v["date_fin"])
    if fin < today and v["reconduction"]:
        return None                    # reconduit : la date de fin saisie est dépassée, plus d'échéance connue
    base = {"contrat_id": c["id"], "reference": c["reference"], "client_id": c["client_id"], "client": c["raison_sociale"],
            "date_fin": v["date_fin"], "reconduction": v["reconduction"], "rrm_cents": int(v["totaux"].get("mensuel_cents") or 0)}
    if v["reconduction"]:
        limite = _add_months(fin, -int(v["preavis_mois"] or 0))
        if limite >= today:
            return {**base, "type": "preavis", "date": limite.isoformat(), "jours": (limite - today).days}
        return {**base, "type": "reconduction", "date": v["date_fin"], "jours": (fin - today).days}
    return {**base, "type": "fin", "date": v["date_fin"], "jours": (fin - today).days}


def _item(type_: str, gravite: str, titre: str, detail: str, lien: str, client: str | None = None, **extra) -> dict:
    return {"type": type_, "gravite": gravite, "titre": titre, "detail": detail, "lien": lien, "client": client, **extra}


def _fr(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[0:4]}"


def synthese(con, today: dt.date | None = None, now: float | None = None) -> dict:
    today = today or dt.date.today()
    now = time.time() if now is None else now
    iso = today.isoformat()
    contrats = _load(con)
    clients = {r["id"]: dict(r) for r in con.execute("SELECT id, namespace, raison_sociale, statut FROM clients")}
    sante = {cid: {"client_id": cid, "client": c["raison_sociale"], "namespace": c["namespace"], "statut": c["statut"], "rrm_cents": 0,
                   "contrats_en_vigueur": 0, "depassements": 0, "signes_manquants": 0, "prochaine_echeance": None}
             for cid, c in clients.items()}
    a_surveiller: list[dict] = []
    echeances: list[dict] = []
    services: dict[str, dict] = {}
    statuts = {"brouillon": 0, "en_vigueur": 0, "echu": 0, "resilie": 0}

    for c in contrats:
        v = _version_at(c, iso)
        s = sante[c["client_id"]]
        if c["statut"] in ("resilie", "brouillon"):
            statuts[c["statut"]] += 1
        elif v is None and c["versions"] and c["versions"][-1]["date_debut"] <= iso:
            statuts["echu"] += 1
        else:
            statuts["en_vigueur"] += 1       # y compris un contrat signé dont la date d'effet est à venir
        b = c["brouillon"]
        if b is not None:
            age = int((now - float(b["maj_le"] or b["saisi_le"])) // 86400)
            if age >= BROUILLON_JOURS:
                quoi = "Avenant" if c["versions"] else "Contrat"
                a_surveiller.append(_item("brouillon_ancien", "info", f"{quoi} en préparation depuis {age} jours",
                                          f"{c['reference']} — dernière modification il y a {age} jours", f"#/contrats/{c['id']}",
                                          c["raison_sociale"]))
        if v is None:
            continue
        rrm = int(v["totaux"].get("mensuel_cents") or 0)
        s["rrm_cents"] += rrm
        s["contrats_en_vigueur"] += 1
        for ln in v["lignes"]:
            g = services.setdefault(ln["code"], {"code": ln["code"], "libelle": ln["libelle"], "kind": ln["kind"], "rrm_cents": 0,
                                                 "clients": set(), "lignes": 0})
            g["rrm_cents"] += int(ln["prix"].get("mensuel_cents") or 0)
            g["clients"].add(c["client_id"])
            g["lignes"] += 1
        if not documents.has_signed(con, v["id"]):
            s["signes_manquants"] += 1
            a_surveiller.append(_item("signe_manquant", "moyenne", "Exemplaire signé manquant",
                                      f"{c['reference']}, version {v['numero']} en vigueur depuis le {_fr(v['date_debut'])}",
                                      f"#/contrats/{c['id']}", c["raison_sociale"]))
        e = _echeance(c, v, today)
        if e is not None and e["jours"] <= HORIZON_JOURS:
            echeances.append(e)
            if s["prochaine_echeance"] is None or e["date"] < s["prochaine_echeance"]["date"]:
                s["prochaine_echeance"] = {"type": e["type"], "date": e["date"], "jours": e["jours"]}
            if e["type"] == "preavis":
                a_surveiller.append(_item("preavis", "haute" if e["jours"] <= 30 else "moyenne",
                                          f"Limite de préavis dans {e['jours']} jours",
                                          f"{c['reference']} : reconduction tacite le {_fr(e['date_fin'])}, à dénoncer ou renégocier "
                                          f"avant le {_fr(e['date'])}", f"#/contrats/{c['id']}", c["raison_sociale"], date=e["date"]))
            elif e["type"] == "fin":
                a_surveiller.append(_item("fin", "haute" if e["jours"] <= 90 else "moyenne", f"Fin de contrat dans {e['jours']} jours",
                                          f"{c['reference']} se termine le {_fr(e['date'])}, sans reconduction : à renouveler",
                                          f"#/contrats/{c['id']}", c["raison_sociale"], date=e["date"]))

    # Souscrit / mesuré : dépassements (à régulariser, piste de vente) et fortes sous-utilisations (risque de renégociation)
    recu = {r["client_id"] for r in con.execute("SELECT DISTINCT client_id FROM mesures WHERE jour >= ?",
                                                ((today - dt.timedelta(days=7)).isoformat(),))}
    liaison = con.execute("SELECT 1 FROM mesures LIMIT 1").fetchone() is not None
    for cid, s in sante.items():
        if not s["contrats_en_vigueur"]:
            if s["statut"] == "actif":
                a_surveiller.append(_item("client_sans_contrat", "info", "Client actif sans contrat en vigueur",
                                          "Aucun contrat en vigueur : à contractualiser, ou à passer inactif", f"#/clients/{cid}", s["client"]))
            continue
        for x in ecarts.ecarts(con, cid, 30, today)["ecarts"]:
            if x["etat"] == "depassement":
                s["depassements"] += 1
                a_surveiller.append(_item(
                    "depassement", "haute", f"Dépassement : {x['parametre']}",
                    f"{x['contrat']} : {_num(x['mesure_valeur'])} {x['unite']} mesurés pour {_num(x['souscrit'])} souscrits "
                    f"(+{_num(x['ecart_pct'])} %)", f"#/clients/{cid}", s["client"], ecart_pct=x["ecart_pct"]))
            elif x["ecart_pct"] is not None and Decimal(x["ecart_pct"]) <= SOUS_UTILISATION_PCT:
                a_surveiller.append(_item(
                    "sous_utilisation", "info", f"Sous-utilisation : {x['parametre']}",
                    f"{x['contrat']} : {_num(x['mesure_valeur'])} {x['unite']} mesurés pour {_num(x['souscrit'])} souscrits "
                    f"({_num(x['ecart_pct'])} %)", f"#/clients/{cid}", s["client"], ecart_pct=x["ecart_pct"]))
        if liaison and cid not in recu:
            a_surveiller.append(_item("sans_mesure", "info", "Aucune mesure de Bleuet depuis 7 jours",
                                      "Identifiant inconnu de Bleuet, client hors de la clé d'API, ou relève en échec", f"#/clients/{cid}",
                                      s["client"]))

    a_surveiller.sort(key=lambda x: (GRAVITES[x["gravite"]], x.get("date") or "9999", x["client"] or "", x["titre"]))
    echeances.sort(key=lambda e: e["date"])
    evolution = _evolution(contrats, today)
    rrm = sum(s["rrm_cents"] for s in sante.values())
    il_y_a_un_an = evolution[0]["rrm_cents"]
    par_service = sorted(({**g, "clients": len(g["clients"])} for g in services.values()), key=lambda g: (-g["rrm_cents"], g["code"]))
    par_client = sorted((s for s in sante.values() if s["contrats_en_vigueur"]), key=lambda s: (-s["rrm_cents"], s["client"]))
    return {
        "au": iso,
        "indicateurs": {
            "rrm_cents": rrm, "annuel_cents": rrm * 12,
            "rrm_il_y_a_12_mois_cents": il_y_a_un_an, "rrm_dans_6_mois_cents": evolution[-1]["rrm_cents"],
            "clients_sous_contrat": len(par_client), "clients_actifs": sum(1 for c in clients.values() if c["statut"] == "actif"),
            "contrats": statuts,
            "premier_client_part_pct": round(par_client[0]["rrm_cents"] * 100 / rrm) if rrm and par_client else None,
            "rrm_a_echeance_cents": sum(e["rrm_cents"] for e in echeances if e["type"] in ("fin", "preavis")),
        },
        "evolution": evolution, "par_client": par_client, "par_service": par_service,
        "clients": sorted(sante.values(), key=lambda s: s["client"].lower()),
        "echeances": echeances,
        "a_surveiller": a_surveiller[:MAX_A_SURVEILLER], "a_surveiller_total": len(a_surveiller),
        "mouvements": _mouvements(con, contrats),
    }


def _num(v: str | None) -> str:
    """« 1234.50 » → « 1 234,5 » (affichage dans un libellé)."""
    if v is None:
        return "—"
    d = Decimal(v)
    s = f"{d:,.2f}".rstrip("0").rstrip(".") if d != d.to_integral() else f"{d:,.0f}"
    return s.replace(",", "\u202f").replace(".", ",")


def _mouvements(con, contrats: list[dict], limit: int = 12) -> list[dict]:
    """Derniers mouvements du portefeuille : mises en vigueur (contrat ou avenant, avec la variation du récurrent) et
    résiliations."""
    out = []
    for c in contrats:
        prev = 0
        for v in c["versions"]:
            cur = int(v["totaux"].get("mensuel_cents") or 0)
            if v["vigueur_le"]:
                out.append({"type": "avenant" if v["origine"] == "avenant" else "contrat", "quand": float(v["vigueur_le"]),
                            "date_effet": v["date_debut"], "contrat_id": c["id"], "reference": c["reference"], "client": c["raison_sociale"],
                            "variation_cents": cur - prev, "par": v["vigueur_par"]})
            prev = cur
    for r in con.execute("SELECT c.id, c.reference, c.date_resiliation, c.resilie_le, c.resilie_par, cl.raison_sociale FROM contrats c "
                         "JOIN clients cl ON cl.id = c.client_id WHERE c.statut = 'resilie' AND c.resilie_le IS NOT NULL"):
        c = next((x for x in contrats if x["id"] == r["id"]), None)
        last = int(c["versions"][-1]["totaux"].get("mensuel_cents") or 0) if c and c["versions"] else 0
        out.append({"type": "resiliation", "quand": float(r["resilie_le"]), "date_effet": r["date_resiliation"], "contrat_id": r["id"],
                    "reference": r["reference"], "client": r["raison_sociale"], "variation_cents": -last, "par": r["resilie_par"]})
    out.sort(key=lambda m: -m["quand"])
    return out[:limit]


# ---------------------------------------------------------------- recherche globale
def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def recherche(con, q: str, perms: frozenset[str], limit: int = 8) -> dict:
    """Clients, contrats et offres dont un nom, une référence ou un code contient ``q`` ; selon les droits du compte."""
    q = " ".join(str(q).split())[:80]
    if len(q) < 2:
        return {"q": q, "resultats": []}
    p = _like(q)
    out = []
    if "clients.read" in perms:
        out += [{"type": "client", "titre": r["raison_sociale"], "detail": r["namespace"], "lien": f"#/clients/{r['id']}"}
                for r in con.execute("SELECT id, raison_sociale, namespace FROM clients WHERE raison_sociale LIKE ? ESCAPE '\\' "
                                     "OR namespace LIKE ? ESCAPE '\\' ORDER BY raison_sociale LIMIT ?", (p, p, limit))]
    if "contrats.read" in perms:
        out += [{"type": "contrat", "titre": r["reference"], "detail": r["raison_sociale"], "lien": f"#/contrats/{r['id']}"}
                for r in con.execute("SELECT c.id, c.reference, cl.raison_sociale FROM contrats c JOIN clients cl ON cl.id = c.client_id "
                                     "WHERE c.reference LIKE ? ESCAPE '\\' OR cl.raison_sociale LIKE ? ESCAPE '\\' ORDER BY c.reference LIMIT ?",
                                     (p, p, limit))]
    if "catalogue.read" in perms:
        out += [{"type": "offre", "titre": r["libelle"], "detail": r["code"], "lien": f"#/catalogue/{r['id']}"}
                for r in con.execute("SELECT id, libelle, code FROM offres WHERE libelle LIKE ? ESCAPE '\\' OR code LIKE ? ESCAPE '\\' "
                                     "ORDER BY libelle LIMIT ?", (p, p, limit))]
    return {"q": q, "resultats": out}
