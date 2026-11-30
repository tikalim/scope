"""Constructeur de champs : validation du schéma et des valeurs saisies au contrat."""
import pytest

from app.services.fields import FieldError, to_decimal, validate_params, validate_schema


def schema(*champs):
    return validate_schema(list(champs))


def test_schema_complet_normalise():
    s = schema({"code": "volume", "libelle": " Volumétrie ", "type": "decimal", "unite": "Go/jour", "min": "1", "max": 2000,
                "quantite_tarifee": True, "mesure": "volume_go_jour"},
               {"code": "revue", "libelle": "Revue", "type": "liste", "choix": ["trimestrielle", "mensuelle"], "defaut": "trimestrielle"})
    assert s[0]["libelle"] == "Volumétrie" and s[0]["max"] == "2000" and s[0]["ecart_pct"] == 10
    assert s[1]["defaut"] == "trimestrielle" and s[1]["quantite_tarifee"] is False


@pytest.mark.parametrize("champ,msg", [
    ({"code": "Volume", "libelle": "x", "type": "entier"}, "code"),
    ({"code": "v", "libelle": "x", "type": "texte"}, "type inconnu"),
    ({"code": "v", "libelle": "", "type": "entier"}, "obligatoire"),
    ({"code": "v", "libelle": "x", "type": "entier", "min": "5", "max": "2"}, "minimum supérieur"),
    ({"code": "v", "libelle": "x", "type": "entier", "min": "1.5"}, "bornes entières"),
    ({"code": "v", "libelle": "x", "type": "entier", "min": "-1"}, "positives"),
    ({"code": "v", "libelle": "x", "type": "liste", "choix": []}, "choix"),
    ({"code": "v", "libelle": "x", "type": "liste", "choix": ["a", "a"]}, "double"),
    ({"code": "v", "libelle": "x", "type": "booleen", "quantite_tarifee": True}, "quantité tarifée"),
    ({"code": "v", "libelle": "x", "type": "liste", "choix": ["a"], "mesure": "agents"}, "mesure"),
    ({"code": "v", "libelle": "x", "type": "entier", "mesure": "inconnue"}, "mesure de Bleuet inconnue"),
    ({"code": "v", "libelle": "x", "type": "entier", "defaut": 0, "min": "1"}, "minimum"),
    ({"code": "v", "libelle": "x", "type": "entier", "script": "1"}, "propriété inconnue"),
    ({"code": "v", "libelle": "a\x00b", "type": "entier"}, "contrôle"),
])
def test_schema_refuse(champ, msg):
    with pytest.raises(FieldError, match=msg):
        schema(champ)


def test_une_seule_quantite_tarifee_et_codes_uniques():
    with pytest.raises(FieldError, match="Une seule"):
        schema({"code": "a", "libelle": "a", "type": "entier", "quantite_tarifee": True},
               {"code": "b", "libelle": "b", "type": "entier", "quantite_tarifee": True})
    with pytest.raises(FieldError, match="double"):
        schema({"code": "a", "libelle": "a", "type": "entier"}, {"code": "a", "libelle": "b", "type": "entier"})


def test_valeurs_validees_et_normalisees():
    s = schema({"code": "n", "libelle": "Actifs", "type": "entier", "min": "1", "max": "100"},
               {"code": "d", "libelle": "Go", "type": "decimal"},
               {"code": "b", "libelle": "Astreinte", "type": "booleen", "obligatoire": False},
               {"code": "m", "libelle": "Durée", "type": "duree_mois", "defaut": 12})
    assert validate_params(s, {"n": "42", "d": "1,50"}) == {"n": 42, "d": "1.5", "m": 12}
    for bad, msg in [({"n": 0, "d": "1"}, "minimum"), ({"n": 101, "d": "1"}, "maximum"), ({"n": 1.5, "d": "1"}, "entier"),
                     ({"n": True, "d": "1"}, "nombre"), ({"n": 1}, "obligatoire"), ({"n": 1, "d": "1", "x": 1}, "inconnu"),
                     ({"n": 1, "d": "1e3"}, "nombre"), ({"n": 1, "d": "-2"}, "positive"), ({"n": 1, "d": "1", "b": "oui"}, "oui ou non"),
                     ({"n": 1, "d": "1", "m": 0}, "120")]:
        with pytest.raises(FieldError, match=msg):
            validate_params(s, bad)


def test_decimal_borne_en_taille():
    with pytest.raises(FieldError):
        to_decimal("1" * 13, "x")
    assert str(to_decimal("123456789012.1234", "x")) == "123456789012.1234"
