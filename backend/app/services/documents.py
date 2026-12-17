"""Documents des contrats : contrats signés, avenants signés, annexes (PDF), rattachés à une version de contrat.

Stockage (décision du 17/12/2026 : volume chiffré) :

- chaque fichier est chiffré côté application en AES-256-GCM avec une clé propre (clé de document) ; la clé de document
  est elle-même chiffrée par la clé maître (``box()``, AAD ``doc:<id>``) et gardée en base (``contrat_documents.cle_enc``,
  déclarée dans ``crypto.SECRET_COLUMNS``) ;
- le fichier chiffré est rangé sous un nom aléatoire dans ``<SCOPE_DATA_DIR>/documents/`` ; l'AAD du fichier est ce nom :
  un fichier échangé avec un autre ne se déchiffre pas ;
- l'empreinte SHA-256 du PDF en clair est gardée et revérifiée à chaque téléchargement ;
- supprimer la ligne en base détruit la clé de document : le fichier devient illisible même s'il reste sur le disque.

Ajout seul : un document d'une version en vigueur ou remplacée ne se supprime pas ; il peut être **écarté** (dépôt par
erreur) avec un motif, et reste conservé. Seuls les documents d'un brouillon se suppriment.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import os
import re
import secrets
import time
import unicodedata
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings
from app.core.crypto import DecryptError, box
from app.services import fields
from app.services.catalogue import CatalogueError, parse_date
from app.services.fields import FieldError

NATURES = {"contrat_signe": "Contrat signé", "avenant_signe": "Avenant signé", "annexe": "Annexe", "autre": "Autre pièce"}
MAX_TAILLE = 20 * 1024 * 1024          # 20 Mo par fichier
MAX_PAR_VERSION = 30
MAGIC = b"SCD1"                        # en-tête des fichiers chiffrés de SCOPE
FICHIER_RE = re.compile(r"^[0-9a-f]{32}\.scd$")


class DocumentError(CatalogueError):
    """Dépôt ou lecture refusés."""


def store_dir() -> Path:
    d = settings.data_dir / "documents"
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    return d


def _path(fichier: str) -> Path:
    if not FICHIER_RE.fullmatch(fichier):        # nom produit par SCOPE seulement : aucune traversée possible
        raise DocumentError("Nom de fichier de stockage invalide", 500)
    return store_dir() / fichier


def clean_name(nom: str | None) -> str:
    """Nom affiché : sans chemin, sans caractère de contrôle, 120 caractères au plus, terminé par .pdf."""
    nom = unicodedata.normalize("NFC", (nom or "").replace("\\", "/").rsplit("/", 1)[-1])
    nom = "".join(c for c in nom if unicodedata.category(c)[0] != "C" and c not in '"<>|*?:').strip(" .")
    if not nom:
        nom = "document"
    if not nom.lower().endswith(".pdf"):
        nom += ".pdf"
    if len(nom) > 120:
        nom = nom[:116].rstrip(" .") + ".pdf"
    return nom


def check_pdf(data: bytes) -> None:
    """Contrôle de forme : PDF seulement (signature en tête, marqueur de fin), taille bornée. Le contenu n'est jamais
    interprété par SCOPE ; il est servi en téléchargement, jamais affiché dans la page."""
    if not data:
        raise DocumentError("Fichier vide")
    if len(data) > MAX_TAILLE:
        raise DocumentError(f"Fichier trop volumineux ({MAX_TAILLE // (1024 * 1024)} Mo au plus)", 413)
    if not data[:1024].lstrip(b"\xef\xbb\xbf\r\n\t ").startswith(b"%PDF-"):
        raise DocumentError("Seuls les fichiers PDF sont acceptés")
    if b"%%EOF" not in data[-2048:]:
        raise DocumentError("PDF incomplet (marqueur de fin absent) : fichier tronqué ?")


def encrypt_to_disk(data: bytes) -> tuple[str, str]:
    """Chiffre ``data`` avec une clé de document neuve et l'écrit (écriture atomique). Renvoie (fichier, clé en base64)."""
    fichier = secrets.token_hex(16) + ".scd"
    key = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(12)
    blob = MAGIC + nonce + AESGCM(key).encrypt(nonce, data, fichier.encode())
    p = _path(fichier)
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return fichier, base64.b64encode(key).decode()


def remove_files(fichiers: list[str]) -> None:
    """Efface des fichiers (après validation de la transaction). Un échec laisse un fichier sans clé, donc illisible."""
    for f in fichiers:
        with contextlib.suppress(OSError):
            _path(f).unlink(missing_ok=True)


def _row(r) -> dict:
    return {"id": r["id"], "contrat_id": r["contrat_id"], "version_id": r["version_id"], "nature": r["nature"], "nom": r["nom"],
            "taille": r["taille"], "sha256": r["sha256"], "date_signature": r["date_signature"], "note": r["note"],
            "depose_par": r["depose_par"], "depose_le": r["depose_le"], "ecarte": r["ecarte_le"] is not None,
            "ecarte_par": r["ecarte_par"], "ecarte_le": r["ecarte_le"], "motif_ecart": r["motif_ecart"]}


def list_for(con, cid: int) -> list[dict]:
    return [_row(r) for r in con.execute(
        "SELECT d.*, v.numero FROM contrat_documents d JOIN contrat_versions v ON v.id = d.version_id WHERE d.contrat_id = ? "
        "ORDER BY v.numero DESC, d.id", (cid,))]


def get(con, did: int) -> dict:
    r = con.execute("SELECT * FROM contrat_documents WHERE id = ?", (did,)).fetchone()
    if not r:
        raise DocumentError("Document introuvable", 404)
    return {**_row(r), "fichier": r["fichier"], "cle_enc": r["cle_enc"]}


def validate_meta(con, vid: int, meta: dict) -> dict:
    """Valide les métadonnées d'un dépôt (avant toute écriture). Renvoie la version et les champs nettoyés."""
    v = con.execute("SELECT id, contrat_id, numero, etat, origine FROM contrat_versions WHERE id = ?", (vid,)).fetchone()
    if not v:
        raise DocumentError("Version de contrat introuvable", 404)
    c = con.execute("SELECT statut FROM contrats WHERE id = ?", (v["contrat_id"],)).fetchone()
    nature = meta.get("nature")
    if nature not in NATURES:
        raise DocumentError("Nature : " + ", ".join(NATURES))
    if nature == "contrat_signe" and v["origine"] == "avenant":
        raise DocumentError("Version issue d'un avenant : nature « Avenant signé » attendue")
    if nature == "avenant_signe" and v["origine"] != "avenant":
        raise DocumentError("Contrat initial : nature « Contrat signé » attendue")
    if c["statut"] == "resilie" and nature in ("contrat_signe", "avenant_signe"):
        raise DocumentError("Contrat résilié : seules les annexes et autres pièces se déposent encore", 409)
    n = con.execute("SELECT COUNT(*) AS n FROM contrat_documents WHERE version_id = ?", (vid,)).fetchone()["n"]
    if n >= MAX_PAR_VERSION:
        raise DocumentError(f"{MAX_PAR_VERSION} documents au plus par version", 409)
    date_sig = parse_date(meta["date_signature"], "Date de signature") if meta.get("date_signature") else None
    if date_sig and date_sig > time.strftime("%Y-%m-%d"):
        raise DocumentError("Date de signature dans le futur")
    try:
        note = fields._text(meta.get("note"), "Note", 500, required=False)
    except FieldError as e:
        raise DocumentError(str(e)) from e
    return {"version": dict(v), "nature": nature, "date_signature": date_sig, "note": note, "nom": clean_name(meta.get("nom"))}


def insert(con, user: str, ok: dict, data: bytes, fichier: str, key_b64: str) -> dict:
    v = ok["version"]
    did = con.execute("INSERT INTO contrat_documents(contrat_id, version_id, nature, nom, taille, sha256, fichier, cle_enc, date_signature, "
                      "note, depose_par, depose_le) VALUES (?,?,?,?,?,?,?, '', ?,?,?,?)",
                      (v["contrat_id"], v["id"], ok["nature"], ok["nom"], len(data), hashlib.sha256(data).hexdigest(), fichier,
                       ok["date_signature"], ok["note"], user, time.time())).lastrowid
    con.execute("UPDATE contrat_documents SET cle_enc = ? WHERE id = ?", (box().encrypt(key_b64, f"doc:{did}"), did))
    return get_public(con, did)


def get_public(con, did: int) -> dict:
    d = get(con, did)
    d.pop("fichier")
    d.pop("cle_enc")
    return d


def read(con, did: int) -> tuple[dict, bytes]:
    """Déchiffre un document et vérifie son empreinte."""
    d = get(con, did)
    try:
        key = base64.b64decode(box().decrypt(d["cle_enc"], f"doc:{did}"))
        blob = _path(d["fichier"]).read_bytes()
    except DecryptError as e:
        raise DocumentError("Clé du document illisible (clé maître changée ?)", 500) from e
    except FileNotFoundError as e:
        raise DocumentError("Fichier absent du stockage : restaurer la sauvegarde du volume", 500) from e
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 12 + 16:
        raise DocumentError("Fichier de stockage illisible", 500)
    try:
        data = AESGCM(key).decrypt(blob[4:16], blob[16:], d["fichier"].encode())
    except InvalidTag as e:
        raise DocumentError("Fichier altéré : le déchiffrement authentifié a échoué", 500) from e
    if hashlib.sha256(data).hexdigest() != d["sha256"]:
        raise DocumentError("Empreinte SHA-256 différente de celle du dépôt", 500)
    return d, data


def discard(con, user: str, did: int, motif) -> dict:
    """Écarte un document déposé par erreur (il reste conservé et téléchargeable)."""
    d = get(con, did)
    if d["ecarte"]:
        raise DocumentError("Document déjà écarté", 409)
    try:
        motif = fields._text(motif, "Motif", 500)
    except FieldError as e:
        raise DocumentError(str(e)) from e
    con.execute("UPDATE contrat_documents SET ecarte_par = ?, ecarte_le = ?, motif_ecart = ? WHERE id = ? AND ecarte_le IS NULL",
                (user, time.time(), motif, did))
    return get_public(con, did)


def delete(con, did: int) -> str:
    """Supprime un document d'un brouillon ; renvoie le fichier à effacer après validation."""
    d = get(con, did)
    etat = con.execute("SELECT etat FROM contrat_versions WHERE id = ?", (d["version_id"],)).fetchone()["etat"]
    if etat != "brouillon":
        raise DocumentError("Document d'une version en vigueur ou remplacée : il s'écarte, il ne se supprime pas", 409)
    con.execute("DELETE FROM contrat_documents WHERE id = ?", (did,))
    return d["fichier"]


def files_of_version(con, vid: int) -> list[str]:
    return [r["fichier"] for r in con.execute("SELECT fichier FROM contrat_documents WHERE version_id = ?", (vid,))]


def has_signed(con, vid: int) -> bool:
    return con.execute("SELECT 1 FROM contrat_documents WHERE version_id = ? AND nature IN ('contrat_signe', 'avenant_signe') "
                       "AND ecarte_le IS NULL", (vid,)).fetchone() is not None
