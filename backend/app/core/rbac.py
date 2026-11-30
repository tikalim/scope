"""Rôles et droits (RBAC). Chaque route déclare le droit qu'elle exige par ``security.need("<droit>")`` ; un test vérifie
qu'aucune route de l'API n'en est dépourvue (tests/test_rbac.py).

Les rôles sont fixes dans cette première version : la séparation Commerce / Finance / Opérations / Direction suit le
cadrage. Aucune double validation : un rôle qui a ``contrats.vigueur`` met lui-même un contrat en vigueur.
"""
from __future__ import annotations

PERMS = {
    "clients.read": "Consulter les clients",
    "clients.write": "Créer et modifier les clients",
    "catalogue.read": "Consulter le catalogue",
    "catalogue.write": "Construire le catalogue : offres, versions, publication",
    "contrats.read": "Consulter les contrats",
    "contrats.write": "Saisir les contrats et les avenants (brouillons)",
    "contrats.vigueur": "Mettre un contrat en vigueur, le résilier",
    "couts.read": "Voir les coûts de revient prévisionnels du catalogue",
    "users.admin": "Gérer les comptes",
    "audit.read": "Consulter le journal d'audit",
}

ROLES: dict[str, dict] = {
    "admin": {"libelle": "Administrateur", "perms": frozenset(PERMS)},
    "finance": {"libelle": "Finance", "perms": frozenset({
        "clients.read", "clients.write", "catalogue.read", "catalogue.write", "contrats.read", "contrats.write",
        "contrats.vigueur", "couts.read"})},
    "commerce": {"libelle": "Commerce", "perms": frozenset({
        "clients.read", "clients.write", "catalogue.read", "contrats.read", "contrats.write", "contrats.vigueur"})},
    "operations": {"libelle": "Opérations", "perms": frozenset({"clients.read", "catalogue.read", "contrats.read"})},
    "direction": {"libelle": "Direction", "perms": frozenset({
        "clients.read", "catalogue.read", "contrats.read", "couts.read", "audit.read"})},
}


def perms_of(role: str) -> frozenset[str]:
    r = ROLES.get(role)
    return r["perms"] if r else frozenset()


def allowed(role: str, perm: str) -> bool:
    if perm not in PERMS:
        raise ValueError(f"Droit inconnu : {perm}")
    return perm in perms_of(role)
