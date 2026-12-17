# Journal des modifications

## 0.3.0 — 2026-12-17 — Documents des contrats

- **PDF généré** pour chaque version de contrat (contrat initial ou avenant) : parties, durée et conditions, services
  souscrits (paramètres, remises, prix), totaux, modifications de l'avenant, signatures ; filigrane « PROJET » sur un
  brouillon. Trame commune réutilisable pour les propositions commerciales. Émetteur réglé dans Administration.
- **Dépôt des PDF** signés et des annexes sur une version : chiffrés sur le volume (clé propre à chaque document,
  elle-même chiffrée par la clé maître), empreinte SHA-256 revérifiée à chaque lecture, 20 Mo au plus, téléchargement
  journalisé. Ajout seul : hors brouillon, un document s'écarte avec un motif, il ne s'efface pas.
- **Mesures de Bleuet rafraîchies** (format 2, Bleuet 3.3.1) : Go/jour estimés, événements collectés, intégrations
  actives, postes vus, alertes Elastic par gravité et **alertes des plateformes d'éditeurs** par plateforme, cas ; à
  l'instant : stockage, postes couverts, **comptes actifs** (Active Directory, Entra ID), **intégrations raccordées**.
  Nouvelles mesures liables au catalogue (événements, intégrations actives, alertes des éditeurs ; hôtes et comptes
  désormais mesurés) ; état « non attribuable » ; le format 1 reste accepté.
- Limite de corps portée à 21 Mo pour la seule route de dépôt (application et Caddy).
- Nouvelle dépendance : ReportLab 5.1.3 (BSD), avec Pillow et charset-normalizer.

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
