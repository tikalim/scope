"""Documents des contrats : dépôt chiffré, lecture vérifiée, contrôles, ajout seul, droits ; PDF généré."""
import base64
import hashlib
import re
import zlib

from app.core.config import settings
from app.core.db import connect
from tests.test_contrats import new_contract, setup  # noqa: F401  (fixture)

PDF = b"%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"


def deposer(s, vid, data=PDF, nature="contrat_signe", **q):
    params = {"nature": nature, "nom": q.pop("nom", "Contrat signé.pdf"), **q}
    return s.post(f"/api/contrats/versions/{vid}/documents", params=params, content=data, headers={"Content-Type": "application/pdf"})


def en_vigueur(setup):  # noqa: F811
    com = setup["com"]
    cid, vid = new_contract(com, setup["client"])
    com.put(f"/api/contrats/versions/{vid}", json={"date_debut": "2026-02-01", "note": "Note <b>fictive</b> & test",
                                                   "lignes": [{"offre_version_id": setup["soc_v"], "params": {"volume": "12"}, "remise_pct": "5"},
                                                              {"offre_version_id": setup["ast_v"]}]})
    assert com.post(f"/api/contrats/versions/{vid}/vigueur").status_code == 200
    return cid, vid


def test_depot_chiffre_et_lecture_verifiee(setup):  # noqa: F811
    com = setup["com"]
    cid, vid = en_vigueur(setup)
    r = deposer(com, vid, date_signature="2026-01-20", nom="../../etc/Contrat signé.pdf")
    assert r.status_code == 200, r.text
    d = r.json()["document"]
    assert d["nom"] == "Contrat signé.pdf" and d["taille"] == len(PDF) and d["sha256"] == hashlib.sha256(PDF).hexdigest()
    assert "fichier" not in d and "cle_enc" not in d
    # au repos : ni le PDF en clair ni sa clé en clair
    with connect() as con:
        row = con.execute("SELECT fichier, cle_enc FROM contrat_documents WHERE id = ?", (d["id"],)).fetchone()
    blob = (settings.data_dir / "documents" / row["fichier"]).read_bytes()
    assert blob.startswith(b"SCD1") and b"%PDF" not in blob and row["cle_enc"].startswith("v1:")
    # lecture : PDF identique, en pièce jointe, journalisée
    r = com.get(f"/api/contrats/documents/{d['id']}/fichier")
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-type"] == "application/pdf" and r.headers["content-disposition"].startswith("attachment;")
    assert "sandbox" in r.headers["content-security-policy"]
    c = com.get(f"/api/contrats/{cid}").json()["contrat"]
    assert [x["id"] for x in c["documents"]] == [d["id"]]
    with connect() as con:
        actions = [a["action"] for a in con.execute("SELECT action FROM audit ORDER BY id")]
    assert "contrats.document.depot" in actions and "contrats.document.lecture" in actions


def test_fichier_altere_ou_echange_refuse(setup):  # noqa: F811
    com = setup["com"]
    _, vid = en_vigueur(setup)
    a = deposer(com, vid).json()["document"]["id"]
    b = deposer(com, vid, nature="annexe", data=PDF.replace(b"1.7", b"1.6")).json()["document"]["id"]
    with connect() as con:
        fa = con.execute("SELECT fichier FROM contrat_documents WHERE id = ?", (a,)).fetchone()["fichier"]
        fb = con.execute("SELECT fichier FROM contrat_documents WHERE id = ?", (b,)).fetchone()["fichier"]
    d = settings.data_dir / "documents"
    pa, pb = d / fa, d / fb
    ba, bb = pa.read_bytes(), pb.read_bytes()
    pa.write_bytes(bb)                                     # fichiers échangés : AAD différente
    assert com.get(f"/api/contrats/documents/{a}/fichier").status_code == 500
    pa.write_bytes(ba[:-1] + bytes([ba[-1] ^ 1]))          # un bit modifié
    assert com.get(f"/api/contrats/documents/{a}/fichier").status_code == 500
    pa.write_bytes(ba)
    assert com.get(f"/api/contrats/documents/{a}/fichier").content == PDF


def test_controles_du_depot(setup):  # noqa: F811
    com = setup["com"]
    _, vid = en_vigueur(setup)
    assert deposer(com, vid, data=b"MZ\x90\x00 pas un pdf %%EOF").status_code == 400
    assert deposer(com, vid, data=b"%PDF-1.7 tronque").status_code == 400
    assert deposer(com, vid, data=b"").status_code == 400
    assert deposer(com, vid, nature="avenant_signe").status_code == 400          # version 1 : contrat initial
    assert deposer(com, vid, nature="inconnue").status_code == 400
    assert deposer(com, vid, date_signature="2999-01-01").status_code == 400
    r = com.post(f"/api/contrats/versions/{vid}/documents", params={"nature": "annexe"}, content=PDF, headers={"Content-Type": "text/plain"})
    assert r.status_code == 415
    gros = b"%PDF-1.7\n" + b"0" * (21 * 1024 * 1024) + b"%%EOF"
    assert deposer(com, vid, data=gros).status_code == 413
    assert deposer(com, 999999).status_code == 404
    # aucun fichier écrit par les dépôts refusés
    assert list((settings.data_dir / "documents").glob("*")) == []


def test_ajout_seul_ecart_et_suppression_en_brouillon(setup):  # noqa: F811
    com = setup["com"]
    cid, vid = en_vigueur(setup)
    did = deposer(com, vid).json()["document"]["id"]
    assert com.delete(f"/api/contrats/documents/{did}").status_code == 409        # version en vigueur : pas de suppression
    assert com.post(f"/api/contrats/documents/{did}/ecarter", json={"motif": ""}).status_code == 400
    r = com.post(f"/api/contrats/documents/{did}/ecarter", json={"motif": "Mauvais fichier"})
    assert r.status_code == 200 and r.json()["document"]["ecarte"]
    assert com.post(f"/api/contrats/documents/{did}/ecarter", json={"motif": "x"}).status_code == 409
    assert com.get(f"/api/contrats/documents/{did}/fichier").status_code == 200   # conservé
    # avenant : un document du brouillon se supprime, et disparaît avec le brouillon
    av = com.post(f"/api/contrats/{cid}/avenants").json()["version"]["id"]
    assert deposer(com, av, nature="contrat_signe").status_code == 400
    d1 = deposer(com, av, nature="avenant_signe").json()["document"]["id"]
    d2 = deposer(com, av, nature="annexe").json()["document"]["id"]
    with connect() as con:
        f2 = con.execute("SELECT fichier FROM contrat_documents WHERE id = ?", (d2,)).fetchone()["fichier"]
    assert com.delete(f"/api/contrats/documents/{d1}").status_code == 200
    assert com.delete(f"/api/contrats/versions/{av}").status_code == 200
    assert not (settings.data_dir / "documents" / f2).exists()
    with connect() as con:
        assert con.execute("SELECT COUNT(*) AS n FROM contrat_documents").fetchone()["n"] == 1


def test_droits(setup, as_role):  # noqa: F811
    _, vid = en_vigueur(setup)
    did = deposer(setup["com"], vid).json()["document"]["id"]
    ops = as_role("operations")
    assert deposer(ops, vid).status_code == 403
    assert ops.post(f"/api/contrats/documents/{did}/ecarter", json={"motif": "x"}).status_code == 403
    assert ops.get(f"/api/contrats/documents/{did}/fichier").status_code == 200
    assert ops.get(f"/api/contrats/versions/{vid}/pdf").status_code == 200
    # sans jeton CSRF : refusé
    r = ops.c.post(f"/api/contrats/versions/{vid}/documents", params={"nature": "annexe"}, content=PDF,
                   headers={"Content-Type": "application/pdf"})
    assert r.status_code == 403


def test_pdf_genere(setup, admin):  # noqa: F811
    com = setup["com"]
    cid, vid = en_vigueur(setup)
    r = admin.put("/api/admin/documents", json={"raison_sociale": "Prestataire fictif", "adresse": "1 rue de l'Exemple\n00000 Ville",
                                                "mentions": "SAS fictive"})
    assert r.status_code == 200, r.text
    r = com.get(f"/api/contrats/versions/{vid}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF-") and b"%%EOF" in r.content[-64:]
    assert 'filename="CT-001-v1.pdf"' in r.headers["content-disposition"]
    texte = _texte(r.content)
    assert "Contrat de services managés" in texte and "Prestataire fictif" in texte and "Client fictif" in texte
    assert "Note <b>fictive</b> & test" in texte                       # balisage saisi rendu tel quel, jamais interprété
    assert "Page 1 / " in texte
    # avenant en brouillon : filigrane PROJET, titre d'avenant
    av = com.post(f"/api/contrats/{cid}/avenants").json()["version"]["id"]
    r = com.get(f"/api/contrats/versions/{av}/pdf")
    t2 = _texte(r.content)
    assert "Avenant n" in t2 and "PROJET" in t2 and "projet.pdf" in r.headers["content-disposition"]
    # le PDF généré se redépose comme pièce de la version : forme acceptée
    assert deposer(com, av, data=r.content, nature="avenant_signe").status_code == 200


def test_emetteur_valide(admin):
    assert admin.put("/api/admin/documents", json={"raison_sociale": ""}).status_code == 400
    assert admin.put("/api/admin/documents", json={"raison_sociale": "x", "inconnu": 1}).status_code == 422
    assert admin.get("/api/admin/documents").json()["emetteur"]["raison_sociale"] == ""


def _texte(data: bytes) -> str:
    """Texte d'un PDF produit par ReportLab : flux ASCII85 + Flate décodés, chaînes littérales (échappements octaux)."""
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = m.group(1).strip()
        try:
            raw = zlib.decompress(base64.a85decode(raw[:-2] if raw.endswith(b"~>") else raw))
        except (ValueError, zlib.error):
            continue
        for lit in re.findall(rb"\(((?:\\.|[^\\)])*)\)", raw, re.S):
            lit = re.sub(rb"\\([0-7]{1,3})", lambda x: bytes([int(x.group(1), 8)]), lit)
            lit = re.sub(rb"\\(.)", rb"\1", lit)
            out.append(lit.decode("cp1252", "replace"))
    return "".join(out)
