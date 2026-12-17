"""Assistant d'intégration d'un client : fiche client, contrat initial, lignes et conditions, en une seule opération.

L'assistant ne remplit que le **contrat** (décision du cadrage : le raccordement technique reste dans Bleuet). Tout est
écrit dans la même transaction : une erreur (``CatalogueError``) à n'importe quelle étape n'écrit rien, il ne reste donc
jamais de client sans contrat ni de contrat vide. ``apercu`` valide et chiffre sans rien écrire.
"""
from __future__ import annotations

import datetime as dt
import re

from app.services import clients, contrats
from app.services.catalogue import CatalogueError, parse_date
from app.services.fields import FieldError, _text

ETAPES = ("client", "services", "conditions")
SUITE_RE = re.compile(r"^CT-(\d{4})-(\d{1,6})$")


def reference_suggeree(con, today: dt.date | None = None) -> str:
    """Prochaine référence libre de la forme CT-<année>-<nnn> (simple proposition, modifiable)."""
    year = (today or dt.date.today()).year
    n = 0
    for r in con.execute("SELECT reference FROM contrats WHERE reference LIKE ?", (f"CT-{year}-%",)):
        m = SUITE_RE.fullmatch(r["reference"])
        if m:
            n = max(n, int(m.group(2)))
    return f"CT-{year}-{n + 1:03d}"


def _client(con, data: dict) -> dict:
    """Client existant (``client_id``) ou nouveau (``namespace``, ``raison_sociale``) : validé, sans écriture."""
    if data.get("client_id") is not None:
        c = clients.get(con, data["client_id"])
        return {"id": c["id"], "namespace": c["namespace"], "raison_sociale": c["raison_sociale"], "nouveau": False}
    ns = data.get("namespace")
    if not isinstance(ns, str) or not clients.NAMESPACE_RE.fullmatch(ns):
        raise CatalogueError("Identifiant client : le data_stream.namespace de Bleuet (minuscules, chiffres, _ et ., sans tiret)")
    try:
        raison = _text(data.get("raison_sociale"), "Raison sociale", 200)
    except FieldError as e:
        raise CatalogueError(str(e)) from e
    if con.execute("SELECT 1 FROM clients WHERE namespace = ?", (ns,)).fetchone():
        raise CatalogueError("Un client porte déjà cet identifiant : choisissez « Client existant »", 409)
    return {"id": None, "namespace": ns, "raison_sociale": raison, "nouveau": True}


def _reference(con, ref) -> str:
    if not isinstance(ref, str) or not contrats.REF_RE.fullmatch(ref):
        raise CatalogueError("Référence du contrat : 2 à 50 caractères (lettres, chiffres, . _ / -)")
    if con.execute("SELECT 1 FROM contrats WHERE reference = ?", (ref,)).fetchone():
        raise CatalogueError("Cette référence de contrat existe déjà", 409)
    return ref


def _conditions(data: dict) -> dict:
    debut = parse_date(data.get("date_debut"), "Date d'effet")
    fin = parse_date(data["date_fin"], "Date de fin") if data.get("date_fin") else None
    if fin and fin < debut:
        raise CatalogueError("Date de fin antérieure à la date d'effet")
    preavis = data.get("preavis_mois", 3)
    if isinstance(preavis, bool) or not isinstance(preavis, int) or not 0 <= preavis <= 24:
        raise CatalogueError("Préavis : entre 0 et 24 mois")
    return {"date_debut": debut, "date_fin": fin, "reconduction": bool(data.get("reconduction", True)), "preavis_mois": preavis,
            "note": data.get("note") or ""}


def apercu(con, data: dict, jusqua: str = "conditions") -> dict:
    """Valide les étapes jusqu'à ``jusqua`` et chiffre les lignes, sans rien écrire."""
    if jusqua not in ETAPES:
        raise CatalogueError("Étape : " + ", ".join(ETAPES))
    out: dict = {"client": _client(con, data), "reference": _reference(con, data.get("reference"))}
    if jusqua == "client":
        return out
    lignes, totaux = contrats.build_lines(con, 0, data.get("lignes", []))
    out |= {"lignes": lignes, "totaux": totaux, "problemes": contrats.problems(con, lignes)}
    if jusqua == "services":
        if not lignes:
            raise CatalogueError("Choisissez au moins un service")
        return out
    out["conditions"] = _conditions(data)
    return out


def creer(con, user: str, data: dict, vigueur: bool = False) -> dict:
    """Crée le client (s'il est nouveau), le contrat et sa première version ; la met en vigueur si demandé."""
    a = apercu(con, data)                     # tout est validé avant la première écriture
    if not a["lignes"]:
        raise CatalogueError("Choisissez au moins un service")
    if vigueur and a["problemes"]:
        raise CatalogueError("Mise en vigueur impossible : " + " ; ".join(a["problemes"]))
    cid = a["client"]["id"]
    if cid is None:
        cid = clients.create(con, user, {"namespace": a["client"]["namespace"], "raison_sociale": a["client"]["raison_sociale"],
                                         "notes": data.get("notes_client") or ""})["id"]
    c = contrats.create(con, user, {"client_id": cid, "reference": a["reference"]})
    vid = c["brouillon"]["id"]
    contrats.update_draft(con, user, vid, {**a["conditions"], "lignes": data.get("lignes", [])})
    if vigueur:
        contrats.put_in_force(con, user, vid)
    return {"contrat": contrats.get(con, c["id"]), "version_id": vid, "client_id": cid, "client_cree": a["client"]["nouveau"]}
