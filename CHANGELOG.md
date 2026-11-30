# Journal des modifications

## 0.1.0 — 2026-11-30 — Lot 1 : socle et référentiel

- **Socle** : authentification locale (Argon2id, TOTP obligatoire, anti-rejeu, verrouillage), cinq rôles (Administrateur,
  Finance, Commerce, Opérations, Direction), droits déclarés sur chaque route, journal d'audit en base et vers le SIEM,
  CSP stricte avec Trusted Types, SQLite ou PostgreSQL.
- **Clients** : identifiant = `data_stream.namespace` de Bleuet, raison sociale, statut, notes.
- **Catalogue** : services socles et options ; constructeur de champs (entier, décimal, liste, oui / non, durée ; bornes,
  défaut, quantité tarifée, lien vers une mesure de Bleuet) ; tarifs forfait, unitaire, paliers, tranches, ponctuel ;
  versions brouillon → publiée → retirée ; coûts prévisionnels ; dépendances et incompatibilités ; grille tarifaire
  CSV ; export et import JSON avec aperçu.
- **Contrats** : contrat initial et avenants (ajout seul), prix calculés en centimes, incohérences signalées, mise en
  vigueur sans double validation, différences entre versions, résiliation, statut « échu ».
- Jeu de démonstration fictif (`python -m app.cli demo`).
