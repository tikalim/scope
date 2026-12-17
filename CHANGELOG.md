# Journal des modifications

## 0.5.0 — 2026-12-17 — Assistant d'intégration d'un client

- **Intégrer un client** (menu, page Clients, accueil vide) : quatre étapes — client (nouveau ou existant, référence
  de contrat proposée), services et options avec leurs paramètres et remises, conditions (date d'effet, durée, date de
  fin calculée, reconduction, préavis), récapitulatif chiffré. Le prix se met à jour pendant la saisie ; chaque étape
  est validée par le serveur sans rien écrire.
- La création se fait **en une seule opération** : fiche client, contrat et première version, en préparation ou
  directement en vigueur (droit `contrats.vigueur`). Une erreur n'écrit rien : ni client sans contrat, ni contrat vide.
- Écran de fin : ouvrir le contrat, télécharger le PDF, et la suite (signature, dépôt de l'exemplaire signé,
  vérification de l'identifiant dans Bleuet). Le raccordement technique reste dans Bleuet.
- Nouvelles routes : `GET /api/onboarding/reference`, `POST /api/onboarding/apercu`, `POST /api/onboarding`
  (`contrats.write` ; `clients.write` pour un nouveau client).

## 0.4.0 — 2026-12-17 — Portefeuille et nouvelle interface

- **Portefeuille** (nouvelle page d'accueil) : revenu récurrent mensuel et annuel, évolution sur 12 mois et projection
  sur 6 mois d'après les contrats signés, revenu à sécuriser, poids du premier client, répartition par client et par
  service, contrats par statut, derniers mouvements (contrats, avenants, résiliations avec leur effet sur le récurrent).
- **À surveiller**, filtrable par public (commerce, pilotage du service, suivi des contrats) : limites de préavis et
  fins de contrat à moins de 6 mois, exemplaires signés manquants, brouillons de plus de 30 jours, dépassements et
  fortes sous-utilisations (souscrit / mesuré), clients actifs sans contrat, mesures de Bleuet absentes depuis 7 jours.
  Frise des échéances des 6 prochains mois.
- **Fiche client** refondue : indicateurs du client, jauges souscrit / mesuré, courbes des mesures de Bleuet sur
  30 jours (avec la ligne du souscrit), valeurs à l'instant, détail par jour repliable.
- **Interface** : navigation latérale, thème clair et sombre (suit le système, bascule mémorisée dans le navigateur),
  recherche globale (Ctrl K : clients, contrats, offres, pages), tableaux triables et filtrables, filtres par statut
  des contrats, dates au format français, états vides guidés, mise en page adaptée aux petits écrans et à l'impression.
  Police IBM Plex Sans servie par l'application (licence SIL OFL 1.1, aucune ressource tierce).
- Nouvelles routes : `GET /api/portefeuille` (`contrats.read`), `GET /api/recherche` (résultats selon les droits).
- Jeu de démonstration enrichi : 7 clients fictifs, 8 contrats (avenant, résiliation, fin sans reconduction, effet
  futur), exemplaires signés, mesures de Bleuet simulées sur 30 jours.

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
