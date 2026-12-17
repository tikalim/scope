"""Contrats : versions (contrat initial puis avenants), lignes souscrites, prix calculés, mise en vigueur, résiliation.

Règles :

- une version en vigueur ne se modifie jamais ; un avenant crée une nouvelle version (brouillon), copie de la version en
  vigueur, qui la remplace quand elle entre en vigueur ;
- un contrat a au plus un brouillon ;
- une ligne souscrit une version d'offre **publiée** ; une version retirée de la vente n'est admise que si la version en
  vigueur du contrat l'utilisait déjà (le client la garde) ;
- pas de double validation : un compte qui a le droit ``contrats.vigueur`` met lui-même la version en vigueur ; le journal
  d'audit garde qui l'a fait et quand.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time
from decimal import Decimal

from app.services import fields, pricing
from app.services.catalogue import CatalogueError, parse_date
from app.services.fields import FieldError

REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{1,49}$")
ETATS = {"brouillon": "Brouillon", "en_vigueur": "En vigueur", "remplacee": "Remplacée"}
STATUTS = {"brouillon": "En préparation", "en_vigueur": "En vigueur", "resilie": "Résilié", "echu": "Échu"}
MAX_LIGNES = 60
REMISE_RE = re.compile(r"^\d{1,3}(\.\d{1,2})?$")


def _today() -> str:
    return dt.date.today().isoformat()


def _row_version(r) -> dict:
    return {"id": r["id"], "contrat_id": r["contrat_id"], "numero": r["numero"], "etat": r["etat"], "date_debut": r["date_debut"],
            "date_fin": r["date_fin"], "reconduction": bool(r["reconduction"]), "preavis_mois": r["preavis_mois"],
            "lignes": json.loads(r["lignes"]), "totaux": json.loads(r["totaux"]), "differences": json.loads(r["differences"]),
            "origine": r["origine"], "note": r["note"], "saisi_par": r["saisi_par"], "saisi_le": r["saisi_le"], "maj_par": r["maj_par"],
            "maj_le": r["maj_le"], "vigueur_par": r["vigueur_par"], "vigueur_le": r["vigueur_le"]}


def statut_affiche(contrat: dict, en_vigueur: dict | None) -> str:
    """Statut lu : un contrat en vigueur dont la date de fin est passée, sans reconduction tacite, est échu."""
    if contrat["statut"] == "en_vigueur" and en_vigueur and en_vigueur["date_fin"] and not en_vigueur["reconduction"] \
            and en_vigueur["date_fin"] < _today():
        return "echu"
    return contrat["statut"]


def get_version(con, vid: int) -> dict:
    r = con.execute("SELECT * FROM contrat_versions WHERE id = ?", (vid,)).fetchone()
    if not r:
        raise CatalogueError("Version de contrat introuvable", 404)
    return _row_version(r)


def _current(con, cid: int, etat: str) -> dict | None:
    r = con.execute("SELECT * FROM contrat_versions WHERE contrat_id = ? AND etat = ? ORDER BY numero DESC LIMIT 1", (cid, etat)).fetchone()
    return _row_version(r) if r else None


def get(con, cid: int) -> dict:
    r = con.execute("SELECT c.*, cl.namespace, cl.raison_sociale FROM contrats c JOIN clients cl ON cl.id = c.client_id WHERE c.id = ?",
                    (cid,)).fetchone()
    if not r:
        raise CatalogueError("Contrat introuvable", 404)
    c = dict(r)
    c["versions"] = [_row_version(v) for v in con.execute("SELECT * FROM contrat_versions WHERE contrat_id = ? ORDER BY numero DESC", (cid,))]
    vig = next((v for v in c["versions"] if v["etat"] == "en_vigueur"), None)
    c["en_vigueur"] = vig
    c["brouillon"] = next((v for v in c["versions"] if v["etat"] == "brouillon"), None)
    c["statut_affiche"] = statut_affiche(c, vig)
    return c


def list_all(con, client_id: int | None = None) -> list[dict]:
    q = ("SELECT c.*, cl.namespace, cl.raison_sociale, v.totaux, v.date_debut, v.date_fin, v.reconduction, v.numero AS version_numero "
         "FROM contrats c JOIN clients cl ON cl.id = c.client_id "
         "LEFT JOIN contrat_versions v ON v.contrat_id = c.id AND v.etat = 'en_vigueur'")
    params: tuple = ()
    if client_id is not None:
        q += " WHERE c.client_id = ?"
        params = (client_id,)
    out = []
    for r in con.execute(q + " ORDER BY c.reference", params):
        d = {k: r[k] for k in ("id", "client_id", "reference", "statut", "namespace", "raison_sociale", "date_debut", "date_fin",
                                "version_numero", "date_resiliation")}
        d["totaux"] = json.loads(r["totaux"]) if r["totaux"] else None
        vig = {"date_fin": r["date_fin"], "reconduction": bool(r["reconduction"])} if r["totaux"] else None
        d["statut_affiche"] = statut_affiche(d, vig)
        out.append(d)
    return out


def create(con, user: str, data: dict) -> dict:
    ref = data.get("reference")
    if not isinstance(ref, str) or not REF_RE.fullmatch(ref):
        raise CatalogueError("Référence : 2 à 50 caractères (lettres, chiffres, . _ / -)")
    if not con.execute("SELECT 1 FROM clients WHERE id = ?", (data.get("client_id"),)).fetchone():
        raise CatalogueError("Client introuvable")
    if con.execute("SELECT 1 FROM contrats WHERE reference = ?", (ref,)).fetchone():
        raise CatalogueError("Cette référence existe déjà", 409)
    now = time.time()
    cid = con.execute("INSERT INTO contrats(client_id, reference, statut, cree_par, cree_le) VALUES (?,?, 'brouillon', ?, ?)",
                      (data["client_id"], ref, user, now)).lastrowid
    con.execute("INSERT INTO contrat_versions(contrat_id, numero, etat, saisi_par, saisi_le, origine) VALUES (?, 1, 'brouillon', ?, ?, 'saisie')",
                (cid, user, now))
    return get(con, cid)


def new_amendment(con, user: str, cid: int) -> dict:
    """Avenant : nouveau brouillon, copie de la version en vigueur (date d'effet à saisir)."""
    c = get(con, cid)
    if c["statut"] == "resilie":
        raise CatalogueError("Contrat résilié : pas d'avenant", 409)
    if c["brouillon"]:
        raise CatalogueError("Un brouillon existe déjà pour ce contrat", 409)
    vig = c["en_vigueur"]
    if not vig:
        raise CatalogueError("Aucune version en vigueur à modifier", 409)
    numero = max(v["numero"] for v in c["versions"]) + 1
    vid = con.execute("INSERT INTO contrat_versions(contrat_id, numero, etat, date_debut, date_fin, reconduction, preavis_mois, lignes, totaux, "
                      "origine, saisi_par, saisi_le) VALUES (?,?, 'brouillon', NULL, ?,?,?,?,?, 'avenant', ?, ?)",
                      (cid, numero, vig["date_fin"], int(vig["reconduction"]), vig["preavis_mois"], json.dumps(vig["lignes"], ensure_ascii=False),
                       json.dumps(vig["totaux"]), user, time.time())).lastrowid
    _write_line_rows(con, vid, vig["lignes"])
    return get_version(con, vid)


def _remise_bp(v) -> int:
    if v in (None, ""):
        return 0
    s = str(v).strip().replace(",", ".")
    if isinstance(v, bool) or not REMISE_RE.fullmatch(s) or Decimal(s) > 100:
        raise CatalogueError("Remise : pourcentage entre 0 et 100, deux décimales au plus")
    return int(Decimal(s) * 100)


def _offre_version(con, ovid) -> dict:
    if isinstance(ovid, bool) or not isinstance(ovid, int):
        raise CatalogueError("Ligne : version d'offre attendue")
    r = con.execute("SELECT v.*, o.kind, o.code, o.libelle, o.service_id FROM offre_versions v JOIN offres o ON o.id = v.offre_id "
                    "WHERE v.id = ?", (ovid,)).fetchone()
    if not r:
        raise CatalogueError("Ligne : version d'offre introuvable")
    return dict(r)


def build_lines(con, cid: int, raw_lines) -> tuple[list[dict], dict]:
    """Lignes validées et chiffrées, et totaux. Refuse toute version d'offre non souscriptible."""
    if not isinstance(raw_lines, list) or len(raw_lines) > MAX_LIGNES:
        raise CatalogueError(f"Lignes : liste de {MAX_LIGNES} au plus")
    vig = _current(con, cid, "en_vigueur")
    gardees = {ln["offre_version_id"] for ln in vig["lignes"]} if vig else set()
    out, prix = [], []
    for i, ln in enumerate(raw_lines, 1):
        if not isinstance(ln, dict) or set(ln) - {"offre_version_id", "params", "remise_pct"}:
            raise CatalogueError(f"Ligne {i} : objet {{offre_version_id, params, remise_pct}} attendu")
        ov = _offre_version(con, ln.get("offre_version_id"))
        if ov["etat"] == "brouillon" or (ov["etat"] == "retiree" and ov["id"] not in gardees):
            raise CatalogueError(f"Ligne {i} ({ov['code']} v{ov['numero']}) : version non souscriptible "
                                 f"({'brouillon' if ov['etat'] == 'brouillon' else 'retirée de la vente'})")
        champs, tarif = json.loads(ov["champs"]), json.loads(ov["tarif"])
        try:
            params = fields.validate_params(champs, ln.get("params"))
            remise = _remise_bp(ln.get("remise_pct"))
            p = pricing.price_line(tarif, champs, params, remise)
        except FieldError as e:
            raise CatalogueError(f"Ligne {i} ({ov['code']}) : {e}") from e
        prix.append(p)
        out.append({"rang": i, "offre_version_id": ov["id"], "offre_id": ov["offre_id"], "code": ov["code"], "kind": ov["kind"],
                    "libelle": ov["libelle"], "version": ov["numero"], "service_id": ov["service_id"], "params": params,
                    "remise_bp": remise, "prix": p})
    return out, pricing.totals(prix)


def problems(con, lignes: list[dict]) -> list[str]:
    """Incohérences qui interdisent la mise en vigueur (un brouillon peut les contenir)."""
    out = []
    services = {ln["offre_id"] for ln in lignes if ln["kind"] == "service"}
    if not services:
        out.append("Au moins un service socle est nécessaire")
    codes = [ln["code"] for ln in lignes]
    for c in sorted({c for c in codes if codes.count(c) > 1}):
        out.append(f"« {c} » souscrit deux fois")
    present = set(codes)
    for ln in lignes:
        if ln["kind"] == "option" and ln["service_id"] not in services:
            svc = con.execute("SELECT code FROM offres WHERE id = ?", (ln["service_id"],)).fetchone()
            out.append(f"Option « {ln['code']} » sans son service « {svc['code'] if svc else '?'} »")
        ov = con.execute("SELECT dependances, incompatibilites FROM offre_versions WHERE id = ?", (ln["offre_version_id"],)).fetchone()
        for d in json.loads(ov["dependances"]):
            if d not in present:
                out.append(f"« {ln['code']} » exige « {d} »")
        for x in json.loads(ov["incompatibilites"]):
            if x in present:
                out.append(f"« {ln['code']} » est incompatible avec « {x} »")
    return out


def _write_line_rows(con, vid: int, lignes: list[dict]) -> None:
    con.execute("DELETE FROM contrat_lignes WHERE version_id = ?", (vid,))
    for ln in lignes:
        con.execute("INSERT INTO contrat_lignes(version_id, rang, offre_version_id) VALUES (?,?,?)", (vid, ln["rang"], ln["offre_version_id"]))


def update_draft(con, user: str, vid: int, data: dict) -> dict:
    v = get_version(con, vid)
    if v["etat"] != "brouillon":
        raise CatalogueError("Seul un brouillon se modifie : créez un avenant", 409)
    debut = parse_date(data["date_debut"], "Date d'effet") if data.get("date_debut") else None
    fin = parse_date(data["date_fin"], "Date de fin") if data.get("date_fin") else None
    if debut and fin and fin < debut:
        raise CatalogueError("Date de fin antérieure à la date d'effet")
    preavis = data.get("preavis_mois", 3)
    if isinstance(preavis, bool) or not isinstance(preavis, int) or not 0 <= preavis <= 24:
        raise CatalogueError("Préavis : entre 0 et 24 mois")
    reconduction = data.get("reconduction", True)
    if not isinstance(reconduction, bool):
        raise CatalogueError("Reconduction tacite : oui ou non")
    try:
        note = fields._text(data.get("note"), "Note", 2000, required=False)
    except FieldError as e:
        raise CatalogueError(str(e)) from e
    lignes, totaux = build_lines(con, v["contrat_id"], data.get("lignes", []))
    con.execute("UPDATE contrat_versions SET date_debut = ?, date_fin = ?, reconduction = ?, preavis_mois = ?, note = ?, lignes = ?, totaux = ?, "
                "maj_par = ?, maj_le = ? WHERE id = ? AND etat = 'brouillon'",
                (debut, fin, int(reconduction), preavis, note, json.dumps(lignes, ensure_ascii=False), json.dumps(totaux), user, time.time(), vid))
    _write_line_rows(con, vid, lignes)
    out = get_version(con, vid)
    out["problemes"] = problems(con, lignes)
    return out


def differences(prev: dict | None, new: dict) -> list[str]:
    """Différences lisibles entre la version remplacée et la nouvelle."""
    if prev is None:
        return ["Contrat initial"]
    out = []
    for k, lib in (("date_fin", "Date de fin"), ("reconduction", "Reconduction tacite"), ("preavis_mois", "Préavis (mois)")):
        if prev[k] != new[k]:
            out.append(f"{lib} : {prev[k]} → {new[k]}")
    old = {ln["code"]: ln for ln in prev["lignes"]}
    cur = {ln["code"]: ln for ln in new["lignes"]}
    for code in sorted(set(cur) - set(old)):
        out.append(f"Ajout de « {code} » (v{cur[code]['version']})")
    for code in sorted(set(old) - set(cur)):
        out.append(f"Retrait de « {code} »")
    for code in sorted(set(old) & set(cur)):
        a, b = old[code], cur[code]
        if a["version"] != b["version"]:
            out.append(f"« {code} » : version {a['version']} → {b['version']}")
        for p in sorted(set(a["params"]) | set(b["params"])):
            if a["params"].get(p) != b["params"].get(p):
                out.append(f"« {code} », {p} : {a['params'].get(p)} → {b['params'].get(p)}")
        if a["remise_bp"] != b["remise_bp"]:
            out.append(f"« {code} », remise : {a['remise_bp'] / 100} % → {b['remise_bp'] / 100} %")
    for k, lib in (("mensuel_cents", "Récurrent mensuel"), ("ponctuel_cents", "Montants uniques")):
        if prev["totaux"].get(k) != new["totaux"].get(k):
            out.append(f"{lib} : {prev['totaux'].get(k, 0) / 100:.2f} € → {new['totaux'].get(k, 0) / 100:.2f} €")
    return out or ["Aucune différence de contenu"]


def put_in_force(con, user: str, vid: int) -> dict:
    v = get_version(con, vid)
    if v["etat"] != "brouillon":
        raise CatalogueError("Seul un brouillon entre en vigueur", 409)
    c = get(con, v["contrat_id"])
    if c["statut"] == "resilie":
        raise CatalogueError("Contrat résilié", 409)
    if not v["date_debut"]:
        raise CatalogueError("Date d'effet obligatoire")
    # Revalidation au moment de la mise en vigueur : une version d'offre a pu être retirée depuis la saisie
    lignes, totaux = build_lines(con, v["contrat_id"], [{"offre_version_id": ln["offre_version_id"], "params": ln["params"],
                                                         "remise_pct": f"{ln['remise_bp'] / 100:.2f}"} for ln in v["lignes"]])
    pb = problems(con, lignes)
    if pb:
        raise CatalogueError("Mise en vigueur impossible : " + " ; ".join(pb))
    prev = c["en_vigueur"]
    if prev and prev["date_debut"] and v["date_debut"] < prev["date_debut"]:
        raise CatalogueError(f"Date d'effet antérieure à celle de la version en vigueur ({prev['date_debut']})")
    new = {**v, "lignes": lignes, "totaux": totaux}
    diff = differences(prev, new)
    now = time.time()
    if prev:
        con.execute("UPDATE contrat_versions SET etat = 'remplacee' WHERE id = ? AND etat = 'en_vigueur'", (prev["id"],))
    n = con.execute("UPDATE contrat_versions SET etat = 'en_vigueur', lignes = ?, totaux = ?, differences = ?, vigueur_par = ?, vigueur_le = ? "
                    "WHERE id = ? AND etat = 'brouillon'",
                    (json.dumps(lignes, ensure_ascii=False), json.dumps(totaux), json.dumps(diff, ensure_ascii=False), user, now, vid)).rowcount
    if n != 1:
        raise CatalogueError("Version modifiée entre-temps : rechargez", 409)
    _write_line_rows(con, vid, lignes)
    con.execute("UPDATE contrats SET statut = 'en_vigueur' WHERE id = ?", (v["contrat_id"],))
    return get(con, v["contrat_id"])


def delete_draft(con, vid: int) -> dict:
    v = get_version(con, vid)
    if v["etat"] != "brouillon":
        raise CatalogueError("Seul un brouillon se supprime", 409)
    fichiers = [r["fichier"] for r in con.execute("SELECT fichier FROM contrat_documents WHERE version_id = ?", (vid,))]
    con.execute("DELETE FROM contrat_versions WHERE id = ?", (vid,))
    contrat_supprime = False
    if not con.execute("SELECT 1 FROM contrat_versions WHERE contrat_id = ?", (v["contrat_id"],)).fetchone():
        con.execute("DELETE FROM contrats WHERE id = ?", (v["contrat_id"],))
        contrat_supprime = True
    return {"contrat_supprime": contrat_supprime, "fichiers": fichiers}


def terminate(con, user: str, cid: int, data: dict) -> dict:
    c = get(con, cid)
    if c["statut"] != "en_vigueur":
        raise CatalogueError("Seul un contrat en vigueur se résilie", 409)
    date = parse_date(data.get("date"), "Date de résiliation")
    if c["en_vigueur"]["date_debut"] and date < c["en_vigueur"]["date_debut"]:
        raise CatalogueError("Date de résiliation antérieure à la date d'effet")
    try:
        motif = fields._text(data.get("motif"), "Motif", 500)
    except FieldError as e:
        raise CatalogueError(str(e)) from e
    if c["brouillon"]:
        raise CatalogueError("Un avenant est en préparation : supprimez-le d'abord", 409)
    con.execute("UPDATE contrats SET statut = 'resilie', date_resiliation = ?, motif_resiliation = ?, resilie_par = ?, resilie_le = ? "
                "WHERE id = ? AND statut = 'en_vigueur'", (date, motif, user, time.time(), cid))
    return get(con, cid)
