"""Catalogue : services socles, options, versions (brouillon → publiée → retirée), coûts prévisionnels, export et import.

Règles :

- une offre a au plus une version en brouillon ; seule celle-ci se modifie ;
- une version publiée est figée : changer un prix ou un paramètre, c'est publier une nouvelle version ;
- un contrat garde la version qu'il a souscrite ; un avenant le fait passer à une autre ;
- une version retirée ne se vend plus, mais reste valable pour les contrats qui l'ont souscrite.

Logique métier sans HTTP : les erreurs métier sont des ``CatalogueError`` (message destiné à l'utilisateur).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from decimal import Decimal

from app.services import fields, pricing
from app.services.fields import FieldError

ETATS = {"brouillon": "Brouillon", "publiee": "Publiée", "retiree": "Retirée de la vente"}
KINDS = {"service": "Service socle", "option": "Option"}
OFFRE_CODE_RE = re.compile(r"^[a-z][a-z0-9_-]{1,39}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Postes des hypothèses de coût de revient prévisionnel (valorisés en euros par le référentiel de coûts, lot 4)
POSTES = {
    "heure_analyste_n1": ("Heure analyste N1", "h"),
    "heure_analyste_n2": ("Heure analyste N2", "h"),
    "heure_analyste_n3": ("Heure analyste N3", "h"),
    "heure_astreinte": ("Heure d'astreinte", "h"),
    "go_ingere": ("Ingestion Elastic", "Go"),
    "go_stocke": ("Stockage Elastic", "Go·mois"),
    "licence_poste": ("Licence éditeur", "poste"),
    "autre": ("Autre coût (montant fixe)", "€"),
}
BASES = {"mois": "par mois", "unite": "par unité de quantité tarifée et par mois"}
MAX_COUTS = 20
MAX_LIENS = 30


class CatalogueError(ValueError):
    """Opération refusée sur le catalogue ; ``status`` : code HTTP conseillé."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def parse_date(v, what: str) -> str:
    if not isinstance(v, str) or not DATE_RE.fullmatch(v):
        raise CatalogueError(f"{what} : date AAAA-MM-JJ attendue")
    try:
        dt.date.fromisoformat(v)
    except ValueError as e:
        raise CatalogueError(f"{what} : date invalide") from e
    return v


def validate_couts(couts, champs: list[dict]) -> list[dict]:
    if couts is None:
        return []
    if not isinstance(couts, list) or len(couts) > MAX_COUTS:
        raise FieldError(f"Coûts prévisionnels : liste de {MAX_COUTS} hypothèses au plus")
    out = []
    for i, c in enumerate(couts, 1):
        if not isinstance(c, dict) or set(c) - {"poste", "quantite", "base", "montant_cents", "note"}:
            raise FieldError(f"Hypothèse de coût {i} : objet {{poste, quantite, base, montant_cents, note}} attendu")
        if c.get("poste") not in POSTES:
            raise FieldError(f"Hypothèse de coût {i} : poste inconnu")
        if c.get("base") not in BASES:
            raise FieldError(f"Hypothèse de coût {i} : base « mois » ou « unite » attendue")
        if c["base"] == "unite" and not fields.quantity_field(champs):
            raise FieldError(f"Hypothèse de coût {i} : une base par unité exige une quantité tarifée")
        q = fields.to_decimal(c.get("quantite"), f"Hypothèse de coût {i}, quantité")
        if q < 0:
            raise FieldError(f"Hypothèse de coût {i} : quantité positive attendue")
        item = {"poste": c["poste"], "quantite": fields.dec_str(q), "base": c["base"], "montant_cents": None,
                "note": fields._text(c.get("note"), f"Hypothèse de coût {i}, note", 120, required=False)}
        if c["poste"] == "autre":
            item["montant_cents"] = pricing._cents(c.get("montant_cents"), f"Hypothèse de coût {i}, montant")
        elif c.get("montant_cents") not in (None, ""):
            raise FieldError(f"Hypothèse de coût {i} : montant réservé au poste « autre »")
        out.append(item)
    return out


def _codes(v, what: str) -> list[str]:
    if v is None:
        return []
    if not isinstance(v, list) or len(v) > MAX_LIENS or not all(isinstance(x, str) and OFFRE_CODE_RE.fullmatch(x) for x in v):
        raise FieldError(f"{what} : liste de codes d'offres attendue ({MAX_LIENS} au plus)")
    return sorted(set(v))


def _row_version(r) -> dict:
    return {"id": r["id"], "offre_id": r["offre_id"], "numero": r["numero"], "etat": r["etat"], "date_effet": r["date_effet"],
            "champs": json.loads(r["champs"]), "tarif": json.loads(r["tarif"]), "cout_prevu": json.loads(r["cout_prevu"]),
            "dependances": json.loads(r["dependances"]), "incompatibilites": json.loads(r["incompatibilites"]), "note": r["note"],
            "cree_par": r["cree_par"], "cree_le": r["cree_le"], "maj_par": r["maj_par"], "maj_le": r["maj_le"],
            "publie_par": r["publie_par"], "publie_le": r["publie_le"], "retire_par": r["retire_par"], "retire_le": r["retire_le"]}


def _row_offre(r) -> dict:
    return {"id": r["id"], "kind": r["kind"], "code": r["code"], "service_id": r["service_id"], "libelle": r["libelle"],
            "description": r["description"], "cree_par": r["cree_par"], "cree_le": r["cree_le"], "maj_par": r["maj_par"],
            "maj_le": r["maj_le"]}


def get_offre(con, oid: int) -> dict:
    r = con.execute("SELECT * FROM offres WHERE id = ?", (oid,)).fetchone()
    if not r:
        raise CatalogueError("Offre introuvable", 404)
    return _row_offre(r)


def get_version(con, vid: int) -> dict:
    r = con.execute("SELECT * FROM offre_versions WHERE id = ?", (vid,)).fetchone()
    if not r:
        raise CatalogueError("Version introuvable", 404)
    return _row_version(r)


def versions_of(con, oid: int) -> list[dict]:
    return [_row_version(r) for r in con.execute("SELECT * FROM offre_versions WHERE offre_id = ? ORDER BY numero", (oid,))]


def list_offres(con) -> list[dict]:
    """Offres et résumé de leurs versions, services d'abord puis leurs options."""
    offres = [_row_offre(r) for r in con.execute("SELECT * FROM offres ORDER BY kind DESC, code")]
    vers: dict[int, list] = {}
    for r in con.execute("SELECT id, offre_id, numero, etat, date_effet FROM offre_versions ORDER BY offre_id, numero"):
        vers.setdefault(r["offre_id"], []).append({"id": r["id"], "numero": r["numero"], "etat": r["etat"], "date_effet": r["date_effet"]})
    usage = {r["offre_version_id"]: r["n"] for r in con.execute(
        "SELECT l.offre_version_id, COUNT(DISTINCT v.contrat_id) AS n FROM contrat_lignes l JOIN contrat_versions v ON v.id = l.version_id "
        "WHERE v.etat = 'en_vigueur' GROUP BY l.offre_version_id")}
    codes = {o["id"]: o["code"] for o in offres}
    for o in offres:
        o["versions"] = vers.get(o["id"], [])
        for v in o["versions"]:
            v["contrats"] = usage.get(v["id"], 0)
        o["service_code"] = codes.get(o["service_id"])
        pub = [v for v in o["versions"] if v["etat"] == "publiee"]
        o["en_vente"] = pub[-1] if pub else None
        o["brouillon"] = next((v for v in o["versions"] if v["etat"] == "brouillon"), None)
    return offres


def create_offre(con, user: str, data: dict) -> dict:
    kind, code = data.get("kind"), data.get("code")
    if kind not in KINDS:
        raise CatalogueError("Type d'offre : service ou option")
    if not isinstance(code, str) or not OFFRE_CODE_RE.fullmatch(code):
        raise CatalogueError("Code : minuscules, chiffres, - et _ (2 à 40 caractères, commence par une lettre)")
    service_id = None
    if kind == "option":
        svc = con.execute("SELECT id FROM offres WHERE id = ? AND kind = 'service'", (data.get("service_id"),)).fetchone()
        if not svc:
            raise CatalogueError("Une option se rattache à un service existant")
        service_id = svc["id"]
    elif data.get("service_id") is not None:
        raise CatalogueError("Un service socle ne se rattache à aucun service")
    if con.execute("SELECT 1 FROM offres WHERE code = ?", (code,)).fetchone():
        raise CatalogueError("Ce code est déjà utilisé", 409)
    try:
        libelle = fields._text(data.get("libelle"), "Libellé", 120)
        description = fields._text(data.get("description"), "Description", 4000, required=False)
    except FieldError as e:
        raise CatalogueError(str(e)) from e
    now = time.time()
    oid = con.execute("INSERT INTO offres(kind, code, service_id, libelle, description, cree_par, cree_le) VALUES (?,?,?,?,?,?,?)",
                      (kind, code, service_id, libelle, description, user, now)).lastrowid
    con.execute("INSERT INTO offre_versions(offre_id, numero, etat, cree_par, cree_le) VALUES (?, 1, 'brouillon', ?, ?)", (oid, user, now))
    return get_offre(con, oid)


def update_offre(con, user: str, oid: int, data: dict) -> dict:
    get_offre(con, oid)
    try:
        libelle = fields._text(data.get("libelle"), "Libellé", 120)
        description = fields._text(data.get("description"), "Description", 4000, required=False)
    except FieldError as e:
        raise CatalogueError(str(e)) from e
    con.execute("UPDATE offres SET libelle = ?, description = ?, maj_par = ?, maj_le = ? WHERE id = ?",
                (libelle, description, user, time.time(), oid))
    return get_offre(con, oid)


def new_version(con, user: str, oid: int) -> dict:
    """Nouveau brouillon, copie de la dernière version (publiée ou retirée)."""
    get_offre(con, oid)
    if con.execute("SELECT 1 FROM offre_versions WHERE offre_id = ? AND etat = 'brouillon'", (oid,)).fetchone():
        raise CatalogueError("Un brouillon existe déjà pour cette offre", 409)
    last = con.execute("SELECT * FROM offre_versions WHERE offre_id = ? ORDER BY numero DESC LIMIT 1", (oid,)).fetchone()
    numero = (last["numero"] if last else 0) + 1
    src = last or {"champs": "[]", "tarif": "{}", "cout_prevu": "[]", "dependances": "[]", "incompatibilites": "[]", "note": ""}
    vid = con.execute("INSERT INTO offre_versions(offre_id, numero, etat, champs, tarif, cout_prevu, dependances, incompatibilites, note, "
                      "cree_par, cree_le) VALUES (?,?, 'brouillon', ?,?,?,?,?,?,?,?)",
                      (oid, numero, src["champs"], src["tarif"], src["cout_prevu"], src["dependances"], src["incompatibilites"],
                       src["note"], user, time.time())).lastrowid
    return get_version(con, vid)


def _validate_content(data: dict, kind: str) -> dict:
    """Contenu d'une version validé ; le tarif peut rester vide dans un brouillon (exigé à la publication)."""
    try:
        champs = fields.validate_schema(data.get("champs", []))
        tarif = data.get("tarif") or {}
        tarif = pricing.validate_tarif(tarif, champs) if tarif else {}
        couts = validate_couts(data.get("cout_prevu", []), champs)
        deps = _codes(data.get("dependances"), "Dépendances")
        incs = _codes(data.get("incompatibilites"), "Incompatibilités")
        note = fields._text(data.get("note"), "Note", 2000, required=False)
    except FieldError as e:
        raise CatalogueError(str(e)) from e
    if kind == "service" and (deps or incs):
        raise CatalogueError("Dépendances et incompatibilités : réservées aux options")
    if set(deps) & set(incs):
        raise CatalogueError("Une offre ne peut pas être à la fois exigée et incompatible")
    return {"champs": champs, "tarif": tarif, "cout_prevu": couts, "dependances": deps, "incompatibilites": incs, "note": note}


def update_version(con, user: str, vid: int, data: dict) -> dict:
    v = get_version(con, vid)
    if v["etat"] != "brouillon":
        raise CatalogueError("Seul un brouillon se modifie : créez une nouvelle version", 409)
    offre = get_offre(con, v["offre_id"])
    c = _validate_content(data, offre["kind"])
    con.execute("UPDATE offre_versions SET champs = ?, tarif = ?, cout_prevu = ?, dependances = ?, incompatibilites = ?, note = ?, "
                "maj_par = ?, maj_le = ? WHERE id = ? AND etat = 'brouillon'",
                (json.dumps(c["champs"], ensure_ascii=False), json.dumps(c["tarif"]), json.dumps(c["cout_prevu"], ensure_ascii=False),
                 json.dumps(c["dependances"]), json.dumps(c["incompatibilites"]), c["note"], user, time.time(), vid))
    return get_version(con, vid)


def _check_links(con, offre: dict, v: dict) -> None:
    own = {offre["code"]}
    for what, codes in (("Dépendance", v["dependances"]), ("Incompatibilité", v["incompatibilites"])):
        for code in codes:
            if code in own:
                raise CatalogueError(f"{what} : une offre ne se cite pas elle-même")
            if not con.execute("SELECT 1 FROM offres WHERE code = ?", (code,)).fetchone():
                raise CatalogueError(f"{what} : offre « {code} » introuvable")


def publish(con, user: str, vid: int, date_effet) -> dict:
    v = get_version(con, vid)
    if v["etat"] != "brouillon":
        raise CatalogueError("Seul un brouillon se publie", 409)
    offre = get_offre(con, v["offre_id"])
    date_effet = parse_date(date_effet, "Date d'effet")
    if not v["tarif"]:
        raise CatalogueError("Tarif obligatoire pour publier")
    try:      # revalidation complète : le brouillon a pu être écrit par une version antérieure de SCOPE
        pricing.validate_tarif(v["tarif"], fields.validate_schema(v["champs"]))
    except FieldError as e:
        raise CatalogueError(str(e)) from e
    _check_links(con, offre, v)
    prev = con.execute("SELECT MAX(date_effet) AS d FROM offre_versions WHERE offre_id = ? AND etat <> 'brouillon'", (offre["id"],)).fetchone()
    if prev and prev["d"] and date_effet < prev["d"]:
        raise CatalogueError(f"Date d'effet antérieure à celle de la version précédente ({prev['d']})")
    con.execute("UPDATE offre_versions SET etat = 'publiee', date_effet = ?, publie_par = ?, publie_le = ? WHERE id = ? AND etat = 'brouillon'",
                (date_effet, user, time.time(), vid))
    return get_version(con, vid)


def retire(con, user: str, vid: int) -> dict:
    v = get_version(con, vid)
    if v["etat"] != "publiee":
        raise CatalogueError("Seule une version publiée se retire de la vente", 409)
    con.execute("UPDATE offre_versions SET etat = 'retiree', retire_par = ?, retire_le = ? WHERE id = ?", (user, time.time(), vid))
    return get_version(con, vid)


def delete_draft(con, vid: int) -> dict:
    """Supprime un brouillon ; une offre restée sans aucune version (jamais publiée) disparaît avec lui."""
    v = get_version(con, vid)
    if v["etat"] != "brouillon":
        raise CatalogueError("Seul un brouillon se supprime", 409)
    con.execute("DELETE FROM offre_versions WHERE id = ?", (vid,))
    offre_supprimee = False
    if not con.execute("SELECT 1 FROM offre_versions WHERE offre_id = ?", (v["offre_id"],)).fetchone():
        if con.execute("SELECT 1 FROM offres WHERE service_id = ?", (v["offre_id"],)).fetchone():
            raise CatalogueError("Ce service a des options : supprimez-les d'abord", 409)
        con.execute("DELETE FROM offres WHERE id = ?", (v["offre_id"],))
        offre_supprimee = True
    return {"offre_supprimee": offre_supprimee}


def contracts_using(con, vid: int) -> list[dict]:
    """Contrats dont la version en vigueur ou en brouillon utilise cette version d'offre."""
    rows = con.execute(
        "SELECT DISTINCT c.id, c.reference, cl.namespace, cl.raison_sociale, v.etat, v.numero FROM contrat_lignes l "
        "JOIN contrat_versions v ON v.id = l.version_id JOIN contrats c ON c.id = v.contrat_id JOIN clients cl ON cl.id = c.client_id "
        "WHERE l.offre_version_id = ? AND v.etat IN ('en_vigueur', 'brouillon') ORDER BY c.reference", (vid,))
    return [dict(r) for r in rows]


def sellable(con, keep: set[int] | frozenset[int] = frozenset()) -> list[dict]:
    """Versions publiées (en vente), avec leur offre : ce qu'un contrat peut souscrire ; plus les versions retirées que le
    contrat garde (``keep`` : versions de sa version en vigueur)."""
    rows = [r for r in con.execute("SELECT v.*, o.kind, o.code, o.libelle, o.service_id, o.description FROM offre_versions v JOIN offres o ON o.id = v.offre_id "
                                   "WHERE v.etat IN ('publiee', 'retiree') ORDER BY o.kind DESC, o.code, v.numero")
            if r["etat"] == "publiee" or r["id"] in keep]
    out = []
    for r in rows:
        v = _row_version(r)
        v.update(kind=r["kind"], code=r["code"], libelle=r["libelle"], service_id=r["service_id"], description=r["description"])
        out.append(v)
    return out


# ---------------------------------------------------------------- grille tarifaire
def _prix_texte(tarif: dict) -> str:
    def eur(c):
        return f"{Decimal(c) / 100:.2f} €".replace(".", ",")
    per = {"mensuel": " / mois", "annuel": " / an", None: ""}[tarif.get("periodicite")]
    if tarif["mode"] in ("forfait", "ponctuel"):
        return eur(tarif["prix_cents"]) + per
    if tarif["mode"] == "unitaire":
        return f"{eur(tarif['prix_cents'])} par unité{per}"
    parts = []
    for p in tarif["paliers"]:
        parts.append(f"{'au-delà' if p['jusqua'] is None else 'jusqu’à ' + p['jusqua']} : {eur(p['prix_cents'])}")
    return f"{MODES_COURTS[tarif['mode']]} ({'; '.join(parts)}) par unité{per}"


MODES_COURTS = {"paliers": "paliers", "tranches": "tranches"}


def grille(con, date: str) -> list[dict]:
    """Prix en vigueur à une date : pour chaque offre, la dernière version publiée dont la date d'effet est atteinte."""
    date = parse_date(date, "Date")
    rows = con.execute(
        "SELECT o.kind, o.code, o.libelle, s.code AS service_code, v.numero, v.date_effet, v.tarif, v.champs FROM offre_versions v "
        "JOIN offres o ON o.id = v.offre_id LEFT JOIN offres s ON s.id = o.service_id "
        "WHERE v.etat = 'publiee' AND v.date_effet <= ? ORDER BY o.code, v.numero", (date,))
    last: dict[str, dict] = {}
    for r in rows:
        last[r["code"]] = dict(r)
    out = []
    for code in sorted(last, key=lambda c: (last[c]["kind"] != "service", last[c]["service_code"] or c, c)):
        r = last[code]
        tarif = json.loads(r["tarif"])
        qf = fields.quantity_field(json.loads(r["champs"]))
        out.append({"type": KINDS[r["kind"]], "code": code, "libelle": r["libelle"], "service": r["service_code"] or "",
                    "version": r["numero"], "date_effet": r["date_effet"], "mode": pricing.MODES[tarif["mode"]],
                    "unite": (qf["unite"] or qf["libelle"]) if qf else "", "prix": _prix_texte(tarif)})
    return out


# ---------------------------------------------------------------- export / import
FORMAT = "scope-catalogue"
FORMAT_VERSION = 1
_CONTENT = ("champs", "tarif", "cout_prevu", "dependances", "incompatibilites", "note")


def export(con) -> dict:
    offres = []
    codes = {r["id"]: r["code"] for r in con.execute("SELECT id, code FROM offres")}
    for o in con.execute("SELECT * FROM offres ORDER BY kind DESC, code"):
        offres.append({"kind": o["kind"], "code": o["code"], "service_code": codes.get(o["service_id"]), "libelle": o["libelle"],
                       "description": o["description"],
                       "versions": [{"numero": v["numero"], "etat": v["etat"], "date_effet": v["date_effet"],
                                     **{k: v[k] for k in _CONTENT}} for v in versions_of(con, o["id"])]})
    return {"format": FORMAT, "format_version": FORMAT_VERSION,
            "exporte_le": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), "offres": offres}


MAX_IMPORT_OFFRES = 500
MAX_IMPORT_VERSIONS = 50


def _plan_import(con, data) -> dict:
    """Plan d'import (aucune écriture) : ajouts, brouillons remplacés, retraits, conflits. Toute version publiée ou
    retirée déjà présente doit être identique : sinon conflit, et l'import entier est refusé."""
    if not isinstance(data, dict) or data.get("format") != FORMAT or data.get("format_version") != FORMAT_VERSION:
        raise CatalogueError("Fichier non reconnu : export du catalogue SCOPE attendu")
    offres = data.get("offres")
    if not isinstance(offres, list) or len(offres) > MAX_IMPORT_OFFRES:
        raise CatalogueError(f"Liste d'offres attendue ({MAX_IMPORT_OFFRES} au plus)")
    plan = {"offres_nouvelles": [], "versions_nouvelles": [], "brouillons_remplaces": [], "retraits": [], "identiques": 0, "conflits": [],
            "_ops": []}
    seen: set[str] = set()
    links: list[tuple[str, str, list[str]]] = []
    ordered = sorted(offres, key=lambda o: 0 if isinstance(o, dict) and o.get("kind") == "service" else 1)
    known_services = {r["code"] for r in con.execute("SELECT code FROM offres WHERE kind = 'service'")}
    for o in ordered:
        if not isinstance(o, dict) or o.get("kind") not in KINDS or not isinstance(o.get("code"), str) or not OFFRE_CODE_RE.fullmatch(o["code"]):
            raise CatalogueError("Offre illisible dans le fichier")
        code = o["code"]
        if code in seen:
            raise CatalogueError(f"Offre « {code} » en double dans le fichier")
        seen.add(code)
        try:
            libelle = fields._text(o.get("libelle"), f"{code}, libellé", 120)
            description = fields._text(o.get("description"), f"{code}, description", 4000, required=False)
        except FieldError as e:
            raise CatalogueError(str(e)) from e
        if o["kind"] == "option" and o.get("service_code") not in known_services:
            raise CatalogueError(f"Option « {code} » : service « {o.get('service_code')} » absent")
        if o["kind"] == "service":
            known_services.add(code)
        existing = con.execute("SELECT * FROM offres WHERE code = ?", (code,)).fetchone()
        if existing and existing["kind"] != o["kind"]:
            plan["conflits"].append(f"{code} : type différent dans la base")
            continue
        if not existing:
            plan["offres_nouvelles"].append(code)
            plan["_ops"].append(("offre", {"kind": o["kind"], "code": code, "service_code": o.get("service_code"),
                                            "libelle": libelle, "description": description}))
        cur = {v["numero"]: v for v in versions_of(con, existing["id"])} if existing else {}
        versions = o.get("versions")
        if not isinstance(versions, list) or len(versions) > MAX_IMPORT_VERSIONS:
            raise CatalogueError(f"{code} : liste de versions attendue ({MAX_IMPORT_VERSIONS} au plus)")
        for v in sorted((x for x in versions if isinstance(x, dict)), key=lambda x: x.get("numero") if isinstance(x.get("numero"), int) else 0):
            n = v.get("numero")
            if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 10000 or v.get("etat") not in ETATS:
                raise CatalogueError(f"{code} : version illisible")
            content = _validate_content(v, o["kind"])
            links.append((f"{code} v{n}", code, content["dependances"] + content["incompatibilites"]))
            if v["etat"] != "brouillon":
                parse_date(v.get("date_effet"), f"{code} v{n}, date d'effet")
                if not content["tarif"]:
                    raise CatalogueError(f"{code} v{n} : version publiée sans tarif")
            label = f"{code} v{n}"
            old = cur.get(n)
            if old is None:
                plan["versions_nouvelles"].append(label)
                plan["_ops"].append(("version", code, n, v["etat"], v.get("date_effet"), content))
            elif old["etat"] == "brouillon":
                plan["brouillons_remplaces"].append(label)
                plan["_ops"].append(("remplace", old["id"], v["etat"], v.get("date_effet"), content))
            else:
                same = all(old[k] == content[k] for k in _CONTENT) and old["date_effet"] == v.get("date_effet")
                if not same:
                    plan["conflits"].append(f"{label} : version {ETATS[old['etat']].lower()} différente dans la base (jamais écrasée)")
                elif old["etat"] == "publiee" and v["etat"] == "retiree":
                    plan["retraits"].append(label)
                    plan["_ops"].append(("retrait", old["id"]))
                elif old["etat"] == "retiree" and v["etat"] == "publiee":
                    plan["conflits"].append(f"{label} : retirée de la vente dans la base, publiée dans le fichier")
                else:
                    plan["identiques"] += 1
        drafts = [v for v in versions if isinstance(v, dict) and v.get("etat") == "brouillon"]
        if len(drafts) > 1:
            raise CatalogueError(f"{code} : un seul brouillon par offre")
    known = seen | {r["code"] for r in con.execute("SELECT code FROM offres")}
    for label, code, cited in links:
        for c in cited:
            if c == code or c not in known:
                raise CatalogueError(f"{label} : offre citée « {c} » introuvable ou elle-même")
    return plan


def import_preview(con, data) -> dict:
    plan = _plan_import(con, data)
    plan.pop("_ops")
    return plan


def import_apply(con, user: str, data) -> dict:
    plan = _plan_import(con, data)
    if plan["conflits"]:
        raise CatalogueError("Import refusé : " + " ; ".join(plan["conflits"][:10]), 409)
    now = time.time()
    for op in plan.pop("_ops"):
        if op[0] == "offre":
            o = op[1]
            sid = con.execute("SELECT id FROM offres WHERE code = ?", (o["service_code"],)).fetchone() if o["kind"] == "option" else None
            con.execute("INSERT INTO offres(kind, code, service_id, libelle, description, cree_par, cree_le) VALUES (?,?,?,?,?,?,?)",
                        (o["kind"], o["code"], sid["id"] if sid else None, o["libelle"], o["description"], user, now))
        elif op[0] == "version":
            _, code, n, etat, date_effet, c = op
            oid = con.execute("SELECT id FROM offres WHERE code = ?", (code,)).fetchone()["id"]
            if etat == "brouillon" and con.execute("SELECT 1 FROM offre_versions WHERE offre_id = ? AND etat = 'brouillon'", (oid,)).fetchone():
                raise CatalogueError(f"{code} : un brouillon existe déjà dans la base", 409)
            con.execute("INSERT INTO offre_versions(offre_id, numero, etat, date_effet, champs, tarif, cout_prevu, dependances, "
                        "incompatibilites, note, cree_par, cree_le, publie_par, publie_le) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (oid, n, etat, None if etat == "brouillon" else date_effet, json.dumps(c["champs"], ensure_ascii=False),
                         json.dumps(c["tarif"]), json.dumps(c["cout_prevu"], ensure_ascii=False), json.dumps(c["dependances"]),
                         json.dumps(c["incompatibilites"]), c["note"], user, now,
                         None if etat == "brouillon" else user, None if etat == "brouillon" else now))
        elif op[0] == "remplace":
            _, vid, etat, date_effet, c = op
            con.execute("UPDATE offre_versions SET etat = ?, date_effet = ?, champs = ?, tarif = ?, cout_prevu = ?, dependances = ?, "
                        "incompatibilites = ?, note = ?, maj_par = ?, maj_le = ? WHERE id = ? AND etat = 'brouillon'",
                        (etat, None if etat == "brouillon" else date_effet, json.dumps(c["champs"], ensure_ascii=False),
                         json.dumps(c["tarif"]), json.dumps(c["cout_prevu"], ensure_ascii=False), json.dumps(c["dependances"]),
                         json.dumps(c["incompatibilites"]), c["note"], user, now, vid))
        elif op[0] == "retrait":
            con.execute("UPDATE offre_versions SET etat = 'retiree', retire_par = ?, retire_le = ? WHERE id = ? AND etat = 'publiee'",
                        (user, now, op[1]))
    return plan
