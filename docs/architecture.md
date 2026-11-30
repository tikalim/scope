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
| `mesures`, `mesures_instant` | mesures reçues de Bleuet, par client et par jour (Go/jour, stockage, alertes, cas) et à l'instant (postes couverts) |
| `users`, `sessions`, `audit`, `settings` | socle |

## Interface

Modules ES sans framework ni build, DOM construit sans HTML. CSP : `default-src 'none'`, scripts et styles de même
origine, Trusted Types sans politique, aucune ressource tierce. Pas de documentation OpenAPI publiée par l'application.
