# Journal des modifications

## 0.2.0 — 2026-11-30 — Lot 3 : mesures de Bleuet

- **Liaison avec Bleuet** (Administration) : adresse, clé d'API de Bleuet (chiffrée, jamais réaffichée, ressaisie exigée
  si l'adresse ou l'AC change), AC privée ; relève quotidienne des 7 derniers jours clos, ou à la demande.
- Appel durci : HTTPS vérifié, aucune redirection, aucun proxy d'environnement, défense SSRF, réponse bornée ; valeurs
  reçues normalisées (jamais de flottant gardé, valeurs hostiles neutralisées).
- **Fiche client** : mesures par jour (Go/jour, stockage, alertes, cas) et postes couverts ; écarts entre souscrit et
  mesuré pour chaque paramètre lié à une mesure, avec tolérance et dépassement.
- Côté Bleuet : branche `scope-mesures` (route `GET /api/mesures/v1`, droit « Mesures pour SCOPE », relevé de nuit de
  la volumétrie), non fusionnée.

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
