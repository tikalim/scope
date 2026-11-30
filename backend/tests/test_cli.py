"""Commandes d'exploitation et jeu de démonstration fictif."""
import base64

from app import cli
from app.core.db import connect


def test_gen_key(capsys):
    cli.gen_key()
    assert len(base64.b64decode(capsys.readouterr().out.strip())) == 32


def test_create_admin(capsys):
    assert cli.main(["create-admin", "x"]) == 2
    assert cli.main(["create-admin", "admin.cli"]) == 0
    assert "Mot de passe temporaire" in capsys.readouterr().out
    assert cli.main(["create-admin", "admin.cli"]) == 1
    with connect() as con:
        u = con.execute("SELECT role, must_change_pw FROM users WHERE username = 'admin.cli'").fetchone()
    assert u["role"] == "admin" and u["must_change_pw"] == 1


def test_demo_fictive_une_seule_fois(capsys):
    assert cli.main(["demo"]) == 0
    assert "Jeu fictif chargé" in capsys.readouterr().out
    with connect() as con:
        assert con.execute("SELECT COUNT(*) AS n FROM offres").fetchone()["n"] == 5
        v = con.execute("SELECT totaux FROM contrat_versions WHERE etat = 'en_vigueur'").fetchone()
    assert '"mensuel_cents": 1010000' in v["totaux"]
    assert cli.main(["demo"]) == 0
    assert "non vide" in capsys.readouterr().out


def test_usage():
    assert cli.main([]) == 2 and cli.main(["inconnue"]) == 2
