# CLAUDE.md — SCOPE

Consignes pour Claude sur ce dépôt. Réponses, interface, messages, commentaires et documentation : **en français**.

## Le produit

- **SCOPE** (Service Contracts, Offers & Profitability Engine) : clients, catalogue de services managés, contrats, et
  (lots suivants) coût de revient et seuil de rentabilité à partir des mesures de **Bleuet** (dépôt `tikalim/norn`).
- SCOPE est **maître du contrat**. Bleuet vient lire le contrat en vigueur chez SCOPE (lot 2) : tous les flux de Bleuet
  restent sortants. SCOPE ne remplit que le contrat, pas le raccordement technique. Pas de reprise automatique des
  contrats existants de Bleuet : ils sont ressaisis dans SCOPE.
- L'identifiant d'un client est son `data_stream.namespace`, le même que l'id_client de Bleuet. Il ne change jamais.
- Licence propriétaire, usage interne seulement, © 2026 Tikal. Ne jamais reprendre de code sous licence copyleft.
- Le cadrage (document « Cadrage — plateforme de gestion client, contrats et rentabilité ») fait foi pour les choix.

## Règles non négociables

1. **Sécurisé par conception** (mêmes règles que Bleuet).
   - Toute entrée est validée côté serveur : modèles Pydantic (`extra="forbid"`), puis validation métier dans
     `app/services` (listes blanches, bornes, types stricts).
   - Côté navigateur, le DOM se construit avec `h()` et `textContent` ; jamais d'écriture HTML (CSP avec Trusted Types
     sans politique, ESLint `no-unsanitized`).
2. **Secrets** : chiffrés avec `box().encrypt(v, "<préfixe>:<id>")` (AAD par enregistrement), jamais renvoyés au
   navigateur, déclarés dans `crypto.SECRET_COLUMNS` (ou `SECRET_SETTINGS` pour un réglage) pour la rotation.
3. **Droits** : chaque route de l'API déclare son droit par `need("<droit>")` (`core/rbac.py`) ;
   `tests/test_rbac.py` échoue sinon. Coûts prévisionnels visibles seulement avec `couts.read`.
4. **Argent** : centimes entiers, quantités en `Decimal` stockées en chaînes, un seul arrondi (au centime, moitié vers le
   haut) par ligne. Jamais de flottant dans un calcul de prix.
5. **Ajout seul** : une version d'offre publiée et une version de contrat en vigueur ne se modifient jamais ; on crée une
   nouvelle version (ou un avenant). Pas de double validation (décision du 30/11/2026).
6. **Données réelles** : démo, tests et captures n'utilisent que des données fictives. `deploy/secrets/` n'est jamais
   versionné.
7. **Déploiement** : compatible Podman et Docker, utilisateur 10001, système de fichiers en lecture seule, Caddy en
   façade. Le conteneur n'est **jamais** sur le réseau 192.168.250.32/28 (`tests/test_deploy.py`).
8. **Branches** : une fonctionnalité demandée « dans une branche » n'arrive sur `main` que sur demande explicite.

## Organisation

| Dossier | Contenu |
|---|---|
| `backend/app/api/` | routes (`auth`, `admin`, `business`), déclarées dans `api/routers.py` ; docstring sur chaque route |
| `backend/app/services/` | logique métier sans HTTP : `fields` (constructeur de champs), `pricing`, `catalogue`, `contrats`, `clients`, `bleuet` (liaison, relève), `ecarts` (souscrit / mesuré), `documents`, `pdf`, `portefeuille` (vue d'ensemble, recherche), `onboarding` (assistant : aperçu sans écriture, création en une transaction), `demo` |
| `backend/app/core/` | `config`, `db` (SQLite ou PostgreSQL), `pg` (traduction, reprise de Bleuet), `security`, `rbac`, `crypto`, `audit`, `csvsafe` |
| `backend/static/` | modules ES sans framework ni build : `app` (coque, thème, recherche), `accueil`, `charts` (SVG), `dom` (`h()`, `s()`, `dataTable`) ; thème clair et sombre par variables CSS |
| `backend/tests/` | pytest ; comptes connectés par le vrai parcours (mot de passe, TOTP) |
| `docs/` | architecture, catalogue et contrats, installation |

## Commandes

```bash
cd backend
python -m pytest -q                         # suite SQLite
SCOPE_TEST_DATABASE_URL=postgresql://… python -m pytest -q   # suite PostgreSQL
scripts/valider.sh                          # validation complète (--sans-pg, --rapide)
npm run lint                                # ESLint du frontend
```

## Pièges connus

- **`connect()` valide la transaction sur `HTTPException`** (audit des refus, compteurs d'échecs). Une
  `CatalogueError` (services) annule tout. Toujours valider **avant** d'écrire.
- **PostgreSQL** : le SQL est écrit pour SQLite et traduit par `core/pg.py` (`?`, `INSERT OR …`, `LIKE` → `ILIKE`).
  Éviter les noms réservés (`user`).
- **Tests** : remettre `last_totp_step = 0` avant un nouveau code TOTP (anti-rejeu) ; les limiteurs de débit sont vidés
  entre les tests.
- **CSV** : chaque cellule passe par `core/csvsafe.csv_cell`, séparateur `;`, UTF-8 avec BOM.

## Style des réponses

- En français. Résumer ce qui change pour l'utilisateur, sans détailler les étapes de travail.
- Donner les limites réelles (non testé en environnement réel, valeur estimée…), sans enjoliver.
