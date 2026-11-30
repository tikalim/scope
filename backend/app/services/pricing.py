"""Tarification : validation du tarif d'une offre et calcul du prix d'une ligne de contrat.

Montants en centimes d'euro HT, entiers ; quantités en ``Decimal``. Un seul arrondi, au centime le plus proche (moitié
vers le haut), en fin de calcul de chaque ligne. Les équivalents mensuels et annuels se déduisent du montant net de la
ligne : un tarif annuel de 1 000,00 € vaut 83,33 € par mois.

Modes :

- **forfait** : montant fixe par période ;
- **unitaire** : prix × quantité tarifée ;
- **paliers** : prix unitaire du palier atteint, appliqué à toute la quantité ;
- **tranches** : chaque tranche facturée à son prix unitaire ;
- **ponctuel** : montant unique (mise en service, raccordement), sans période.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from app.services.fields import FieldError, dec_str, quantity_field, to_decimal

MODES = {
    "forfait": "Forfait par période",
    "unitaire": "Prix unitaire × quantité",
    "paliers": "Paliers (prix du palier atteint sur toute la quantité)",
    "tranches": "Tranches (chaque tranche à son prix)",
    "ponctuel": "Montant unique",
}
PERIODICITES = {"mensuel": "Par mois", "annuel": "Par an"}
QUANTITE_REQUISE = {"unitaire", "paliers", "tranches"}
MAX_CENTS = 10**11            # 1 milliard d'euros : borne de sécurité
MAX_PALIERS = 20
CENT = Decimal(1)


def _cents(v, what: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= MAX_CENTS:
        raise FieldError(f"{what} : montant en centimes entre 0 et {MAX_CENTS}")
    return v


def validate_tarif(tarif, champs: list[dict]) -> dict:
    """Tarif normalisé, cohérent avec le schéma des paramètres de l'offre (quantité tarifée), ou ``FieldError``."""
    if not isinstance(tarif, dict):
        raise FieldError("Tarif : objet attendu")
    extra = set(tarif) - {"mode", "periodicite", "prix_cents", "paliers"}
    if extra:
        raise FieldError(f"Tarif : propriété inconnue ({', '.join(sorted(extra))})")
    mode = tarif.get("mode")
    if mode not in MODES:
        raise FieldError("Tarif : mode inconnu")
    out: dict = {"mode": mode, "periodicite": None, "prix_cents": None, "paliers": []}
    if mode != "ponctuel":
        if tarif.get("periodicite") not in PERIODICITES:
            raise FieldError("Tarif : périodicité mensuelle ou annuelle attendue")
        out["periodicite"] = tarif["periodicite"]
    elif tarif.get("periodicite"):
        raise FieldError("Tarif : un montant unique n'a pas de périodicité")
    if mode in QUANTITE_REQUISE and not quantity_field(champs):
        raise FieldError("Tarif : ce mode exige un paramètre désigné comme quantité tarifée")
    if mode in ("forfait", "unitaire", "ponctuel"):
        out["prix_cents"] = _cents(tarif.get("prix_cents"), "Tarif, prix")
        if tarif.get("paliers"):
            raise FieldError("Tarif : paliers réservés aux modes paliers et tranches")
        return out
    paliers = tarif.get("paliers")
    if not isinstance(paliers, list) or not 2 <= len(paliers) <= MAX_PALIERS:
        raise FieldError(f"Tarif : entre 2 et {MAX_PALIERS} paliers")
    prev = Decimal(-1)
    for i, p in enumerate(paliers, 1):
        if not isinstance(p, dict) or set(p) - {"jusqua", "prix_cents"}:
            raise FieldError(f"Palier {i} : objet {{jusqua, prix_cents}} attendu")
        last = i == len(paliers)
        j = p.get("jusqua")
        if last:
            if j not in (None, ""):
                raise FieldError("Dernier palier : sans limite haute")
            jd = None
        else:
            jd = to_decimal(j, f"Palier {i}, limite haute")
            if jd <= prev or jd <= 0:
                raise FieldError("Paliers : limites hautes strictement croissantes et positives")
            prev = jd
        out["paliers"].append({"jusqua": None if jd is None else dec_str(jd), "prix_cents": _cents(p.get("prix_cents"), f"Palier {i}, prix")})
    if tarif.get("prix_cents") not in (None, ""):
        raise FieldError("Tarif : en paliers ou tranches, les prix sont portés par les paliers")
    return out


def _round(d: Decimal) -> int:
    return int(d.quantize(CENT, rounding=ROUND_HALF_UP))


def gross(tarif: dict, quantite: Decimal | None) -> Decimal:
    """Montant brut d'une période (ou montant unique), en centimes non arrondis."""
    mode = tarif["mode"]
    if mode in ("forfait", "ponctuel"):
        return Decimal(tarif["prix_cents"])
    q = quantite if quantite is not None else Decimal(0)
    if mode == "unitaire":
        return q * tarif["prix_cents"]
    paliers = tarif["paliers"]
    if mode == "paliers":
        for p in paliers:
            if p["jusqua"] is None or q <= Decimal(p["jusqua"]):
                return q * p["prix_cents"]
    total, bas = Decimal(0), Decimal(0)                 # tranches
    for p in paliers:
        haut = None if p["jusqua"] is None else Decimal(p["jusqua"])
        part = (q if haut is None else min(q, haut)) - bas
        if part > 0:
            total += part * p["prix_cents"]
        if haut is None or q <= haut:
            break
        bas = haut
    return total


def price_line(tarif: dict, champs: list[dict], params: dict, remise_bp: int = 0) -> dict:
    """Prix d'une ligne de contrat. ``remise_bp`` : remise en points de base (100 = 1 %)."""
    if isinstance(remise_bp, bool) or not isinstance(remise_bp, int) or not 0 <= remise_bp <= 10000:
        raise FieldError("Remise entre 0 et 100 %")
    qf = quantity_field(champs)
    quantite = Decimal(str(params[qf["code"]])) if qf and qf["code"] in params else None
    if tarif["mode"] in QUANTITE_REQUISE and quantite is None:
        raise FieldError(f"{qf['libelle'] if qf else 'Quantité'} : obligatoire pour calculer le prix")
    brut = gross(tarif, quantite)
    net_exact = brut * (10000 - remise_bp) / 10000
    brut_c, net_c = _round(brut), _round(net_exact)
    out = {"quantite": None if quantite is None else dec_str(quantite), "periodicite": tarif["periodicite"],
           "brut_cents": brut_c, "remise_bp": remise_bp, "remise_cents": brut_c - net_c, "net_cents": net_c,
           "mensuel_cents": 0, "annuel_cents": 0, "ponctuel_cents": 0}
    if tarif["mode"] == "ponctuel":
        out["ponctuel_cents"] = net_c
    elif tarif["periodicite"] == "mensuel":
        out["mensuel_cents"], out["annuel_cents"] = net_c, net_c * 12
    else:
        out["mensuel_cents"], out["annuel_cents"] = _round(net_exact / 12), net_c
    return out


def totals(prix: list[dict]) -> dict:
    """Totaux d'une version de contrat : récurrent mensuel, récurrent annuel, montants uniques."""
    return {"mensuel_cents": sum(p["mensuel_cents"] for p in prix), "annuel_cents": sum(p["annuel_cents"] for p in prix),
            "ponctuel_cents": sum(p["ponctuel_cents"] for p in prix)}
