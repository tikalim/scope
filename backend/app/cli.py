"""Commandes d'exploitation : python -m app.cli <commande>

- gen-key : génère une clé maître (32 octets en base64) à placer dans deploy/secrets/scope_master_key ;
- create-admin <identifiant> : crée un compte administrateur et affiche son mot de passe temporaire (une seule fois) ;
- demo : charge un catalogue, des clients et des contrats **fictifs** (démonstration, jamais en production).
"""
from __future__ import annotations

import base64
import os
import sys
import time

from app.core.db import connect, init_db
from app.core.security import USERNAME_RE, hash_password, temp_password


def gen_key() -> None:
    print(base64.b64encode(os.urandom(32)).decode())


def create_admin(username: str) -> int:
    username = username.strip().lower()
    if not USERNAME_RE.fullmatch(username):
        print("Identifiant : 3 à 64 caractères parmi a-z, 0-9, . _ -", file=sys.stderr)
        return 2
    init_db()
    pw = temp_password()
    with connect() as con:
        if con.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            print("Ce compte existe déjà", file=sys.stderr)
            return 1
        con.execute("INSERT INTO users(username, pw_hash, role, created_at, created_by) VALUES (?,?, 'admin', ?, 'cli')",
                    (username, hash_password(pw), time.time()))
        from app.core.audit import audit
        audit(con, "cli", None, "users.create", target=username, role="admin")
    print(f"Compte {username} créé. Mot de passe temporaire (à changer à la première connexion) : {pw}")
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "gen-key":
        gen_key()
        return 0
    if cmd == "create-admin" and len(argv) == 2:
        return create_admin(argv[1])
    if cmd == "demo":
        from app.services import demo
        init_db()
        with connect() as con:
            print(demo.load(con))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
