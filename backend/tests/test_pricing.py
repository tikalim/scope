"""Calcul des prix : cas de référence calculés à la main (montants en centimes, arrondi au centime moitié vers le haut)."""
from decimal import Decimal

import pytest

from app.services import pricing
from app.services.fields import FieldError, validate_schema

QTY = validate_schema([{"code": "q", "libelle": "Quantité", "type": "decimal", "quantite_tarifee": True}])
NONE = validate_schema([])


def price(tarif, params=None, champs=QTY, remise=0):
    return pricing.price_line(pricing.validate_tarif(tarif, champs), champs, params or {}, remise)


def test_forfait_mensuel():
    p = price({"mode": "forfait", "periodicite": "mensuel", "prix_cents": 250000}, champs=NONE)
    assert (p["mensuel_cents"], p["annuel_cents"], p["ponctuel_cents"]) == (250000, 3000000, 0)


def test_forfait_annuel_mensualise_arrondi():
    p = price({"mode": "forfait", "periodicite": "annuel", "prix_cents": 100000}, champs=NONE)
    assert p["annuel_cents"] == 100000
    assert p["mensuel_cents"] == 8333          # 1 000,00 € / 12 = 83,333… → 83,33 €


def test_unitaire_quantite_decimale():
    p = price({"mode": "unitaire", "periodicite": "mensuel", "prix_cents": 333}, {"q": "2.5"})
    assert p["brut_cents"] == 833               # 2,5 × 3,33 € = 8,325 → 8,33 € (moitié vers le haut)


def test_paliers_prix_du_palier_atteint_sur_toute_la_quantite():
    t = {"mode": "paliers", "periodicite": "mensuel", "paliers": [{"jusqua": "500", "prix_cents": 400}, {"jusqua": "2000", "prix_cents": 320},
                                                                   {"jusqua": None, "prix_cents": 250}]}
    assert price(t, {"q": "500"})["brut_cents"] == 200000     # borne incluse dans le premier palier
    assert price(t, {"q": "501"})["brut_cents"] == 160320     # 501 × 3,20 €
    assert price(t, {"q": "2001"})["brut_cents"] == 500250


def test_tranches_chaque_tranche_a_son_prix():
    t = {"mode": "tranches", "periodicite": "mensuel", "paliers": [{"jusqua": "10", "prix_cents": 30000}, {"jusqua": "50", "prix_cents": 20000},
                                                                    {"jusqua": None, "prix_cents": 12000}]}
    assert price(t, {"q": "5"})["brut_cents"] == 150000
    assert price(t, {"q": "35"})["brut_cents"] == 800000      # 10 × 300 + 25 × 200
    assert price(t, {"q": "60"})["brut_cents"] == 1220000     # 3 000 + 8 000 + 10 × 120
    assert price(t, {"q": "10.5"})["brut_cents"] == 310000    # tranche entamée


def test_ponctuel_sans_periode():
    p = price({"mode": "ponctuel", "prix_cents": 450000}, champs=NONE)
    assert (p["ponctuel_cents"], p["mensuel_cents"], p["periodicite"]) == (450000, 0, None)


def test_remise_points_de_base():
    p = price({"mode": "forfait", "periodicite": "mensuel", "prix_cents": 99999}, champs=NONE, remise=1250)
    assert p["net_cents"] == 87499              # 999,99 × 0,875 = 874,99125
    assert p["remise_cents"] == 12500


def test_totaux():
    lignes = [price({"mode": "forfait", "periodicite": "mensuel", "prix_cents": 1000}, champs=NONE),
              price({"mode": "ponctuel", "prix_cents": 500}, champs=NONE)]
    assert pricing.totals(lignes) == {"mensuel_cents": 1000, "annuel_cents": 12000, "ponctuel_cents": 500}


@pytest.mark.parametrize("tarif,msg", [
    ({"mode": "x"}, "mode inconnu"),
    ({"mode": "forfait", "prix_cents": 10}, "périodicité"),
    ({"mode": "ponctuel", "periodicite": "mensuel", "prix_cents": 10}, "pas de périodicité"),
    ({"mode": "forfait", "periodicite": "mensuel", "prix_cents": -1}, "montant"),
    ({"mode": "forfait", "periodicite": "mensuel", "prix_cents": 1.5}, "montant"),
    ({"mode": "forfait", "periodicite": "mensuel", "prix_cents": True}, "montant"),
    ({"mode": "paliers", "periodicite": "mensuel", "paliers": [{"jusqua": None, "prix_cents": 1}]}, "entre 2"),
    ({"mode": "paliers", "periodicite": "mensuel", "paliers": [{"jusqua": "10", "prix_cents": 1}, {"jusqua": "5", "prix_cents": 1}]}, "Dernier palier"),
    ({"mode": "paliers", "periodicite": "mensuel", "paliers": [{"jusqua": "10", "prix_cents": 1}, {"jusqua": "5", "prix_cents": 1},
                                                              {"jusqua": None, "prix_cents": 1}]}, "croissantes"),
    ({"mode": "forfait", "periodicite": "mensuel", "prix_cents": 1, "autre": 1}, "propriété inconnue"),
])
def test_tarifs_refuses(tarif, msg):
    with pytest.raises(FieldError, match=msg):
        pricing.validate_tarif(tarif, QTY)


def test_mode_quantite_exige_un_champ_quantite():
    with pytest.raises(FieldError, match="quantité tarifée"):
        pricing.validate_tarif({"mode": "unitaire", "periodicite": "mensuel", "prix_cents": 1}, NONE)


def test_gross_sans_flottant():
    t = pricing.validate_tarif({"mode": "unitaire", "periodicite": "mensuel", "prix_cents": 10}, QTY)
    assert pricing.gross(t, Decimal("0.1")) + pricing.gross(t, Decimal("0.2")) == Decimal("3.0")
