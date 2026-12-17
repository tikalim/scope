# Installation et exploitation

## Prérequis

Docker (docker compose) ou Podman (podman compose). Un certificat TLS de votre PKI pour le nom d'accès à SCOPE.

## Installation

```bash
git clone https://github.com/tikalim/scope && cd scope
cp .env.example .env                     # plages réseau propres à SCOPE (jamais 192.168.250.32/28)
# Clé maître (32 octets en base64), lisible par l'utilisateur 10001 du conteneur seulement
python3 -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())" > deploy/secrets/scope_master_key
sudo chown 10001:10001 deploy/secrets/scope_master_key && sudo chmod 400 deploy/secrets/scope_master_key
cp /chemin/scope.crt /chemin/scope.key deploy/certs/
docker compose up -d --build
docker compose exec app python -m app.cli create-admin prenom.nom
```

Podman sans root : `podman unshare chown 10001:10001 deploy/secrets/scope_master_key`. Hôte SELinux : ajouter `:Z` aux
montages ou étiqueter les fichiers.

SCOPE écoute par défaut sur `127.0.0.1:8444` (`SCOPE_BIND`, `SCOPE_PORT`), pour ne pas gêner Bleuet (8443) sur le même hôte.

## PostgreSQL (facultatif)

Créer un fichier secret `scope_database_url` (par exemple `postgresql://scope:…@hote:5432/scope?sslmode=verify-full`),
le déclarer dans `docker-compose.yml` comme `scope_master_key`. Sans lui, SCOPE utilise SQLite dans le volume `scope_data`.

## Sauvegarde

Le volume `scope_data` (SQLite, et les documents chiffrés dans `documents/`) ou la base PostgreSQL **et** le volume, **et**
la clé maître : sans elle, les graines TOTP et les documents des contrats sont illisibles. Sauvegarder la base et le
dossier `documents/` ensemble (au même instant) : un fichier sans sa ligne en base, ou l'inverse, est perdu. Ne jamais
stocker la clé avec la sauvegarde de la base.

## Journaux

JSON sur la sortie standard. L'audit porte `event.dataset` = `scope.audit` et l'identifiant de requête (`X-Request-ID`).

## Limites connues du lot 1

- Image non construite ni testée dans un environnement Docker réel au moment de la livraison (validation faite par les
  suites SQLite et PostgreSQL et un parcours navigateur sur un serveur de développement).
- Pas de rotation de la clé maître en ligne de commande (la liste des colonnes chiffrées est prête : `crypto.SECRET_COLUMNS`).
