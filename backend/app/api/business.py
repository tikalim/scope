"""Routes métier : clients, catalogue (offres, versions, grille, export / import), contrats (versions, avenants).

La logique est dans ``app/services`` ; ici : contrôle d'accès (``need``), forme des requêtes (Pydantic, propriétés
inconnues refusées), journal d'audit. Une ``CatalogueError`` des services annule la transaction et devient une réponse
d'erreur (main.py) : rien n'est écrit quand une validation échoue.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app.core import rbac
from app.core.audit import audit
from app.core.csvsafe import csv_cell
from app.core.db import connect
from app.core.security import client_ip, need
from app.services import catalogue, clients, contrats, documents, ecarts, onboarding, pdf, portefeuille

router = APIRouter(tags=["métier"])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- clients
class ClientIn(Strict):
    namespace: str | None = Field(None, max_length=100)
    raison_sociale: str = Field(max_length=200)
    statut: Literal["actif", "inactif"] = "actif"
    notes: str = Field("", max_length=4000)


@router.get("/api/clients")
def clients_list(s: dict = need("clients.read")):
    """Clients, avec le nombre de contrats et de contrats en vigueur."""
    with connect() as con:
        return {"clients": clients.list_all(con)}


@router.post("/api/clients")
def clients_create(body: ClientIn, request: Request, s: dict = need("clients.write")):
    """Crée un client ; son identifiant est le data_stream.namespace utilisé par Bleuet."""
    with connect() as con:
        c = clients.create(con, s["username"], body.model_dump())
        audit(con, s["username"], client_ip(request), "clients.create", client=c["namespace"])
        return {"client": c}


@router.get("/api/clients/{cid}")
def clients_get(cid: int, s: dict = need("clients.read")):
    """Fiche client et ses contrats."""
    with connect() as con:
        return {"client": clients.get(con, cid), "contrats": contrats.list_all(con, cid)}


@router.get("/api/clients/{cid}/mesures")
def clients_mesures(cid: int, jours: int = Query(30, ge=7, le=93), s: dict = need("clients.read")):
    """Mesures reçues de Bleuet pour le client (par jour, et à l'instant) et écarts entre souscrit et mesuré des contrats
    en vigueur."""
    with connect() as con:
        clients.get(con, cid)
        return {"mesures": ecarts.mesures_client(con, cid, jours), **ecarts.ecarts(con, cid, jours)}


@router.put("/api/clients/{cid}")
def clients_update(cid: int, body: ClientIn, request: Request, s: dict = need("clients.write")):
    """Modifie raison sociale, statut et notes (l'identifiant ne change pas)."""
    with connect() as con:
        data = body.model_dump(exclude={"namespace"} if body.namespace is None else set())
        c = clients.update(con, s["username"], cid, data)
        audit(con, s["username"], client_ip(request), "clients.update", client=c["namespace"])
        return {"client": c}


# ---------------------------------------------------------------- catalogue
def _hide_costs(v: dict, s: dict) -> dict:
    """Coûts prévisionnels visibles seulement avec le droit couts.read."""
    if "couts.read" not in s["perms"]:
        v = {**v, "cout_prevu": None}
    return v


class OffreIn(Strict):
    kind: Literal["service", "option"]
    code: str = Field(max_length=40)
    service_id: int | None = None
    libelle: str = Field(max_length=120)
    description: str = Field("", max_length=4000)


class OffreEdit(Strict):
    libelle: str = Field(max_length=120)
    description: str = Field("", max_length=4000)


class VersionIn(Strict):
    champs: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    tarif: dict[str, Any] = Field(default_factory=dict)
    cout_prevu: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    dependances: list[str] = Field(default_factory=list, max_length=30)
    incompatibilites: list[str] = Field(default_factory=list, max_length=30)
    note: str = Field("", max_length=2000)


class Publish(Strict):
    date_effet: str = Field(max_length=10)


@router.get("/api/catalogue")
def catalogue_list(s: dict = need("catalogue.read")):
    """Offres (services puis options) et résumé de leurs versions, avec le nombre de contrats en vigueur par version."""
    with connect() as con:
        return {"offres": catalogue.list_offres(con)}


@router.post("/api/catalogue/offres")
def catalogue_create(body: OffreIn, request: Request, s: dict = need("catalogue.write")):
    """Crée un service ou une option, avec une version 1 en brouillon."""
    with connect() as con:
        o = catalogue.create_offre(con, s["username"], body.model_dump())
        audit(con, s["username"], client_ip(request), "catalogue.offre.create", offre=o["code"], kind=o["kind"])
        return {"offre": o}


@router.get("/api/catalogue/offres/{oid}")
def catalogue_get(oid: int, s: dict = need("catalogue.read")):
    """Offre et toutes ses versions (coûts prévisionnels masqués sans le droit couts.read)."""
    with connect() as con:
        o = catalogue.get_offre(con, oid)
        o["versions"] = [_hide_costs(v, s) for v in catalogue.versions_of(con, oid)]
        if o["service_id"]:
            o["service"] = catalogue.get_offre(con, o["service_id"])
        o["options"] = [dict(r) for r in con.execute("SELECT id, code, libelle FROM offres WHERE service_id = ? ORDER BY code", (oid,))]
        return {"offre": o}


@router.put("/api/catalogue/offres/{oid}")
def catalogue_edit(oid: int, body: OffreEdit, request: Request, s: dict = need("catalogue.write")):
    """Modifie le libellé et la description d'une offre (le code et le type ne changent pas)."""
    with connect() as con:
        o = catalogue.update_offre(con, s["username"], oid, body.model_dump())
        audit(con, s["username"], client_ip(request), "catalogue.offre.update", offre=o["code"])
        return {"offre": o}


@router.post("/api/catalogue/offres/{oid}/versions")
def catalogue_new_version(oid: int, request: Request, s: dict = need("catalogue.write")):
    """Nouvelle version en brouillon, copie de la dernière."""
    with connect() as con:
        v = catalogue.new_version(con, s["username"], oid)
        audit(con, s["username"], client_ip(request), "catalogue.version.create", offre_id=oid, numero=v["numero"])
        return {"version": v}


@router.put("/api/catalogue/versions/{vid}")
def catalogue_update_version(vid: int, body: VersionIn, request: Request, s: dict = need("catalogue.write")):
    """Enregistre un brouillon : champs (constructeur), tarif, coûts prévisionnels, dépendances, incompatibilités."""
    with connect() as con:
        v = catalogue.update_version(con, s["username"], vid, body.model_dump())
        audit(con, s["username"], client_ip(request), "catalogue.version.update", version_id=vid)
        return {"version": v}


@router.post("/api/catalogue/versions/{vid}/publier")
def catalogue_publish(vid: int, body: Publish, request: Request, s: dict = need("catalogue.write")):
    """Publie un brouillon à une date d'effet : la version est figée et devient souscriptible."""
    with connect() as con:
        v = catalogue.publish(con, s["username"], vid, body.date_effet)
        audit(con, s["username"], client_ip(request), "catalogue.version.publish", version_id=vid, date_effet=v["date_effet"],
              tarif=v["tarif"])
        return {"version": v}


@router.post("/api/catalogue/versions/{vid}/retirer")
def catalogue_retire(vid: int, request: Request, s: dict = need("catalogue.write")):
    """Retire une version de la vente ; les contrats qui l'ont souscrite la gardent."""
    with connect() as con:
        v = catalogue.retire(con, s["username"], vid)
        audit(con, s["username"], client_ip(request), "catalogue.version.retire", version_id=vid)
        return {"version": v}


@router.delete("/api/catalogue/versions/{vid}")
def catalogue_delete_draft(vid: int, request: Request, s: dict = need("catalogue.write")):
    """Supprime un brouillon (et l'offre si elle n'a jamais été publiée)."""
    with connect() as con:
        out = catalogue.delete_draft(con, vid)
        audit(con, s["username"], client_ip(request), "catalogue.version.delete", version_id=vid, **out)
        return out


@router.get("/api/catalogue/versions/{vid}/contrats")
def catalogue_usage(vid: int, s: dict = need("contrats.read")):
    """Contrats (en vigueur ou en brouillon) qui utilisent cette version : à faire passer à la nouvelle par avenant."""
    with connect() as con:
        catalogue.get_version(con, vid)
        return {"contrats": catalogue.contracts_using(con, vid)}


@router.get("/api/catalogue/vente")
def catalogue_sellable(contrat_id: int | None = Query(None, ge=1), s: dict = need("catalogue.read")):
    """Versions souscriptibles : publiées, plus les versions retirées que garde la version en vigueur du contrat donné
    (coûts prévisionnels masqués sans couts.read)."""
    with connect() as con:
        keep: set[int] = set()
        if contrat_id is not None:
            vig = con.execute("SELECT id FROM contrat_versions WHERE contrat_id = ? AND etat = 'en_vigueur'", (contrat_id,)).fetchone()
            if vig:
                keep = {r["offre_version_id"] for r in con.execute("SELECT offre_version_id FROM contrat_lignes WHERE version_id = ?", (vig["id"],))}
        return {"versions": [_hide_costs(v, s) for v in catalogue.sellable(con, keep)]}


@router.get("/api/catalogue/grille.csv")
def catalogue_grid(date: str = Query(default_factory=lambda: dt.date.today().isoformat(), max_length=10), s: dict = need("catalogue.read")):
    """Grille tarifaire interne : prix en vigueur à une date (CSV, séparateur « ; », UTF-8 avec BOM)."""
    with connect() as con:
        rows = catalogue.grille(con, date)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    cols = [("type", "Type"), ("code", "Code"), ("libelle", "Libellé"), ("service", "Service"), ("version", "Version"),
            ("date_effet", "Date d'effet"), ("mode", "Mode"), ("unite", "Unité tarifée"), ("prix", "Prix HT")]
    w.writerow([c[1] for c in cols])
    for r in rows:
        w.writerow([csv_cell(r[c[0]]) for c in cols])
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="grille-tarifaire-{date}.csv"'})


@router.get("/api/catalogue/export")
def catalogue_export(request: Request, s: dict = need("catalogue.write")):
    """Export complet du catalogue en JSON (toutes les versions, coûts prévisionnels compris)."""
    with connect() as con:
        data = catalogue.export(con)
        audit(con, s["username"], client_ip(request), "catalogue.export", offres=len(data["offres"]))
    return Response(json.dumps(data, ensure_ascii=False, indent=1), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="catalogue-scope-{dt.date.today().isoformat()}.json"'})


@router.post("/api/catalogue/import/apercu")
def catalogue_import_preview(body: dict[str, Any], s: dict = need("catalogue.write")):
    """Aperçu d'un import : offres et versions ajoutées, brouillons remplacés, retraits, conflits. Rien n'est écrit."""
    with connect() as con:
        return {"plan": catalogue.import_preview(con, body)}


@router.post("/api/catalogue/import/appliquer")
def catalogue_import_apply(body: dict[str, Any], request: Request, s: dict = need("catalogue.write")):
    """Applique un import sans conflit ; aucune version publiée ou retirée n'est jamais écrasée."""
    with connect() as con:
        plan = catalogue.import_apply(con, s["username"], body)
        audit(con, s["username"], client_ip(request), "catalogue.import", **{k: len(v) if isinstance(v, list) else v for k, v in plan.items()})
        return {"plan": plan}


# ---------------------------------------------------------------- contrats
class ContratIn(Strict):
    client_id: int
    reference: str = Field(max_length=50)


class Ligne(Strict):
    offre_version_id: int
    params: dict[str, Any] = Field(default_factory=dict)
    remise_pct: str | int | float | None = None


class VersionContrat(Strict):
    date_debut: str | None = Field(None, max_length=10)
    date_fin: str | None = Field(None, max_length=10)
    reconduction: bool = True
    preavis_mois: int = 3
    note: str = Field("", max_length=2000)
    lignes: list[Ligne] = Field(default_factory=list, max_length=60)


class Resiliation(Strict):
    date: str = Field(max_length=10)
    motif: str = Field(max_length=500)


@router.get("/api/contrats")
def contrats_list(client_id: int | None = Query(None, ge=1), s: dict = need("contrats.read")):
    """Contrats, avec les totaux de leur version en vigueur."""
    with connect() as con:
        return {"contrats": contrats.list_all(con, client_id)}


@router.post("/api/contrats")
def contrats_create(body: ContratIn, request: Request, s: dict = need("contrats.write")):
    """Crée un contrat pour un client, avec une version 1 en brouillon."""
    with connect() as con:
        c = contrats.create(con, s["username"], body.model_dump())
        audit(con, s["username"], client_ip(request), "contrats.create", contrat=c["reference"], client=c["namespace"])
        return {"contrat": c}


@router.get("/api/contrats/{cid}")
def contrats_get(cid: int, s: dict = need("contrats.read")):
    """Contrat, toutes ses versions et les incohérences de son brouillon éventuel."""
    with connect() as con:
        c = contrats.get(con, cid)
        if c["brouillon"]:
            c["brouillon"]["problemes"] = contrats.problems(con, c["brouillon"]["lignes"])
        c["documents"] = documents.list_for(con, cid)
        return {"contrat": c}


@router.post("/api/contrats/{cid}/avenants")
def contrats_amend(cid: int, request: Request, s: dict = need("contrats.write")):
    """Prépare un avenant : brouillon copié de la version en vigueur."""
    with connect() as con:
        v = contrats.new_amendment(con, s["username"], cid)
        audit(con, s["username"], client_ip(request), "contrats.avenant", contrat_id=cid, numero=v["numero"])
        return {"version": v}


@router.put("/api/contrats/versions/{vid}")
def contrats_update(vid: int, body: VersionContrat, request: Request, s: dict = need("contrats.write")):
    """Enregistre un brouillon : dates, conditions, lignes. Renvoie les prix calculés et les incohérences restantes."""
    with connect() as con:
        v = contrats.update_draft(con, s["username"], vid, body.model_dump())
        audit(con, s["username"], client_ip(request), "contrats.version.update", version_id=vid, totaux=v["totaux"])
        return {"version": v}


@router.post("/api/contrats/versions/{vid}/vigueur")
def contrats_in_force(vid: int, request: Request, s: dict = need("contrats.vigueur")):
    """Met un brouillon en vigueur (sans double validation) ; la version précédente devient « remplacée »."""
    with connect() as con:
        c = contrats.put_in_force(con, s["username"], vid)
        v = c["en_vigueur"]
        audit(con, s["username"], client_ip(request), "contrats.vigueur", contrat=c["reference"], numero=v["numero"],
              date_debut=v["date_debut"], totaux=v["totaux"], differences=v["differences"][:20])
        return {"contrat": c}


@router.delete("/api/contrats/versions/{vid}")
def contrats_delete_draft(vid: int, request: Request, s: dict = need("contrats.write")):
    """Supprime un brouillon (et le contrat s'il n'a jamais été en vigueur)."""
    with connect() as con:
        out = contrats.delete_draft(con, vid)
        fichiers = out.pop("fichiers")
        audit(con, s["username"], client_ip(request), "contrats.version.delete", version_id=vid, documents=len(fichiers), **out)
    documents.remove_files(fichiers)     # après validation : la clé de chaque document est déjà détruite avec sa ligne
    return out


@router.post("/api/contrats/{cid}/resilier")
def contrats_terminate(cid: int, body: Resiliation, request: Request, s: dict = need("contrats.vigueur")):
    """Résilie un contrat en vigueur à une date, avec un motif."""
    with connect() as con:
        c = contrats.terminate(con, s["username"], cid, body.model_dump())
        audit(con, s["username"], client_ip(request), "contrats.resiliation", contrat=c["reference"], date=c["date_resiliation"])
        return {"contrat": c}


# ---------------------------------------------------------------- documents des contrats (PDF signés, annexes, PDF généré)
def _pdf_response(data: bytes, nom: str) -> Response:
    """PDF servi en téléchargement, jamais affiché dans la page (aucun rendu dans l'origine de SCOPE)."""
    ascii_nom = "".join(c if c.isascii() and (c.isalnum() or c in "._- ") else "_" for c in nom)
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f"attachment; filename=\"{ascii_nom}\"; filename*=UTF-8''{quote(nom)}",
        "Content-Security-Policy": "default-src 'none'; sandbox", "X-Download-Options": "noopen"})


class Ecart(Strict):
    motif: str = Field(max_length=500)


def _depot(user: str, ip: str, vid: int, meta: dict, data: bytes) -> dict:
    with connect() as con:              # validation complète avant toute écriture
        ok = documents.validate_meta(con, vid, meta)
    documents.check_pdf(data)
    fichier, key = documents.encrypt_to_disk(data)
    try:
        with connect() as con:
            ok = documents.validate_meta(con, vid, meta)     # revalidé dans la transaction d'écriture
            d = documents.insert(con, user, ok, data, fichier, key)
            audit(con, user, ip, "contrats.document.depot", document_id=d["id"], contrat_id=d["contrat_id"], version_id=vid,
                  nature=d["nature"], taille=d["taille"], sha256=d["sha256"])
    except BaseException:
        documents.remove_files([fichier])
        raise
    return d


@router.post("/api/contrats/versions/{vid}/documents")
async def contrats_document_upload(vid: int, request: Request,
                                   nature: str = Query(max_length=20), nom: str = Query("document.pdf", max_length=255),
                                   date_signature: str | None = Query(None, max_length=10), note: str = Query("", max_length=500),
                                   s: dict = need("contrats.write")):
    """Dépose un PDF (corps brut ``application/pdf``, 20 Mo au plus) sur une version de contrat : contrat ou avenant
    signé, annexe, autre pièce. Chiffré sur le volume ; empreinte SHA-256 gardée."""
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/pdf":
        raise catalogue.CatalogueError("Corps attendu : application/pdf", 415)
    data = await request.body()
    meta = {"nature": nature, "nom": nom, "date_signature": date_signature, "note": note}
    d = await run_in_threadpool(_depot, s["username"], client_ip(request), vid, meta, data)
    return {"document": d}


@router.get("/api/contrats/documents/{did}/fichier")
def contrats_document_download(did: int, request: Request, s: dict = need("contrats.read")):
    """Télécharge un document : déchiffré, empreinte revérifiée ; chaque téléchargement est journalisé."""
    with connect() as con:
        d, data = documents.read(con, did)
        audit(con, s["username"], client_ip(request), "contrats.document.lecture", document_id=did, contrat_id=d["contrat_id"])
    return _pdf_response(data, d["nom"])


@router.post("/api/contrats/documents/{did}/ecarter")
def contrats_document_discard(did: int, body: Ecart, request: Request, s: dict = need("contrats.write")):
    """Écarte un document déposé par erreur : il reste conservé, téléchargeable, et marqué comme écarté."""
    with connect() as con:
        d = documents.discard(con, s["username"], did, body.motif)
        audit(con, s["username"], client_ip(request), "contrats.document.ecart", document_id=did, motif=d["motif_ecart"])
        return {"document": d}


@router.delete("/api/contrats/documents/{did}")
def contrats_document_delete(did: int, request: Request, s: dict = need("contrats.write")):
    """Supprime un document d'un brouillon (clé détruite, fichier effacé). Hors brouillon : écarter."""
    with connect() as con:
        fichier = documents.delete(con, did)
        audit(con, s["username"], client_ip(request), "contrats.document.suppression", document_id=did)
    documents.remove_files([fichier])
    return {"ok": True}


@router.get("/api/contrats/versions/{vid}/pdf")
def contrats_pdf(vid: int, request: Request, s: dict = need("contrats.read")):
    """PDF de la version (contrat initial ou avenant) produit à partir des lignes ; filigrane « PROJET » sur un brouillon.
    Rien n'est stocké : le document signé se dépose ensuite comme pièce de la version."""
    with connect() as con:
        v = contrats.get_version(con, vid)
        c = contrats.get(con, v["contrat_id"])
        data = pdf.contrat_pdf(con, c, v, s["username"])
        audit(con, s["username"], client_ip(request), "contrats.pdf", contrat=c["reference"], numero=v["numero"], etat=v["etat"])
    suffixe = "projet" if v["etat"] == "brouillon" else f"v{v['numero']}"
    return _pdf_response(data, f"{c['reference'].replace('/', '-')}-{suffixe}.pdf")


# ---------------------------------------------------------------- portefeuille et recherche
@router.get("/api/portefeuille")
def portefeuille_get(s: dict = need("contrats.read")):
    """Vue d'ensemble : revenu récurrent, évolution sur 12 mois et projection, répartition par client et par service,
    échéances, points à surveiller (préavis, exemplaires signés manquants, dépassements…), derniers mouvements."""
    with connect() as con:
        out = portefeuille.synthese(con)
    if not rbac.allowed(s["role"], "clients.read"):       # écarts et fiches client : réservés à qui lit les clients
        out["a_surveiller"] = [x for x in out["a_surveiller"] if not x["lien"].startswith("#/clients/")]
    return out


@router.get("/api/recherche")
def recherche_get(q: str = Query("", max_length=80), s: dict = need(None)):
    """Recherche globale : clients, contrats et offres, selon les droits du compte."""
    with connect() as con:
        return portefeuille.recherche(con, q, rbac.perms_of(s["role"]))


# ---------------------------------------------------------------- assistant d'intégration d'un client
class Onboarding(Strict):
    client_id: int | None = Field(None, ge=1)
    namespace: str | None = Field(None, max_length=100)
    raison_sociale: str | None = Field(None, max_length=200)
    notes_client: str = Field("", max_length=4000)
    reference: str = Field(max_length=50)
    date_debut: str | None = Field(None, max_length=10)
    date_fin: str | None = Field(None, max_length=10)
    reconduction: bool = True
    preavis_mois: int = 3
    note: str = Field("", max_length=2000)
    lignes: list[Ligne] = Field(default_factory=list, max_length=60)


def _onboarding_droits(body: Onboarding, s: dict, vigueur: bool = False) -> None:
    """Droits au-delà de contrats.write, contrôlés avant toute écriture."""
    if body.client_id is None and not rbac.allowed(s["role"], "clients.write"):
        raise catalogue.CatalogueError("Créer un client demande le droit « Créer et modifier les clients »", 403)
    if vigueur and not rbac.allowed(s["role"], "contrats.vigueur"):
        raise catalogue.CatalogueError("Mettre en vigueur demande le droit « Mettre un contrat en vigueur, le résilier »", 403)


@router.get("/api/onboarding/reference")
def onboarding_reference(s: dict = need("contrats.write")):
    """Référence de contrat proposée par l'assistant (CT-<année>-<nnn>, prochaine libre)."""
    with connect() as con:
        return {"reference": onboarding.reference_suggeree(con)}


@router.post("/api/onboarding/apercu")
def onboarding_preview(body: Onboarding, jusqua: Literal["client", "services", "conditions"] = Query("conditions"),
                       s: dict = need("contrats.write")):
    """Valide les étapes de l'assistant jusqu'à ``jusqua`` et chiffre les lignes, sans rien écrire."""
    _onboarding_droits(body, s)
    with connect() as con:
        return onboarding.apercu(con, body.model_dump(), jusqua)


@router.post("/api/onboarding")
def onboarding_create(body: Onboarding, request: Request, vigueur: bool = Query(False), s: dict = need("contrats.write")):
    """Crée en une seule opération le client (s'il est nouveau), le contrat et sa première version ; ``vigueur=true`` la
    met en vigueur (droit contrats.vigueur). Une erreur n'écrit rien."""
    _onboarding_droits(body, s, vigueur)
    with connect() as con:
        out = onboarding.creer(con, s["username"], body.model_dump(), vigueur)
        c = out["contrat"]
        audit(con, s["username"], client_ip(request), "onboarding", contrat=c["reference"], namespace=c["namespace"],
              client_cree=out["client_cree"], vigueur=vigueur, mensuel_cents=(c["en_vigueur"] or c["brouillon"])["totaux"].get("mensuel_cents"))
        return out
