# Architecture de SCOPE

```
Navigateur ──HTTPS──▶ Caddy (TLS, 8443, réseau frontend 192.168.251.16/28)
                        │ réseau backend 192.168.251.0/28 : aucun port de l'application publié
                        ▼
                     SCOPE (FastAPI, uvicorn, utilisateur 10001, système de fichiers en lecture seule)
                        └── SQLite (/data, volume) ou PostgreSQL ; graines TOTP chiffrées (AES-256-GCM)
```

Les plages réseau sont propres à SCOPE ; le réseau frontend de Bleuet (192.168.250.32/28) n'est jamais utilisé.

## Flux

| Flux | Sens | État |
|---|---|---|
| Navigateurs → SCOPE (HTTPS via Caddy) | entrant | lot 1 |
| SCOPE → Bleuet : lecture quotidienne des mesures (`GET /api/mesures/v1`, clé d'API de Bleuet au droit « Mesures pour SCOPE », HTTPS vérifié, sans redirection ni proxy d'environnement, défense SSRF) | sortant | lot 3 |
| Bleuet → SCOPE : lecture du contrat en vigueur (`GET /api/export/contrats`, clé d'API propre à Bleuet, sans prix ni coûts), après chaque mise en vigueur et à intervalle régulier | entrant | lot 2 |
| Journal d'audit → SIEM (JSON sur stdout, `event.dataset` = `scope.audit`) | sortant (collecte) | lot 1 |

## Authentification et droits

Comptes locaux (décision du 30/11/2026, OIDC plus tard) : mot de passe Argon2id (14 caractères, trois classes), TOTP
obligatoire avec anti-rejeu, verrouillage après 5 échecs (15 minutes), sessions de 30 minutes d'inactivité et 8 heures
au plus, cookie `__Host-` HttpOnly `SameSite=Strict`, jeton CSRF en en-tête, jeton renouvelé après la MFA.

| Rôle | Droits |
|---|---|
| Administrateur | tous, dont comptes et journal d'audit |
| Finance | clients, catalogue (écriture), contrats (saisie, mise en vigueur), coûts prévisionnels |
| Commerce | clients, contrats (saisie, mise en vigueur), catalogue en lecture sans les coûts |
| Opérations | lecture des clients, du catalogue (sans coûts) et des contrats |
| Direction | lecture de tout, coûts et journal d'audit compris |

## Modèle de données (lot 1)

| Table | Rôle |
|---|---|
| `clients` | `namespace` unique (= id client de Bleuet), raison sociale, statut, notes |
| `offres` | service socle ou option rattachée à un service ; code unique et définitif |
| `offre_versions` | brouillon → publiée (date d'effet, figée) → retirée ; champs, tarif, coûts prévisionnels, dépendances |
| `contrats` | référence unique, client, statut, résiliation |
| `contrat_versions` | contrat initial puis avenants ; dates, conditions, lignes chiffrées, totaux, différences ; ajout seul |
| `contrat_lignes` | lignes en table (intégrité : une version d'offre souscrite ne disparaît pas) |
| `contrat_documents` | PDF d'une version de contrat (contrat ou avenant signé, annexe) : nature, nom, taille, SHA-256, fichier chiffré, clé de document chiffrée, écart éventuel |
| `mesures`, `mesures_instant` | mesures reçues de Bleuet, par client et par jour (Go/jour, stockage, alertes, cas) et à l'instant (postes couverts) |
| `users`, `sessions`, `audit`, `settings` | socle |

## Documents des contrats

- **Stockage** : `<SCOPE_DATA_DIR>/documents/` sur le volume `scope_data`. Chaque PDF est chiffré en AES-256-GCM avec
  une clé propre ; l'AAD est le nom de stockage (aléatoire) : un fichier échangé avec un autre ne se déchiffre pas. La
  clé de document est chiffrée par la clé maître (AAD `doc:<id>`) et gardée en base (`crypto.SECRET_COLUMNS`).
  Supprimer la ligne détruit la clé : le fichier devient illisible même s'il n'a pas pu être effacé.
- **Contrôles du dépôt** : corps brut `application/pdf`, 20 Mo au plus (limite propre à cette route, dans l'application
  et dans Caddy ; 2 Mo partout ailleurs), signature `%PDF-` et marqueur `%%EOF`, nature cohérente avec la version
  (contrat signé pour la version 1, avenant signé ensuite), date de signature non future, 30 documents par version.
  Les métadonnées sont validées avant l'écriture du fichier ; un dépôt refusé ne laisse aucun fichier.
- **Lecture** : déchiffrement authentifié puis comparaison de l'empreinte SHA-256 du dépôt ; servi en pièce jointe avec
  `Content-Security-Policy: sandbox`, jamais affiché dans l'origine de SCOPE. Chaque téléchargement est journalisé.
- **Ajout seul** : un document d'une version en vigueur ou remplacée ne se supprime pas ; il s'**écarte** avec un motif
  et reste conservé. Seuls les documents d'un brouillon se suppriment (et disparaissent avec lui).
- **PDF généré** (`services/pdf.py`, ReportLab, licence BSD) : trame commune (en-tête de l'émetteur, sections, tableaux,
  encadrés, signatures, pied de page avec référence, date et pagination, filigrane « PROJET ») réutilisable pour les
  propositions commerciales. Tout texte saisi est échappé avant d'entrer dans un paragraphe ReportLab (aucun balisage
  injecté). Rien n'est stocké : l'exemplaire signé se dépose ensuite sur la version.

## Portefeuille

`services/portefeuille.py` calcule tout à la lecture (rien n'est stocké) :

- **Revenu récurrent mensuel** à une date : pour chaque contrat, la version dont la date d'effet est la plus récente à
  cette date (versions en vigueur et remplacées), sauf contrat résilié ou échu à cette date. Sommes de centimes déjà
  arrondis ligne par ligne ; aucune division de montant.
- **Évolution** : 12 points passés (fin de mois, aujourd'hui pour le mois en cours) et 6 points de **projection**, qui
  ne tiennent compte que de ce qui est signé (avenants à effet futur, résiliations datées, fins sans reconduction). Ce
  n'est pas une prévision commerciale.
- **À surveiller** : préavis (date de fin moins le préavis, si reconduction tacite), fins sans reconduction, exemplaires
  signés manquants, brouillons de plus de 30 jours, dépassements et sous-utilisations (au-delà de −50 %) tirés de
  `services/ecarts.py`, clients actifs sans contrat, mesures de Bleuet absentes depuis 7 jours.
- `GET /api/recherche` : clients, contrats et offres, filtrés par les droits du compte ; jokers `%` et `_` neutralisés.

## Interface

Modules ES sans framework ni build, DOM construit sans HTML. CSP : `default-src 'none'`, scripts et styles de même
origine, Trusted Types sans politique, aucune ressource tierce. Pas de documentation OpenAPI publiée par l'application.

Graphiques en SVG construits par `static/js/charts.js` (aucune bibliothèque) ; couleurs et thème clair ou sombre portés
par les variables de `app.css` (`html[data-theme]`), jamais par un style en ligne. La police IBM Plex Sans est servie
depuis `static/fonts/` (licence SIL OFL 1.1, texte joint).
