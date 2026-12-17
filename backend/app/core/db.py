"""Base de données : SQLite par défaut, PostgreSQL si ``SCOPE_DATABASE_URL`` est fourni (app/core/pg.py).

Un seul code SQL, écrit pour SQLite et traduit pour PostgreSQL. Schéma créé au démarrage ; les migrations sont additives et
idempotentes (``_migrations``), jamais destructrices.

Règle de conception : tout ce qui sert à un calcul financier est daté et en ajout seul. Une version de contrat en vigueur
ou une version d'offre publiée ne se modifie plus ; on en crée une nouvelle.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from fastapi import HTTPException

from app.core.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  pw_hash TEXT,
  role TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  must_change_pw INTEGER NOT NULL DEFAULT 1,
  mfa_enabled INTEGER NOT NULL DEFAULT 0,
  totp_secret TEXT,
  last_totp_step INTEGER NOT NULL DEFAULT 0,
  failed INTEGER NOT NULL DEFAULT 0,
  locked_until REAL NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  created_by TEXT,
  last_login REAL
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created REAL NOT NULL,
  last_seen REAL NOT NULL,
  csrf TEXT NOT NULL,
  mfa_ok INTEGER NOT NULL DEFAULT 0,
  ip TEXT,
  ua TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
-- Journal d'audit en ajout seul (aucune route ne le modifie) ; chaque ligne part aussi vers le SIEM (journal scope.audit)
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY,
  ts REAL NOT NULL,
  username TEXT,
  ip TEXT,
  action TEXT NOT NULL,
  outcome TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '{}',
  rid TEXT,
  ua TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts);
CREATE TABLE IF NOT EXISTS clients (
  id INTEGER PRIMARY KEY,
  namespace TEXT NOT NULL UNIQUE,
  raison_sociale TEXT NOT NULL,
  statut TEXT NOT NULL DEFAULT 'actif',
  notes TEXT NOT NULL DEFAULT '',
  cree_par TEXT NOT NULL,
  cree_le REAL NOT NULL,
  maj_par TEXT,
  maj_le REAL
);
-- Catalogue : un service socle (kind = 'service') ou une option rattachée à un service (kind = 'option', service_id)
CREATE TABLE IF NOT EXISTS offres (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  code TEXT NOT NULL UNIQUE,
  service_id INTEGER REFERENCES offres(id),
  libelle TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  cree_par TEXT NOT NULL,
  cree_le REAL NOT NULL,
  maj_par TEXT,
  maj_le REAL
);
-- Versions d'une offre : brouillon (modifiable) → publiée (figée, date d'effet) → retirée de la vente (reste valable
-- pour les contrats qui l'ont souscrite)
CREATE TABLE IF NOT EXISTS offre_versions (
  id INTEGER PRIMARY KEY,
  offre_id INTEGER NOT NULL REFERENCES offres(id) ON DELETE CASCADE,
  numero INTEGER NOT NULL,
  etat TEXT NOT NULL,
  date_effet TEXT,
  champs TEXT NOT NULL DEFAULT '[]',
  tarif TEXT NOT NULL DEFAULT '{}',
  cout_prevu TEXT NOT NULL DEFAULT '[]',
  dependances TEXT NOT NULL DEFAULT '[]',
  incompatibilites TEXT NOT NULL DEFAULT '[]',
  note TEXT NOT NULL DEFAULT '',
  cree_par TEXT NOT NULL,
  cree_le REAL NOT NULL,
  maj_par TEXT,
  maj_le REAL,
  publie_par TEXT,
  publie_le REAL,
  retire_par TEXT,
  retire_le REAL,
  UNIQUE (offre_id, numero)
);
CREATE TABLE IF NOT EXISTS contrats (
  id INTEGER PRIMARY KEY,
  client_id INTEGER NOT NULL REFERENCES clients(id),
  reference TEXT NOT NULL UNIQUE,
  statut TEXT NOT NULL DEFAULT 'brouillon',
  cree_par TEXT NOT NULL,
  cree_le REAL NOT NULL,
  date_resiliation TEXT,
  motif_resiliation TEXT,
  resilie_par TEXT,
  resilie_le REAL
);
CREATE INDEX IF NOT EXISTS idx_contrats_client ON contrats(client_id);
-- Versions d'un contrat : la version 1 est le contrat initial, les suivantes des avenants. Ajout seul une fois en vigueur.
CREATE TABLE IF NOT EXISTS contrat_versions (
  id INTEGER PRIMARY KEY,
  contrat_id INTEGER NOT NULL REFERENCES contrats(id) ON DELETE CASCADE,
  numero INTEGER NOT NULL,
  etat TEXT NOT NULL,
  date_debut TEXT,
  date_fin TEXT,
  reconduction INTEGER NOT NULL DEFAULT 1,
  preavis_mois INTEGER NOT NULL DEFAULT 3,
  lignes TEXT NOT NULL DEFAULT '[]',
  totaux TEXT NOT NULL DEFAULT '{}',
  differences TEXT NOT NULL DEFAULT '[]',
  origine TEXT NOT NULL DEFAULT 'saisie',
  note TEXT NOT NULL DEFAULT '',
  saisi_par TEXT NOT NULL,
  saisi_le REAL NOT NULL,
  maj_par TEXT,
  maj_le REAL,
  vigueur_par TEXT,
  vigueur_le REAL,
  UNIQUE (contrat_id, numero)
);
-- Lignes d'une version de contrat, en table pour l'intégrité : une version d'offre souscrite ne peut pas disparaître,
-- et « quels contrats utilisent cette version » se lit sans parcourir le JSON
CREATE TABLE IF NOT EXISTS contrat_lignes (
  version_id INTEGER NOT NULL REFERENCES contrat_versions(id) ON DELETE CASCADE,
  rang INTEGER NOT NULL,
  offre_version_id INTEGER NOT NULL REFERENCES offre_versions(id),
  PRIMARY KEY (version_id, rang)
);
CREATE INDEX IF NOT EXISTS idx_contrat_lignes_offre ON contrat_lignes(offre_version_id);
-- Documents d'une version de contrat (PDF signés, annexes) : fichier chiffré sur le volume (services/documents.py), clé de
-- document chiffrée par la clé maître. Ajout seul hors brouillon : un document se marque « écarté », il ne s'efface pas.
CREATE TABLE IF NOT EXISTS contrat_documents (
  id INTEGER PRIMARY KEY,
  contrat_id INTEGER NOT NULL REFERENCES contrats(id) ON DELETE CASCADE,
  version_id INTEGER NOT NULL REFERENCES contrat_versions(id) ON DELETE CASCADE,
  nature TEXT NOT NULL,
  nom TEXT NOT NULL,
  taille INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  fichier TEXT NOT NULL UNIQUE,
  cle_enc TEXT NOT NULL,
  date_signature TEXT,
  note TEXT NOT NULL DEFAULT '',
  depose_par TEXT NOT NULL,
  depose_le REAL NOT NULL,
  ecarte_par TEXT,
  ecarte_le REAL,
  motif_ecart TEXT
);
CREATE INDEX IF NOT EXISTS idx_contrat_documents_contrat ON contrat_documents(contrat_id);
CREATE INDEX IF NOT EXISTS idx_contrat_documents_version ON contrat_documents(version_id);
-- Mesures reçues de Bleuet (lot 3) : par client et par jour UTC ; la dernière lecture d'un jour remplace la précédente
CREATE TABLE IF NOT EXISTS mesures (
  client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
  jour TEXT NOT NULL,
  mesure TEXT NOT NULL,
  valeur TEXT,
  etat TEXT NOT NULL,
  raison TEXT,
  detail TEXT,
  recu_le REAL NOT NULL,
  PRIMARY KEY (client_id, jour, mesure)
);
CREATE INDEX IF NOT EXISTS idx_mesures_jour ON mesures(jour);
-- Mesures à l'instant (postes couverts) : une ligne par client et par mesure
CREATE TABLE IF NOT EXISTS mesures_instant (
  client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
  mesure TEXT NOT NULL,
  valeur TEXT,
  detail TEXT,
  releve_le TEXT,
  recu_le REAL NOT NULL,
  PRIMARY KEY (client_id, mesure)
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
"""


def is_pg() -> bool:
    return bool(settings.database_url)


def integrity_errors() -> tuple:
    """Exceptions de contrainte (unicité, clé étrangère) des deux moteurs."""
    if is_pg():
        from app.core import pg
        return (sqlite3.IntegrityError, pg.IntegrityError)
    return (sqlite3.IntegrityError,)


@contextmanager
def connect():
    """Connexion à la base ; validée en fin de bloc, annulée sur erreur.

    Une ``HTTPException`` (refus métier volontaire) valide la transaction, pour garder les lignes d'audit des refus et
    les compteurs d'échecs de connexion. Conséquence : une route valide tout **avant** d'écrire."""
    if is_pg():
        from app.core import pg
        p = pg.pool(settings.database_url, settings.db_pool_max)
        raw = p.getconn()
        con = pg.Connection(raw)
        try:
            yield con
            raw.commit()
        except HTTPException:
            raw.commit()
            raise
        except Exception:
            raw.rollback()
            raise
        finally:
            p.putconn(raw)
        return
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(settings.db_path, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        yield con
        con.commit()
    except HTTPException:
        con.commit()
        raise
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _migrations(con) -> None:
    """Migrations additives et idempotentes (colonnes ajoutées après la première version du schéma)."""
    cols = {r["name"] for r in con.execute("PRAGMA table_info(mesures_instant)")}
    if "etat" not in cols:          # 0.3.0 : format 2 de Bleuet (état et raison des valeurs à l'instant)
        con.execute("ALTER TABLE mesures_instant ADD COLUMN etat TEXT")
    if "raison" not in cols:
        con.execute("ALTER TABLE mesures_instant ADD COLUMN raison TEXT")


def init_db() -> None:
    with connect() as con:
        if not is_pg():
            con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        _migrations(con)


def get_setting(con, key: str, default: str | None = None) -> str | None:
    row = con.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default
