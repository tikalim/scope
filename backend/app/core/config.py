"""Configuration : tout vient de l'environnement ou des secrets Docker, rien n'est codé en dur."""
import os
from pathlib import Path


def _secret(name: str, env: str) -> str | None:
    p = Path(f"/run/secrets/{name}")
    if p.exists():
        try:
            return p.read_text().strip()
        except PermissionError:
            raise SystemExit(f"Secret {name} illisible par l'utilisateur {os.getuid()} du conteneur : sur l'hôte, "
                             f"« sudo chown {os.getuid()}:{os.getuid()} deploy/secrets/{name} && sudo chmod 400 deploy/secrets/{name} ». "
                             "Voir docs/installation.md.") from None
    return os.environ.get(env)


def _bool(env: str, default: bool) -> bool:
    return os.environ.get(env, str(default)).strip().lower() in ("1", "true", "yes", "oui")


def _bounded(env: str, default: int, lo: int, hi: int) -> int:
    """Entier d'environnement ramené dans ses bornes ; valeur illisible : défaut."""
    try:
        v = int(str(os.environ.get(env, default)).strip())
    except ValueError:
        v = default
    return max(lo, min(hi, v))


class Settings:
    def __init__(self) -> None:
        self.data_dir = Path(os.environ.get("SCOPE_DATA_DIR", "/data"))
        self.master_key_b64 = _secret("scope_master_key", "SCOPE_MASTER_KEY")
        self.issuer = os.environ.get("SCOPE_MFA_ISSUER", "SCOPE")
        self.cookie_secure = _bool("SCOPE_COOKIE_SECURE", True)
        self.session_idle = _bounded("SCOPE_SESSION_IDLE_MIN", 30, 5, 240) * 60
        self.session_abs = _bounded("SCOPE_SESSION_MAX_HOURS", 8, 1, 24) * 3600
        self.max_failed = _bounded("SCOPE_MAX_FAILED_LOGINS", 5, 3, 20)
        self.lockout_s = _bounded("SCOPE_LOCKOUT_MIN", 15, 1, 1440) * 60
        self.database_url = _secret("scope_database_url", "SCOPE_DATABASE_URL") or ""
        self.db_pool_max = _bounded("SCOPE_DB_POOL_MAX", 10, 2, 50)

    @property
    def db_path(self) -> str:
        return str(self.data_dir / "scope.db")


settings = Settings()


def reload() -> None:
    """Relit l'environnement (tests)."""
    settings.__init__()
