"""Exigences de déploiement : réseau interdit, utilisateur non privilégié, secrets non versionnés, aucune ressource tierce."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INTERDIT = "192.168.250.32/28"     # réseau frontend de Bleuet : le conteneur de SCOPE ne doit jamais s'y trouver


def _code_lines(text: str) -> list[str]:
    return [ln.split("#", 1)[0] for ln in text.splitlines()]


def test_reseau_interdit_absent_de_la_configuration():
    for f in ("docker-compose.yml", ".env.example"):
        assert not any(INTERDIT in ln for ln in _code_lines((ROOT / f).read_text())), f


def test_conteneur_durci():
    compose = (ROOT / "docker-compose.yml").read_text()
    assert compose.count("read_only: true") == 2 and compose.count("cap_drop: [ALL]") == 2
    assert "no-new-privileges:true" in compose
    docker = (ROOT / "backend" / "Dockerfile").read_text()
    assert "USER 10001:10001" in docker and "--require-hashes" in docker


def test_secrets_ignores_par_git():
    ignore = (ROOT / ".gitignore").read_text()
    assert "deploy/secrets/*" in ignore and ".env" in ignore


def test_aucune_ressource_tierce_dans_l_interface():
    static = ROOT / "backend" / "static"
    for f in static.rglob("*"):
        if f.suffix in (".html", ".js", ".css"):
            text = f.read_text()
            assert not re.search(r"(src|href)\s*=\s*[\"']https?://", text), f
            assert "innerHTML" not in text and "insertAdjacentHTML" not in text, f
