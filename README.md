# SCOPE

**S**ervice **C**ontracts, **O**ffers & **P**rofitability **E**ngine : la plateforme de gestion client de la division
Cyberdéfense. Elle détient les contrats et le catalogue des services managés, et calculera leur seuil de rentabilité à
partir des mesures de Bleuet. C'est une plateforme sœur de Bleuet, développée avec les mêmes règles.

Le cadrage complet (décisions, formules, plan par lots) est dans le document « Cadrage — plateforme de gestion client,
contrats et rentabilité ».

## État : lots 1 et 3, documents des contrats

| Lot | Contenu | État |
|---|---|---|
| 1 | Socle (authentification locale + TOTP, rôles, audit), clients, catalogue (constructeur de champs, tarifs, versions, coûts prévisionnels, grille, export / import), contrats (versions, avenants, prix, mise en vigueur, résiliation) | **livré** |
| 2 | Lien avec Bleuet : Bleuet lit le contrat en vigueur dans SCOPE (route en lecture, clé propre à Bleuet) ; contrats existants ressaisis dans SCOPE | mis de côté |
| 3 | Mesures de Bleuet : SCOPE lit chaque jour `GET /api/mesures/v1` de Bleuet (branche `scope-mesures` de Bleuet, à fusionner) ; écarts souscrit / mesuré par client | **livré côté SCOPE** |
| — | Documents des contrats : PDF du contrat ou de l'avenant généré par SCOPE (filigrane « PROJET » sur un brouillon), dépôt des exemplaires signés et des annexes, chiffrés sur le volume | **livré** (0.3.0) |
| — | Propositions commerciales (SLA, périmètre, livrables, comitologie…) générées en PDF, sur la même trame | à faire |
| — | Portefeuille (accueil : revenu récurrent, évolution et projection, échéances, points à surveiller), fiche client avec courbes, nouvelle interface (thème sombre, recherche globale) | **livré** (0.4.0) |
| — | Assistant d'intégration d'un client : fiche, services, conditions et contrat créés en une opération | **livré** (0.5.0) |
| 4 | Référentiel de coûts, répartition des coûts fixes, coût de revient, seuil, point mort, clôture mensuelle | à faire |
| 5 | Tableaux de bord, simulation d'offre, prévisions, fiche d'offre PDF | à faire |

## Démarrage rapide (développement)

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export SCOPE_DATA_DIR=/tmp/scope SCOPE_COOKIE_SECURE=false SCOPE_MASTER_KEY=$(python -m app.cli gen-key)
python -m app.cli demo                       # catalogue, clients et contrats FICTIFS
python -m app.cli create-admin prenom.nom    # mot de passe temporaire affiché une fois
uvicorn app.main:app --port 8000
```

Première connexion : mot de passe temporaire, enrôlement TOTP (application d'authentification), puis nouveau mot de passe.

## Production

Voir [docs/installation.md](docs/installation.md) : Docker ou Podman, Caddy en façade (TLS), utilisateur 10001, système de
fichiers en lecture seule, clé maître en secret, réseaux propres à SCOPE (jamais 192.168.250.32/28).

## Validation

```bash
cd backend
scripts/valider.sh            # ruff, ESLint, bandit, compose, suite SQLite (couverture ≥ 75 %), suite PostgreSQL
scripts/valider.sh --sans-pg
```

## Documentation

- [docs/architecture.md](docs/architecture.md) : composants, flux, modèle de données, règles de sécurité
- [docs/catalogue.md](docs/catalogue.md) : catalogue, constructeur de champs, tarification, contrats
- [docs/installation.md](docs/installation.md) : installation et exploitation

Licence propriétaire, usage interne seulement, © 2026 Tikal (voir [LICENSE](LICENSE)).
