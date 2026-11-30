"""Clients : l'identifiant d'un client est son ``data_stream.namespace``, le même que dans Bleuet (id_client)."""
from __future__ import annotations

import re
import time

from app.services.catalogue import CatalogueError
from app.services.fields import FieldError, _text

# data_stream.namespace d'Elastic : minuscules, sans tiret ni caractères réservés, 100 octets au plus
NAMESPACE_RE = re.compile(r"^[a-z0-9][a-z0-9_.]{0,99}$")
STATUTS = {"actif": "Actif", "inactif": "Inactif"}


def _row(r) -> dict:
    return {k: r[k] for k in ("id", "namespace", "raison_sociale", "statut", "notes", "cree_par", "cree_le", "maj_par", "maj_le")}


def get(con, cid: int) -> dict:
    r = con.execute("SELECT * FROM clients WHERE id = ?", (cid,)).fetchone()
    if not r:
        raise CatalogueError("Client introuvable", 404)
    return _row(r)


def list_all(con) -> list[dict]:
    rows = con.execute("SELECT c.*, (SELECT COUNT(*) FROM contrats k WHERE k.client_id = c.id) AS nb_contrats, "
                       "(SELECT COUNT(*) FROM contrats k WHERE k.client_id = c.id AND k.statut = 'en_vigueur') AS nb_en_vigueur "
                       "FROM clients c ORDER BY c.raison_sociale")
    return [{**_row(r), "nb_contrats": r["nb_contrats"], "nb_en_vigueur": r["nb_en_vigueur"]} for r in rows]


def _fields(data: dict) -> tuple[str, str, str]:
    try:
        raison = _text(data.get("raison_sociale"), "Raison sociale", 200)
        notes = _text(data.get("notes"), "Notes", 4000, required=False)
    except FieldError as e:
        raise CatalogueError(str(e)) from e
    statut = data.get("statut", "actif")
    if statut not in STATUTS:
        raise CatalogueError("Statut : actif ou inactif")
    return raison, notes, statut


def create(con, user: str, data: dict) -> dict:
    ns = data.get("namespace")
    if not isinstance(ns, str) or not NAMESPACE_RE.fullmatch(ns):
        raise CatalogueError("Identifiant client : le data_stream.namespace de Bleuet (minuscules, chiffres, _ et ., sans tiret)")
    raison, notes, statut = _fields(data)
    if con.execute("SELECT 1 FROM clients WHERE namespace = ?", (ns,)).fetchone():
        raise CatalogueError("Un client porte déjà cet identifiant", 409)
    cid = con.execute("INSERT INTO clients(namespace, raison_sociale, statut, notes, cree_par, cree_le) VALUES (?,?,?,?,?,?)",
                      (ns, raison, statut, notes, user, time.time())).lastrowid
    return get(con, cid)


def update(con, user: str, cid: int, data: dict) -> dict:
    """Modifie la raison sociale, le statut et les notes. L'identifiant (namespace) ne change jamais : il relie le client
    aux mesures de Bleuet."""
    get(con, cid)
    if "namespace" in data:
        raise CatalogueError("L'identifiant client ne se modifie pas")
    raison, notes, statut = _fields(data)
    con.execute("UPDATE clients SET raison_sociale = ?, statut = ?, notes = ?, maj_par = ?, maj_le = ? WHERE id = ?",
                (raison, statut, notes, user, time.time(), cid))
    return get(con, cid)
