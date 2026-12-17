"""Génération des documents PDF de SCOPE (ReportLab, licence BSD).

Le module est en deux parties :

- une **trame commune** (``Trame``) : en-tête de l'émetteur, titre, blocs de texte, tableaux, encadrés, blocs de
  signature, pied de page (référence, date de génération, page x / y), filigrane « PROJET » pour un brouillon. Elle servira
  aussi aux propositions commerciales (lot suivant : SLA, périmètre, livrables, comitologie) ;
- le **contrat** d'une version (``contrat_pdf``), à partir des lignes et des prix calculés.

Tout texte venu de la base passe par ``esc()`` : les paragraphes de ReportLab interprètent un balisage, une valeur saisie
ne doit jamais en injecter. Aucun fichier externe (police, image) n'est chargé : polices standard PDF (Helvetica).
"""
from __future__ import annotations

import datetime as dt
import io
import json

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.db import get_setting
from app.services import fields

ENCRE = colors.HexColor("#0e2147")       # couleurs de l'interface (static/css/app.css)
ACCENT = colors.HexColor("#2f58a8")
GRIS = colors.HexColor("#5d6b82")
FOND = colors.HexColor("#f5f7fa")
TRAIT = colors.HexColor("#d7dee8")

EMETTEUR_DEFAUT = {"raison_sociale": "", "adresse": "", "mentions": ""}
NBSP = "\u00a0"


def esc(v) -> str:
    """Texte saisi → texte sûr pour un Paragraph (balisage neutralisé, sauts de ligne conservés)."""
    s = "" if v is None else str(v)
    s = "".join(c for c in s if c in "\n\t" or ord(c) >= 32)
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return s.replace("\n", "<br/>")


def eur(cents: int) -> str:
    """12345678 → « 123 456,78 € » (espaces insécables)."""
    neg = cents < 0
    e, c = divmod(abs(int(cents)), 100)
    grp = f"{e:,}".replace(",", NBSP)
    return f"{'-' if neg else ''}{grp},{c:02d}{NBSP}€"


def date_fr(iso: str | None) -> str:
    if not iso:
        return "—"
    d = dt.date.fromisoformat(iso[:10])
    return d.strftime("%d/%m/%Y")


# ---------------------------------------------------------------- réglages de l'émetteur
def emetteur(con) -> dict:
    try:
        v = json.loads(get_setting(con, "documents.emetteur", "{}") or "{}")
    except ValueError:
        v = {}
    return {k: v.get(k, d) for k, d in EMETTEUR_DEFAUT.items()}


def save_emetteur(con, data: dict) -> dict:
    out = {}
    try:
        out["raison_sociale"] = fields._text(data.get("raison_sociale"), "Raison sociale", 200)
        out["adresse"] = fields._text(data.get("adresse"), "Adresse", 600, required=False)
        out["mentions"] = fields._text(data.get("mentions"), "Mentions de pied de page", 600, required=False)
    except fields.FieldError as e:
        from app.services.catalogue import CatalogueError
        raise CatalogueError(str(e)) from e
    v = json.dumps(out, ensure_ascii=False)
    if con.execute("SELECT 1 FROM settings WHERE key = 'documents.emetteur'").fetchone():
        con.execute("UPDATE settings SET value = ? WHERE key = 'documents.emetteur'", (v,))
    else:
        con.execute("INSERT INTO settings(key, value) VALUES ('documents.emetteur', ?)", (v,))
    return out


# ---------------------------------------------------------------- trame commune
def _styles() -> dict:
    base = ParagraphStyle("base", fontName="Helvetica", fontSize=9.5, leading=13, textColor=ENCRE)
    return {
        "base": base,
        "petit": ParagraphStyle("petit", parent=base, fontSize=8, leading=10.5, textColor=GRIS),
        "titre": ParagraphStyle("titre", parent=base, fontName="Helvetica-Bold", fontSize=18, leading=22, spaceAfter=2),
        "soustitre": ParagraphStyle("soustitre", parent=base, fontSize=10.5, leading=14, textColor=GRIS),
        "h2": ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=11.5, leading=15, textColor=ACCENT,
                             spaceBefore=10, spaceAfter=4),
        "cell": ParagraphStyle("cell", parent=base, fontSize=8.5, leading=11),
        "cellb": ParagraphStyle("cellb", parent=base, fontName="Helvetica-Bold", fontSize=8.5, leading=11),
        "celld": ParagraphStyle("celld", parent=base, fontSize=8.5, leading=11, alignment=TA_RIGHT),
        "entete": ParagraphStyle("entete", parent=base, fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.white),
        "ented": ParagraphStyle("ented", parent=base, fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.white,
                                alignment=TA_RIGHT),
    }


class Trame:
    """Document A4 aux couleurs de SCOPE : on y ajoute des blocs, puis ``rendre()`` donne les octets du PDF."""

    def __init__(self, *, titre: str, sous_titre: str, reference: str, emetteur: dict, projet: bool = False, auteur: str = ""):
        self.st = _styles()
        self.titre, self.reference, self.emetteur, self.projet, self.auteur = titre, reference, emetteur, projet, auteur
        self.genere = dt.datetime.now().strftime("%d/%m/%Y à %H:%M")
        self.flow: list = []
        nom = emetteur.get("raison_sociale") or "Prestataire (raison sociale à renseigner dans l'administration)"
        self.flow += [Paragraph(esc(nom), ParagraphStyle("em", parent=self.st["base"], fontName="Helvetica-Bold", textColor=ACCENT)),
                      Paragraph(esc(emetteur.get("adresse")), self.st["petit"]) if emetteur.get("adresse") else Spacer(1, 1),
                      Spacer(1, 8 * mm), Paragraph(esc(titre), self.st["titre"]), Paragraph(esc(sous_titre), self.st["soustitre"]),
                      Spacer(1, 4 * mm)]

    def section(self, titre: str) -> None:
        self.flow.append(Paragraph(esc(titre), self.st["h2"]))

    def texte(self, t: str, style: str = "base") -> None:
        self.flow.append(Paragraph(esc(t), self.st[style]))

    def liste(self, items: list[str]) -> None:
        for it in items:
            self.flow.append(Paragraph(esc(it), self.st["base"], bulletText="•"))

    def fiche(self, paires: list[tuple[str, str]], largeur_cle: float = 45 * mm) -> None:
        """Paires libellé / valeur sur deux colonnes."""
        rows = [[Paragraph(esc(k), self.st["cellb"]), Paragraph(esc(v), self.st["cell"])] for k, v in paires]
        t = Table(rows, colWidths=[largeur_cle, 170 * mm - largeur_cle])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.3, TRAIT),
                               ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        self.flow.append(t)

    def tableau(self, entetes: list[str], lignes: list[list], largeurs: list[float], droite: set[int] = frozenset(),
                pied: list[list] | None = None) -> None:
        """Tableau à en-tête répété ; ``droite`` : colonnes alignées à droite ; ``pied`` : lignes de total en gras."""
        def cell(v, i, bold=False):
            st = "celld" if i in droite else ("cellb" if bold else "cell")
            return v if not isinstance(v, str) else Paragraph(f"<b>{esc(v)}</b>" if bold else esc(v), self.st[st])
        data = [[Paragraph(esc(h), self.st["ented" if i in droite else "entete"]) for i, h in enumerate(entetes)]]
        data += [[cell(v, i) for i, v in enumerate(r)] for r in lignes]
        n = len(data)
        data += [[cell(v, i, True) for i, v in enumerate(r)] for r in (pied or [])]
        t = Table(data, colWidths=largeurs, repeatRows=1)
        style = [("BACKGROUND", (0, 0), (-1, 0), ENCRE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                 ("LINEBELOW", (0, 1), (-1, -1), 0.3, TRAIT), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
        style += [("BACKGROUND", (0, r), (-1, r), FOND) for r in range(2, n, 2)]
        if pied:
            style += [("LINEABOVE", (0, n), (-1, n), 0.8, ENCRE)]
        t.setStyle(TableStyle(style))
        self.flow.append(t)

    def encadre(self, paires: list[tuple[str, str]]) -> None:
        """Chiffres clés en encadré (ex. totaux)."""
        cells = [[Paragraph(esc(k), self.st["petit"]) for k, _ in paires],
                 [Paragraph(f"<b>{esc(v)}</b>", ParagraphStyle("v", parent=self.st["base"], fontSize=12, leading=15)) for _, v in paires]]
        t = Table(cells, colWidths=[170 * mm / len(paires)] * len(paires))
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), FOND), ("BOX", (0, 0), (-1, -1), 0.5, TRAIT),
                               ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
        self.flow += [Spacer(1, 3 * mm), t]

    def signatures(self, parties: list[str]) -> None:
        """Blocs de signature côte à côte (nom, qualité, date, signature)."""
        bloc = lambda p: [Paragraph(f"<b>{esc(p)}</b>", self.st["cell"]), Spacer(1, 2 * mm),  # noqa: E731
                          Paragraph("Nom :", self.st["cell"]), Paragraph("Qualité :", self.st["cell"]),
                          Paragraph("Date :", self.st["cell"]), Paragraph("Signature :", self.st["cell"]), Spacer(1, 22 * mm)]
        t = Table([[bloc(p) for p in parties]], colWidths=[170 * mm / len(parties)] * len(parties))
        t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, TRAIT), ("INNERGRID", (0, 0), (-1, -1), 0.5, TRAIT),
                               ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 6)]))
        self.flow += [Spacer(1, 4 * mm), KeepTogether([t])]

    def _page(self, canvas, doc) -> None:
        canvas.saveState()
        if self.projet:
            canvas.setFillColor(colors.Color(0.8, 0.1, 0.1, alpha=0.10))
            canvas.setFont("Helvetica-Bold", 96)
            canvas.translate(A4[0] / 2, A4[1] / 2)
            canvas.rotate(45)
            canvas.drawCentredString(0, -30, "PROJET")
            canvas.rotate(-45)
            canvas.translate(-A4[0] / 2, -A4[1] / 2)
        canvas.setStrokeColor(TRAIT)
        canvas.line(20 * mm, 15 * mm, A4[0] - 20 * mm, 15 * mm)
        canvas.setFillColor(GRIS)
        canvas.setFont("Helvetica", 7.5)
        gauche = f"{self.reference} · généré par SCOPE le {self.genere}"
        canvas.drawString(20 * mm, 10.5 * mm, gauche)
        canvas.drawRightString(A4[0] - 20 * mm, 10.5 * mm, f"Page {doc.page} / {getattr(self, '_pages', '?')}")
        if self.emetteur.get("mentions"):
            canvas.drawString(20 * mm, 7 * mm, self.emetteur["mentions"][:160].replace("\n", " "))
        canvas.restoreState()

    def rendre(self) -> bytes:
        def build() -> bytes:
            buf = io.BytesIO()
            doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm, bottomMargin=22 * mm,
                                    title=self.titre, author=self.auteur or "SCOPE", subject=self.reference, creator="SCOPE",
                                    invariant=0)
            doc.build(list(self.flow), onFirstPage=self._page, onLaterPages=self._page)
            self._pages = doc.page
            return buf.getvalue()
        build()              # première passe : nombre de pages, pour « page x / y »
        return build()


# ---------------------------------------------------------------- contrat
def _params(ln: dict, champs: dict[str, dict]) -> str:
    out = []
    for k, v in ln["params"].items():
        f = champs.get(k, {})
        lib = f.get("libelle", k)
        val = ("oui" if v else "non") if isinstance(v, bool) else str(v).replace(".", ",")
        out.append(f"{lib} : {val}{(' ' + f['unite']) if f.get('unite') and not isinstance(v, bool) else ''}")
    return "\n".join(out)


def _pct(bp: int) -> str:
    """Remise en points de base → « 10 % », « 12,5 % »."""
    e, r = divmod(bp, 100)
    return (f"{e}" if not r else f"{e},{r:02d}".rstrip("0")) + f"{NBSP}%"


def _periode(p: dict) -> str:
    return {"mensuel": "par mois", "annuel": "par an"}.get(p.get("periodicite") or "", "unique")


def contrat_pdf(con, contrat: dict, version: dict, auteur: str) -> bytes:
    """PDF d'une version de contrat (contrat initial ou avenant). Un brouillon porte le filigrane « PROJET »."""
    em = emetteur(con)
    avenant = version["origine"] == "avenant"
    titre = f"Avenant n°{NBSP}{version['numero'] - 1} au contrat de services managés" if avenant else "Contrat de services managés"
    etat = {"brouillon": "projet", "en_vigueur": "en vigueur", "remplacee": "remplacée"}[version["etat"]]
    ref = f"{contrat['reference']} · version {version['numero']}"
    t = Trame(titre=titre, sous_titre=f"Référence {contrat['reference']} — version {version['numero']} ({etat})",
              reference=ref, emetteur=em, projet=version["etat"] == "brouillon", auteur=auteur)

    t.section("Parties")
    t.fiche([("Prestataire", em.get("raison_sociale") or "—"), ("Client", contrat["raison_sociale"]),
             ("Identifiant client", contrat["namespace"])])

    t.section("Durée et conditions")
    t.fiche([("Date d'effet", date_fr(version["date_debut"])),
             ("Date de fin", date_fr(version["date_fin"]) if version["date_fin"] else "Sans date de fin"),
             ("Reconduction tacite", "Oui" if version["reconduction"] else "Non"),
             ("Préavis de résiliation", f"{version['preavis_mois']}{NBSP}mois")])

    champs = {}
    for ln in version["lignes"]:
        r = con.execute("SELECT champs FROM offre_versions WHERE id = ?", (ln["offre_version_id"],)).fetchone()
        champs[ln["offre_version_id"]] = {f["code"]: f for f in json.loads(r["champs"])} if r else {}

    t.section("Services souscrits")
    rows = []
    for ln in version["lignes"]:
        p = ln["prix"]
        lib = ("– " if ln["kind"] == "option" else "") + f"{ln['libelle']}\n{ln['code']} v{ln['version']}"
        rows.append([lib, _params(ln, champs[ln["offre_version_id"]]) or "—", eur(p["brut_cents"]),
                     _pct(ln["remise_bp"]) if ln["remise_bp"] else "—",
                     eur(p["net_cents"]), _periode(p)])
    tot = version["totaux"]
    t.tableau(["Service / option", "Paramètres", "Prix brut", "Remise", "Prix net HT", "Échéance"], rows,
              [47 * mm, 41 * mm, 21 * mm, 18 * mm, 24 * mm, 19 * mm], droite={2, 3, 4})
    t.encadre([("Récurrent mensuel HT", eur(tot.get("mensuel_cents", 0))), ("Récurrent annuel HT", eur(tot.get("annuel_cents", 0))),
               ("Montants uniques HT", eur(tot.get("ponctuel_cents", 0)))])
    t.texte("Montants hors taxes, en euros. Les prix annuels sont ramenés au mois pour le récurrent mensuel.", "petit")

    if avenant and version["etat"] != "brouillon" and version["differences"]:
        t.section("Modifications apportées par l'avenant")
        t.liste(version["differences"])
    elif avenant:
        t.section("Objet de l'avenant")
        t.texte("Le présent avenant remplace, à sa date d'effet, les conditions et services de la version précédente du contrat. "
                "Les éléments non modifiés restent inchangés.")
    if version["note"]:
        t.section("Observations")
        t.texte(version["note"])

    t.section("Signatures")
    t.texte("Fait en deux exemplaires originaux.", "petit")
    t.signatures([f"Pour le Prestataire — {em.get('raison_sociale') or ''}".rstrip(" —"), f"Pour le Client — {contrat['raison_sociale']}"])
    return t.rendre()
