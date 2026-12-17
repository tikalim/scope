"""Administration : comptes locaux, journal d'audit, référentiels de l'interface (types, modes, mesures, rôles)."""
from __future__ import annotations

import json
import time

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.core import rbac
from app.core.audit import audit
from app.core.db import connect, integrity_errors
from app.core.security import USERNAME_RE, client_ip, hash_password, need, temp_password
from app.services import bleuet, catalogue, contrats, documents, fields, pdf, pricing

router = APIRouter(tags=["administration"])


class NewUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=64)
    role: str


class EditUser(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str
    active: bool


def _user(r) -> dict:
    return {"id": r["id"], "username": r["username"], "role": r["role"], "active": bool(r["active"]), "mfa_enabled": bool(r["mfa_enabled"]),
            "must_change_pw": bool(r["must_change_pw"]), "locked": r["locked_until"] > time.time(), "created_at": r["created_at"],
            "created_by": r["created_by"], "last_login": r["last_login"]}


@router.get("/api/admin/users")
def users_list(s: dict = need("users.admin")):
    """Comptes locaux (jamais de secret)."""
    with connect() as con:
        return {"users": [_user(r) for r in con.execute("SELECT * FROM users ORDER BY username")]}


@router.post("/api/admin/users")
def users_create(body: NewUser, request: Request, s: dict = need("users.admin")):
    """Crée un compte ; le mot de passe temporaire n'est montré qu'une fois et doit être changé à la première connexion."""
    username = body.username.strip().lower()
    if not USERNAME_RE.fullmatch(username):
        raise HTTPException(422, "Identifiant : 3 à 64 caractères parmi a-z, 0-9, . _ -")
    if body.role not in rbac.ROLES:
        raise HTTPException(422, "Rôle inconnu")
    pw = temp_password()
    with connect() as con:
        if con.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            raise HTTPException(409, "Cet identifiant existe déjà")
        try:
            uid = con.execute("INSERT INTO users(username, pw_hash, role, created_at, created_by) VALUES (?,?,?,?,?)",
                              (username, hash_password(pw), body.role, time.time(), s["username"])).lastrowid
        except integrity_errors() as e:
            raise HTTPException(409, "Cet identifiant existe déjà") from e
        audit(con, s["username"], client_ip(request), "users.create", target=username, role=body.role)
        u = _user(con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())
    return {"user": u, "temp_password": pw}


@router.put("/api/admin/users/{uid}")
def users_edit(uid: int, body: EditUser, request: Request, s: dict = need("users.admin")):
    """Change le rôle ou désactive un compte (jamais le sien : pas de verrouillage de l'administration)."""
    if body.role not in rbac.ROLES:
        raise HTTPException(422, "Rôle inconnu")
    if uid == s["user_id"]:
        raise HTTPException(409, "Modifiez votre propre compte depuis un autre compte administrateur")
    with connect() as con:
        u = con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if not u:
            raise HTTPException(404, "Compte introuvable")
        con.execute("UPDATE users SET role = ?, active = ? WHERE id = ?", (body.role, int(body.active), uid))
        if not body.active or body.role != u["role"]:
            con.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
        audit(con, s["username"], client_ip(request), "users.edit", target=u["username"], role=body.role, active=body.active)
        return {"user": _user(con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone())}


@router.post("/api/admin/users/{uid}/reset")
def users_reset(uid: int, request: Request, s: dict = need("users.admin")):
    """Réinitialise mot de passe et MFA d'un compte (nouveau mot de passe temporaire, sessions fermées, verrou levé)."""
    if uid == s["user_id"]:
        raise HTTPException(409, "Réinitialisez votre propre compte depuis un autre compte administrateur")
    pw = temp_password()
    with connect() as con:
        u = con.execute("SELECT username FROM users WHERE id = ?", (uid,)).fetchone()
        if not u:
            raise HTTPException(404, "Compte introuvable")
        con.execute("UPDATE users SET pw_hash = ?, must_change_pw = 1, mfa_enabled = 0, totp_secret = NULL, last_totp_step = 0, failed = 0, "
                    "locked_until = 0 WHERE id = ?", (hash_password(pw), uid))
        con.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
        audit(con, s["username"], client_ip(request), "users.reset", target=u["username"])
    return {"temp_password": pw}


@router.get("/api/audit")
def audit_list(q: str = Query("", max_length=100), limit: int = Query(100, ge=1, le=500), before: int | None = Query(None, ge=1),
               s: dict = need("audit.read")):
    """Journal d'audit, du plus récent au plus ancien ; filtre sur l'action ou le compte ; pagination par identifiant."""
    sql, params = "SELECT * FROM audit WHERE 1 = 1", []
    if q:
        sql += " AND (action LIKE ? OR username LIKE ?)"
        like = "%" + q.replace("\\", "").replace("%", "").replace("_", "") + "%"
        params += [like, like]
    if before:
        sql += " AND id < ?"
        params.append(before)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with connect() as con:
        rows = [{**dict(r), "detail": json.loads(r["detail"] or "{}")} for r in con.execute(sql, tuple(params))]
    return {"items": rows}


@router.get("/api/meta")
def meta(s: dict = need(None)):
    """Référentiels de l'interface : types de champs, mesures de Bleuet, modes de tarification, postes de coût, rôles."""
    return {"types": fields.TYPES, "mesures": {k: {"libelle": v[0], "unite": v[1]} for k, v in fields.MESURES.items()},
            "modes": pricing.MODES, "periodicites": pricing.PERIODICITES,
            "postes": {k: {"libelle": v[0], "unite": v[1]} for k, v in catalogue.POSTES.items()}, "bases": catalogue.BASES,
            "etats_offre": catalogue.ETATS, "kinds": catalogue.KINDS, "etats_contrat": contrats.ETATS, "statuts_contrat": contrats.STATUTS,
            "natures_document": documents.NATURES, "document_max_mo": documents.MAX_TAILLE // (1024 * 1024),
            "roles": {k: {"libelle": v["libelle"], "perms": sorted(v["perms"])} for k, v in rbac.ROLES.items()}, "perms": rbac.PERMS}


# ---------------------------------------------------------------- liaison avec Bleuet (lot 3)
class BleuetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(max_length=300)
    key: str = Field("", max_length=80)
    ca_pem: str = Field("", max_length=20000)
    actif: bool = True


@router.get("/api/admin/bleuet")
def bleuet_get(s: dict = need("users.admin")):
    """Réglages de la liaison avec Bleuet (adresse, présence de la clé et son préfixe public, AC) et état de la relève."""
    with connect() as con:
        return bleuet.settings_view(con)


@router.put("/api/admin/bleuet")
def bleuet_put(body: BleuetIn, request: Request, s: dict = need("users.admin")):
    """Enregistre la liaison. Clé vide : conservée, sauf changement d'adresse ou d'AC (ressaisie exigée)."""
    with connect() as con:
        try:
            v = bleuet.save_settings(con, body.model_dump())
        except bleuet.BleuetError as e:
            raise HTTPException(400, str(e)) from e
        audit(con, s["username"], client_ip(request), "bleuet.settings", url=v["url"], cle=v["cle_prefixe"], actif=v["actif"])
        return v


@router.post("/api/admin/bleuet/releve")
def bleuet_releve(request: Request, jours: int = Query(7, ge=1, le=93), s: dict = need("users.admin")):
    """Relève tout de suite les mesures des ``jours`` derniers jours clos chez Bleuet (sinon : une fois par jour)."""
    etat = bleuet.sync(jours)
    with connect() as con:
        audit(con, s["username"], client_ip(request), "bleuet.releve", "ok" if not etat.get("erreur") else "failure",
              jours=jours, erreur=etat.get("erreur"), clients=etat.get("clients"))
    return {"etat": etat}


# ---------------------------------------------------------------- émetteur des documents PDF
class EmetteurIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    raison_sociale: str = Field(max_length=200)
    adresse: str = Field("", max_length=600)
    mentions: str = Field("", max_length=600)


@router.get("/api/admin/documents")
def documents_get(s: dict = need("users.admin")):
    """Émetteur des PDF générés (raison sociale, adresse, mentions de pied de page)."""
    with connect() as con:
        return {"emetteur": pdf.emetteur(con)}


@router.put("/api/admin/documents")
def documents_put(body: EmetteurIn, request: Request, s: dict = need("users.admin")):
    """Enregistre l'émetteur des PDF générés."""
    with connect() as con:
        v = pdf.save_emetteur(con, body.model_dump())
        audit(con, s["username"], client_ip(request), "documents.emetteur", raison_sociale=v["raison_sociale"])
        return {"emetteur": v}
