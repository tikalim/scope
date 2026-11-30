"""PostgreSQL : couche de compatibilité avec le code SQL de SCOPE (écrit pour SQLite).

SCOPE garde un seul code SQL. Quand une base PostgreSQL est configurée (``SCOPE_DATABASE_URL``),
``app.core.db.connect()`` renvoie une connexion de ce module, qui se comporte comme une connexion ``sqlite3`` :

- **requêtes** : paramètres ``?`` → ``%s`` (hors chaînes et commentaires), ``%`` littéraux protégés ;
  ``INSERT OR IGNORE`` → ``ON CONFLICT DO NOTHING`` ; ``INSERT OR REPLACE`` → ``ON CONFLICT (clé primaire) DO UPDATE`` ;
  ``LIKE`` → ``ILIKE`` (SQLite ignore la casse) ; ``PRAGMA table_info`` → catalogue ; autres ``PRAGMA`` ignorés ;
- **schéma** : ``INTEGER PRIMARY KEY`` → ``BIGSERIAL``, ``INTEGER`` → ``BIGINT``, ``REAL`` → ``DOUBLE PRECISION``,
  ``BLOB`` → ``BYTEA`` ; ``executescript`` découpe le script en instructions ;
- **résultats** : lignes accessibles par nom et par position (comme ``sqlite3.Row``), ``lastrowid`` (``RETURNING id``
  ajouté aux insertions dans une table à identifiant automatique ; séquence recalée après une insertion d'identifiant
  explicite), ``NUMERIC`` rendu en ``int``/``float``, booléens Python écrits en 0/1 ;
- **erreurs** : chaque écriture est protégée par un point de sauvegarde, de sorte qu'une erreur interceptée (doublon…)
  n'interrompt pas la transaction, comme avec SQLite ;
- **fonctions** : ``json_extract(texte, '$[0]' | '$.a.b')``, ``round(double precision, int)`` créées à l'initialisation.

Repris du moteur NORN (Bleuet, même auteur, © Tikal) et adapté à SCOPE.

Connexions : réserve (``psycopg_pool``) ; TLS selon ``sslmode`` de l'adresse (``verify-full`` recommandé hors réseau
interne) ; le mot de passe n'est jamais journalisé.
"""
from __future__ import annotations

import functools
import re
import threading
from decimal import Decimal

import psycopg
from psycopg import sql as psql
from psycopg.adapt import Dumper, Loader

IntegrityError = psycopg.IntegrityError
Error = psycopg.Error

_pool = None
_pool_lock = threading.Lock()
_catalog: dict[str, dict] = {}
_catalog_lock = threading.Lock()


# ---------------------------------------------------------------- types
class _BoolAsInt(Dumper):
    """Les colonnes « booléennes » de SCOPE sont des entiers (SQLite) : True/False écrits 1/0."""
    oid = psycopg.adapters.types["int8"].oid

    def dump(self, obj):
        return b"1" if obj else b"0"


class _NumericLoader(Loader):
    """SUM/AVG renvoient NUMERIC : entier si possible, sinon flottant (comme SQLite)."""
    def load(self, data):
        t = bytes(data).decode()
        return float(Decimal(t)) if any(c in t for c in ".eEN") else int(t)


def configure(conn: psycopg.Connection) -> None:
    conn.adapters.register_dumper(bool, _BoolAsInt)
    conn.adapters.register_loader("numeric", _NumericLoader)


class Row:
    """Ligne accessible par nom, par position, ``keys()`` et ``dict(row)`` (comme ``sqlite3.Row``)."""
    __slots__ = ("_v", "_k", "_i")

    def __init__(self, values, keys, index):
        self._v, self._k, self._i = values, keys, index

    def __getitem__(self, k):
        if isinstance(k, str):
            return self._v[self._i[k]]
        return self._v[k]

    def keys(self):
        return list(self._k)

    def __iter__(self):
        return iter(self._v)

    def __len__(self):
        return len(self._v)

    def __eq__(self, other):
        try:
            return tuple(self._v) == tuple(other)
        except TypeError:
            return False

    def __hash__(self):
        return hash(tuple(self._v))

    def __repr__(self):
        return f"Row({dict(zip(self._k, self._v, strict=False))})"


def row_factory(cursor):
    desc = cursor.description or []
    keys = [d.name for d in desc]
    index = {k: i for i, k in enumerate(keys)}
    return lambda values: Row(values, keys, index)


# ---------------------------------------------------------------- découpage du SQL (chaînes, identifiants, commentaires)
def _scan(sql: str):
    """Segments (code, texte) : code hors chaînes, identifiants entre guillemets et commentaires."""
    out, i, n, start = [], 0, len(sql), 0
    while i < n:
        c = sql[i]
        if c in "'\"":
            if start < i:
                out.append((True, sql[start:i]))
            j = i + 1
            while j < n:
                if sql[j] == c:
                    if j + 1 < n and sql[j + 1] == c:
                        j += 2
                        continue
                    break
                j += 1
            out.append((False, sql[i:j + 1]))
            i = start = j + 1
        elif c == "-" and sql.startswith("--", i):
            if start < i:
                out.append((True, sql[start:i]))
            j = sql.find("\n", i)
            j = n if j < 0 else j
            out.append((False, sql[i:j]))
            i = start = j
        elif c == "/" and sql.startswith("/*", i):
            if start < i:
                out.append((True, sql[start:i]))
            j = sql.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append((False, sql[i:j]))
            i = start = j
        else:
            i += 1
    if start < n:
        out.append((True, sql[start:]))
    return out


def split_script(script: str) -> list[str]:
    """Instructions d'un script (points-virgules hors chaînes et commentaires)."""
    stmts, cur = [], []
    for code, part in _scan(script):
        if not code:
            if not part.startswith(("--", "/*")):
                cur.append(part)
            continue
        pieces = part.split(";")
        for k, p in enumerate(pieces):
            cur.append(p)
            if k < len(pieces) - 1:
                s = "".join(cur).strip()
                if s:
                    stmts.append(s)
                cur = []
    s = "".join(cur).strip()
    if s:
        stmts.append(s)
    return stmts


_TYPES = [
    (re.compile(r"\b(\w+)\s+INTEGER\s+PRIMARY\s+KEY(?:\s+AUTOINCREMENT)?\b", re.I), r"\1 BIGSERIAL PRIMARY KEY"),
    (re.compile(r"\bAUTOINCREMENT\b", re.I), ""),
    (re.compile(r"\bWITHOUT\s+ROWID\b", re.I), ""),
    (re.compile(r"\bCOLLATE\s+NOCASE\b", re.I), ""),
    (re.compile(r"\bINTEGER\b", re.I), "BIGINT"),
    (re.compile(r"\bREAL\b", re.I), "DOUBLE PRECISION"),
    (re.compile(r"\bBLOB\b", re.I), "BYTEA"),
]
_DDL = re.compile(r"^\s*(CREATE\s+TABLE|ALTER\s+TABLE)", re.I)
_PRAGMA_TI = re.compile(r"^\s*PRAGMA\s+table_info\s*\(\s*['\"]?(\w+)['\"]?\s*\)\s*;?\s*$", re.I)
_PRAGMA = re.compile(r"^\s*PRAGMA\b", re.I)
_INSERT = re.compile(r"^\s*INSERT\s+(?:OR\s+(IGNORE|REPLACE)\s+)?INTO\s+(\w+)\s*(\(([^)]*)\))?", re.I)
_LIKE = re.compile(r"\bLIKE\b", re.I)
_IDENT = re.compile(r"[a-z_][a-z0-9_]{0,62}")
_IS_NOT_PARAM = re.compile(r"\bIS\s+NOT\s+\?", re.I)
_IS_PARAM = re.compile(r"\bIS\s+\?", re.I)


@functools.lru_cache(maxsize=4096)
def translate(sql: str) -> tuple[str, str | None, str | None, str | None, tuple]:
    """(sql PostgreSQL, type d'insertion « ignore »|« replace »|« insert »|None, table, PRAGMA table_info, colonnes)."""
    m = _PRAGMA_TI.match(sql)
    if m:
        return "", None, None, m.group(1).lower(), ()
    if _PRAGMA.match(sql):
        return "", None, None, None, ()
    ddl = bool(_DDL.match(sql))
    parts = []
    for code, part in _scan(sql):
        part = part.replace("%", "%%")          # psycopg lit toute la requête : « % » littéral doublé, chaînes comprises
        if code:
            part = _IS_NOT_PARAM.sub("IS DISTINCT FROM ?", part)       # « IS ? » : comparaison tolérant NULL
            part = _IS_PARAM.sub("IS NOT DISTINCT FROM ?", part)
            part = part.replace("?", "%s")
            if ddl:
                for rx, rep in _TYPES:
                    part = rx.sub(rep, part)
            else:
                part = _LIKE.sub("ILIKE", part)
        parts.append(part)
    out = "".join(parts).strip().rstrip(";")
    kind = table = None
    cols: tuple = ()
    mi = _INSERT.match(out)
    if mi:
        kind = (mi.group(1) or "insert").lower()
        table = mi.group(2).lower()
        cols = tuple(c.strip().strip('"').lower() for c in (mi.group(4) or "").split(",") if c.strip())
        out = re.sub(r"^\s*INSERT\s+OR\s+(IGNORE|REPLACE)\s+INTO", "INSERT INTO", out, count=1, flags=re.I)
        if kind == "ignore" and not re.search(r"\bON\s+CONFLICT\b", out, re.I):
            out += " ON CONFLICT DO NOTHING"
    return out, kind, table, None, cols


# ---------------------------------------------------------------- catalogue (identifiants automatiques, clés primaires)
def _replace_clause(info: dict, cols: tuple) -> str:
    """INSERT OR REPLACE : conflit sur la clé primaire, colonnes fournies mises à jour."""
    target = info["pk"]
    upd = [c for c in cols if c not in target]
    if not all(_IDENT.fullmatch(c) for c in (*target, *upd)):   # noms du catalogue et du code, jamais d'une saisie
        raise ValueError("Nom de colonne inattendu dans INSERT OR REPLACE")
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in upd)
    return f" ON CONFLICT ({', '.join(target)}) " + (f"DO UPDATE SET {sets}" if upd else "DO NOTHING")  # nosec B608  # identifiants validés


def _table_info(raw, table: str, ns: str = "main") -> dict:
    key = f"{ns}.{table}"
    with _catalog_lock:
        hit = _catalog.get(key)
    if hit is not None:
        return hit
    cols = [r[0] for r in raw.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() "
                                      "AND table_name = %s ORDER BY ordinal_position", (table,))]
    qual = raw.execute("SELECT current_schema()").fetchone()[0] + "." + table
    serial = raw.execute("SELECT pg_get_serial_sequence(%s, 'id')", (qual,)).fetchone()[0] if "id" in cols else None
    pk = [r[0] for r in raw.execute(
        "SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
        "WHERE i.indrelid = %s::regclass AND i.indisprimary ORDER BY array_position(i.indkey, a.attnum)", (qual,))] if cols else []
    info = {"cols": cols, "serial": serial, "pk": pk}
    with _catalog_lock:
        _catalog[key] = info
    return info


def forget_catalog() -> None:
    with _catalog_lock:
        _catalog.clear()


class Cursor:
    def __init__(self, cur=None, rows=None, lastrowid=None):
        self._c, self._rows, self.lastrowid = cur, rows, lastrowid
        self.rowcount = cur.rowcount if cur is not None else (len(rows) if rows is not None else -1)

    def fetchone(self):
        if self._rows is not None:
            return self._rows.pop(0) if self._rows else None
        return self._c.fetchone() if self._c is not None and self._c.description else None

    def fetchall(self):
        if self._rows is not None:
            r, self._rows = self._rows, []
            return r
        return self._c.fetchall() if self._c is not None and self._c.description else []

    def __iter__(self):
        return iter(self.fetchall())

    @property
    def description(self):
        return self._c.description if self._c is not None else None


class Connection:
    """Connexion PostgreSQL au comportement d'une connexion ``sqlite3`` (voir l'en-tête du module)."""

    def __init__(self, raw: psycopg.Connection, ns: str = "main"):
        self.raw = raw
        self.ns = ns                      # espace du cache du catalogue (base principale)
        self._sp = 0
        self.row_factory = None          # attribut sqlite3 (sans effet)

    def _in_tx(self) -> bool:
        return not self.raw.autocommit or self.raw.info.transaction_status != psycopg.pq.TransactionStatus.IDLE

    # --- exécution
    def execute(self, sql: str, params=()):
        q, kind, table, pragma, cols = translate(sql)
        if pragma:
            rows = [Row((r[0], r[1]), ["name", "type"], {"name": 0, "type": 1}) for r in self.raw.execute(
                "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = %s "
                "ORDER BY ordinal_position", (pragma,))]
            return Cursor(rows=rows)
        if not q:
            return Cursor(rows=[])
        info = _table_info(self.raw, table, self.ns) if table else None
        if kind == "replace" and info:
            q += _replace_clause(info, cols)
        returning = bool(kind and info and info["serial"] and not re.search(r"\bRETURNING\b", q, re.I))
        if returning:
            q += " RETURNING id"
        write = (bool(kind) or re.match(r"^\s*(UPDATE|DELETE|ALTER|CREATE|DROP)\b", q, re.I) is not None) and self._in_tx()
        cur = self.raw.cursor()
        if write:                         # une erreur interceptée n'interrompt pas la transaction (comme SQLite)
            self._sp += 1
            sp = f"scope_sp{self._sp}"
            self.raw.execute(f"SAVEPOINT {sp}")
            try:
                cur.execute(q, tuple(params))
            except Exception:
                self.raw.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                self.raw.execute(f"RELEASE SAVEPOINT {sp}")
                raise
            if returning:
                rows = cur.fetchall()
                res = Cursor(rows=[], lastrowid=rows[-1][0] if rows else None)
                res.rowcount = cur.rowcount
            else:
                res = Cursor(cur)
            self.raw.execute(f"RELEASE SAVEPOINT {sp}")
        else:
            cur.execute(q, tuple(params))
            res = Cursor(cur)
        if kind and info and info["serial"] and "id" in cols:
            self._resync(table, info)
        if re.match(r"^\s*(CREATE|ALTER|DROP)\b", q, re.I):
            forget_catalog()
        return res

    def _resync(self, table: str, info: dict) -> None:
        """Identifiant inséré explicitement : séquence recalée sur le plus grand identifiant."""
        self.raw.execute(psql.SQL("SELECT setval(%s, GREATEST((SELECT MAX(id) FROM {}), 1))").format(psql.Identifier(table)), (info["serial"],))

    def executemany(self, sql: str, seq):
        q, kind, table, _p, cols = translate(sql)
        info = _table_info(self.raw, table, self.ns) if table else None
        if kind == "replace" and info:
            q += _replace_clause(info, cols)
        seq = [tuple(p) for p in seq]
        cur = self.raw.cursor()
        if seq:
            cur.executemany(q, seq)
        if kind and info and info["serial"] and "id" in cols:
            self._resync(table, info)
        return Cursor(cur)

    def executescript(self, script: str):
        for stmt in split_script(script):
            self.execute(stmt)

    def commit(self):
        self.raw.commit()

    def rollback(self):
        self.raw.rollback()

    def close(self):
        pass                              # rendue à la réserve par connect()


# ---------------------------------------------------------------- réserve de connexions
FUNCTIONS = [
    """CREATE OR REPLACE FUNCTION json_extract(doc text, path text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
         SELECT CASE WHEN doc IS NULL OR doc = '' THEN NULL
                     WHEN path ~ '^\\$\\[[0-9]+\\]$' THEN (doc::jsonb ->> (substring(path FROM '[0-9]+'))::int)
                     WHEN path ~ '^\\$\\.' THEN doc::jsonb #>> string_to_array(substring(path FROM 3), '.')
                     ELSE NULL END $$""",
    # SUM(condition) : idiome SQLite (vrai = 1) ; NULL sans ligne, comme SUM
    """CREATE OR REPLACE FUNCTION scope_sum_bool(acc bigint, v boolean) RETURNS bigint LANGUAGE sql IMMUTABLE AS $$
         SELECT COALESCE(acc, 0) + CASE WHEN v THEN 1 ELSE 0 END $$""",
    """CREATE OR REPLACE AGGREGATE sum(boolean) (SFUNC = scope_sum_bool, STYPE = bigint)""",
    """CREATE OR REPLACE FUNCTION round(x double precision, n integer) RETURNS double precision LANGUAGE sql IMMUTABLE AS $$
         SELECT round(x::numeric, n)::double precision $$""",
]



def pool(conninfo: str, max_size: int = 10):
    global _pool
    with _pool_lock:
        if _pool is None:
            from psycopg_pool import ConnectionPool
            _pool = ConnectionPool(conninfo, min_size=1, max_size=max_size, open=True, configure=configure,
                                   kwargs={"row_factory": row_factory, "autocommit": False, "application_name": "scope"},
                                   name="scope", timeout=30,
                                   check=ConnectionPool.check_connection)   # connexion coupée (redémarrage de la base) : remplacée
    return _pool


def close_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None
    forget_catalog()
