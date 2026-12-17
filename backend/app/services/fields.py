"""Constructeur de champs : schéma des paramètres d'une offre (service ou option) et validation des valeurs saisies au
contrat.

Le schéma est défini dans l'application, sans code. Le serveur valide le schéma lui-même (types, bornes, codes) puis
chaque valeur saisie dans un contrat contre ce schéma : rien n'est accepté hors bornes, hors liste ou d'un type inattendu.

Les nombres décimaux sont manipulés en ``Decimal`` et stockés en chaînes (jamais en flottant) pour que les calculs de prix
soient exacts et reproductibles.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
DECIMAL_RE = re.compile(r"^-?\d{1,12}(\.\d{1,4})?$")
MAX_CHAMPS = 30
MAX_CHOIX = 50

TYPES = {
    "entier": "Nombre entier",
    "decimal": "Nombre décimal",
    "liste": "Liste de choix",
    "booleen": "Oui / non",
    "duree_mois": "Durée en mois",
}
NUMERIQUES = {"entier", "decimal"}

# Mesures du relevé quotidien de Bleuet auxquelles un paramètre peut être lié (lot 3 : réception des relevés)
MESURES = {
    "volume_go_jour": ("Volumétrie ingérée", "Go/jour"),
    "stockage_go": ("Stockage occupé", "Go"),
    "evenements": ("Événements collectés", "événements/jour"),
    "integrations_actives": ("Intégrations actives", "intégrations"),
    "actifs_hotes": ("Hôtes surveillés (postes vus)", "hôtes"),
    "actifs_comptes": ("Comptes surveillés", "comptes"),
    "agents": ("Agents de collecte", "agents"),
    "postes_couverts": ("Postes couverts par l'EDR", "postes"),
    "alertes_recues": ("Alertes reçues (Elastic)", "alertes/mois"),
    "alertes_editeurs": ("Alertes des plateformes d'éditeurs", "alertes/mois"),
    "incidents": ("Incidents traités", "incidents/mois"),
    "minutes_traitement": ("Temps de traitement analyste", "min/mois"),
    "astreinte_appels": ("Appels d'astreinte", "appels/mois"),
}


class FieldError(ValueError):
    """Schéma ou valeur refusés ; le message est destiné à l'utilisateur."""


def to_decimal(v, what: str) -> Decimal:
    """Nombre décimal exact depuis une chaîne ou un nombre (au plus 12 chiffres avant la virgule, 4 après)."""
    if isinstance(v, bool) or v is None:
        raise FieldError(f"{what} : nombre attendu")
    if isinstance(v, float):
        s = repr(v)
    elif isinstance(v, (str, int, Decimal)):
        s = str(v).strip().replace(",", ".")
    else:
        s = None
    if s is None or not DECIMAL_RE.fullmatch(s):
        raise FieldError(f"{what} : nombre attendu (12 chiffres avant la virgule et 4 après au plus)")
    try:
        return Decimal(s)
    except InvalidOperation as e:
        raise FieldError(f"{what} : nombre illisible") from e


def dec_str(d: Decimal) -> str:
    """Écriture canonique d'un décimal (sans exposant, sans zéros inutiles)."""
    s = format(d.normalize(), "f")
    return "0" if s in ("-0", "") else s


def _text(v, what: str, maxlen: int, required: bool = True) -> str:
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise FieldError(f"{what} : texte attendu")
    v = v.strip()
    if required and not v:
        raise FieldError(f"{what} : obligatoire")
    if len(v) > maxlen:
        raise FieldError(f"{what} : {maxlen} caractères au plus")
    if any(ord(c) < 32 and c not in "\n\t" for c in v):
        raise FieldError(f"{what} : caractères de contrôle interdits")
    return v


def validate_schema(champs) -> list[dict]:
    """Schéma de paramètres normalisé, ou ``FieldError``."""
    if not isinstance(champs, list):
        raise FieldError("Champs : liste attendue")
    if len(champs) > MAX_CHAMPS:
        raise FieldError(f"{MAX_CHAMPS} champs au plus")
    out, codes, quantite = [], set(), 0
    allowed_keys = {"code", "libelle", "type", "unite", "min", "max", "choix", "defaut", "obligatoire", "quantite_tarifee",
                    "mesure", "ecart_pct", "aide"}
    for i, c in enumerate(champs, 1):
        if not isinstance(c, dict):
            raise FieldError(f"Champ {i} : objet attendu")
        extra = set(c) - allowed_keys
        if extra:
            raise FieldError(f"Champ {i} : propriété inconnue ({', '.join(sorted(extra))})")
        code = c.get("code")
        if not isinstance(code, str) or not CODE_RE.fullmatch(code):
            raise FieldError(f"Champ {i} : code en minuscules, chiffres et _ (40 caractères au plus, commence par une lettre)")
        if code in codes:
            raise FieldError(f"Champ {code} : code en double")
        codes.add(code)
        t = c.get("type")
        if t not in TYPES:
            raise FieldError(f"Champ {code} : type inconnu")
        f = {"code": code, "libelle": _text(c.get("libelle"), f"Champ {code}, libellé", 120), "type": t,
             "unite": _text(c.get("unite"), f"Champ {code}, unité", 20, required=False),
             "aide": _text(c.get("aide"), f"Champ {code}, aide", 300, required=False),
             "obligatoire": bool(c.get("obligatoire", True)), "quantite_tarifee": bool(c.get("quantite_tarifee", False)),
             "mesure": None, "ecart_pct": None, "min": None, "max": None, "choix": [], "defaut": None}
        if t in NUMERIQUES:
            for b in ("min", "max"):
                if c.get(b) not in (None, ""):
                    d = to_decimal(c[b], f"Champ {code}, {b}")
                    if d < 0:
                        raise FieldError(f"Champ {code} : bornes positives attendues")
                    f[b] = dec_str(d)
            if f["min"] is not None and f["max"] is not None and Decimal(f["min"]) > Decimal(f["max"]):
                raise FieldError(f"Champ {code} : minimum supérieur au maximum")
            if t == "entier" and any(v is not None and Decimal(v) != Decimal(v).to_integral_value() for v in (f["min"], f["max"])):
                raise FieldError(f"Champ {code} : bornes entières attendues")
        elif any(c.get(b) not in (None, "") for b in ("min", "max")):
            raise FieldError(f"Champ {code} : bornes réservées aux nombres")
        if t == "liste":
            choix = c.get("choix")
            if not isinstance(choix, list) or not choix or len(choix) > MAX_CHOIX:
                raise FieldError(f"Champ {code} : entre 1 et {MAX_CHOIX} choix")
            vals = [_text(x, f"Champ {code}, choix", 80) for x in choix]
            if len(set(vals)) != len(vals):
                raise FieldError(f"Champ {code} : choix en double")
            f["choix"] = vals
        elif c.get("choix"):
            raise FieldError(f"Champ {code} : choix réservés aux listes")
        if f["quantite_tarifee"]:
            if t not in NUMERIQUES:
                raise FieldError(f"Champ {code} : seule une valeur numérique peut être la quantité tarifée")
            quantite += 1
        mesure = c.get("mesure")
        if mesure not in (None, ""):
            if t not in NUMERIQUES:
                raise FieldError(f"Champ {code} : seule une valeur numérique peut être liée à une mesure de Bleuet")
            if mesure not in MESURES:
                raise FieldError(f"Champ {code} : mesure de Bleuet inconnue")
            f["mesure"] = mesure
            ecart = c.get("ecart_pct", 10)
            if isinstance(ecart, bool) or not isinstance(ecart, int) or not 0 <= ecart <= 1000:
                raise FieldError(f"Champ {code} : écart toléré entre 0 et 1000 %")
            f["ecart_pct"] = ecart
        elif c.get("ecart_pct") not in (None, ""):
            raise FieldError(f"Champ {code} : écart toléré réservé à un champ lié à une mesure")
        if c.get("defaut") not in (None, ""):
            f["defaut"] = _value(f, c["defaut"])
        out.append(f)
    if quantite > 1:
        raise FieldError("Une seule quantité tarifée par offre")
    return out


def _value(f: dict, v):
    t = f["type"]
    if t == "booleen":
        if not isinstance(v, bool):
            raise FieldError(f"{f['libelle']} : oui ou non attendu")
        return v
    if t == "liste":
        if not isinstance(v, str) or v not in f["choix"]:
            raise FieldError(f"{f['libelle']} : valeur hors de la liste")
        return v
    if t == "duree_mois":
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 120:
            raise FieldError(f"{f['libelle']} : durée entre 1 et 120 mois")
        return v
    d = to_decimal(v, f["libelle"])
    if t == "entier" and d != d.to_integral_value():
        raise FieldError(f"{f['libelle']} : nombre entier attendu")
    if f.get("min") is not None and d < Decimal(f["min"]):
        raise FieldError(f"{f['libelle']} : {f['min']} au minimum")
    if f.get("max") is not None and d > Decimal(f["max"]):
        raise FieldError(f"{f['libelle']} : {f['max']} au maximum")
    if d < 0:
        raise FieldError(f"{f['libelle']} : valeur positive attendue")
    return int(d) if t == "entier" else dec_str(d)


def validate_params(champs: list[dict], params) -> dict:
    """Valeurs des paramètres d'une ligne de contrat, normalisées ; valeur absente : valeur par défaut du schéma."""
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise FieldError("Paramètres : objet attendu")
    known = {f["code"] for f in champs}
    extra = set(params) - known
    if extra:
        raise FieldError(f"Paramètre inconnu : {', '.join(sorted(extra))}")
    out = {}
    for f in champs:
        v = params.get(f["code"])
        if v in (None, ""):
            v = f.get("defaut")
        if v is None:
            if f["obligatoire"]:
                raise FieldError(f"{f['libelle']} : obligatoire")
            continue
        out[f["code"]] = _value(f, v)
    return out


def quantity_field(champs: list[dict]) -> dict | None:
    return next((f for f in champs if f.get("quantite_tarifee")), None)
