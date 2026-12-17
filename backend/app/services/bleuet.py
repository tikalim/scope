"""Liaison avec Bleuet (lot 3) : SCOPE lit les mesures de ses clients par la route en lecture seule ``GET /api/mesures/v1``.

Sens du flux (décidé le 30/11/2026) : c'est SCOPE qui appelle Bleuet, avec une clé d'API de Bleuet réservée à SCOPE
(droit « Mesures pour SCOPE », restreinte aux clients suivis). Bleuet ne connaît pas SCOPE.

Appel durci (mêmes règles que les clients de Bleuet) : HTTPS seulement, certificat vérifié (AC privée possible), aucune
redirection suivie, aucun proxy de l'environnement, défense SSRF après résolution DNS (boucle locale, lien local et
métadonnées des fournisseurs cloud refusés), réponse bornée en taille, délai borné. La clé est chiffrée en base (AAD
propre), jamais renvoyée au navigateur ; changer l'adresse ou l'AC impose de la ressaisir.

Les mesures reçues sont rangées par client (``clients.namespace`` = ``id_client`` de Bleuet) et par jour ; la dernière
lecture d'un jour remplace la précédente (Bleuet recalcule ses jours la nuit). Un client inconnu de SCOPE est ignoré.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
import logging
import re
import socket
import ssl
import threading
import time
from decimal import Decimal, InvalidOperation
from urllib.parse import urlsplit

import httpx

from app.core.crypto import DecryptError, box
from app.core.db import connect, get_setting

log = logging.getLogger("scope.bleuet")

# Format 2 de Bleuet (3.3.1) ; « stockage_go » par jour n'existe qu'au format 1 (devenu une valeur à l'instant)
MESURES_JOUR = ("volume_go_jour", "evenements", "integrations_actives", "postes_vus", "alertes_recues", "alertes_editeurs",
                "cas_ouverts", "stockage_go")
MESURES_INSTANT = ("postes_couverts", "stockage_go", "comptes_actifs", "integrations")
VERSIONS = (1, 2)                # formats acceptés : 1 (branche scope-mesures d'origine), 2 (Bleuet 3.3.1)
ETATS = {"complet", "partiel", "manquant", "absent", "non_attribuable"}
INTEG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
MAX_BYTES = 20 * 1024 * 1024
TIMEOUT_S = 60
SYNC_DAYS = 7                    # jours relus à chaque passage (Bleuet recalcule sa fenêtre la nuit)
SYNC_EVERY_S = 20 * 3600
METADATA_IPS = {ipaddress.ip_address("169.254.169.254"), ipaddress.ip_address("fd00:ec2::254")}
KEY_RE = re.compile(r"^bk_[0-9a-f]{12}_[A-Za-z0-9_-]{43}$")
NS_RE = re.compile(r"^[a-z0-9][a-z0-9_.]{0,99}$")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
S = {"url": "bleuet.url", "key": "bleuet.key_enc", "ca": "bleuet.ca_pem", "actif": "bleuet.actif", "etat": "bleuet.etat"}


class BleuetError(RuntimeError):
    """Liaison impossible ou réponse refusée ; message destiné à l'administrateur (jamais la clé)."""


# ---------------------------------------------------------------- réglages
def _set(con, key: str, value: str | None) -> None:
    if value is None:
        con.execute("DELETE FROM settings WHERE key = ?", (key,))
    else:
        con.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def validate_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    p = urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.query or p.fragment or len(url) > 300:
        raise BleuetError("Adresse : https://hôte[:port][/chemin], sans identifiants, ni paramètres")
    return url


def settings_view(con) -> dict:
    """Réglages lisibles par l'interface : jamais la clé, seulement sa présence et son préfixe public."""
    enc = get_setting(con, S["key"])
    prefix = None
    if enc:
        try:
            prefix = box().decrypt(enc, "bleuet:key")[:15]
        except DecryptError:
            prefix = "illisible"
    etat = json.loads(get_setting(con, S["etat"], "{}") or "{}")
    return {"url": get_setting(con, S["url"]), "cle": bool(enc), "cle_prefixe": prefix, "ca": bool(get_setting(con, S["ca"])),
            "actif": get_setting(con, S["actif"], "1") == "1", "etat": etat}


def save_settings(con, data: dict) -> dict:
    """Enregistre l'adresse, l'AC et la clé. Clé vide : conservée, sauf si l'adresse ou l'AC change (ressaisie exigée)."""
    url = validate_url(data.get("url") or "")
    ca = (data.get("ca_pem") or "").strip() or None
    if ca is not None:
        if len(ca) > 20000 or "-----BEGIN CERTIFICATE-----" not in ca:
            raise BleuetError("AC : certificat PEM attendu")
        try:
            ssl.create_default_context(cadata=ca)
        except ssl.SSLError as e:
            raise BleuetError("AC : certificat PEM illisible") from e
    key = (data.get("key") or "").strip()
    changed = url != get_setting(con, S["url"]) or ca != get_setting(con, S["ca"])
    if key:
        if not KEY_RE.fullmatch(key):
            raise BleuetError("Clé : clé d'API de Bleuet attendue (bk_…)")
        _set(con, S["key"], box().encrypt(key, "bleuet:key"))
    elif changed and get_setting(con, S["key"]):
        raise BleuetError("Adresse ou AC modifiée : ressaisissez la clé d'API")
    elif not get_setting(con, S["key"]):
        raise BleuetError("Clé d'API obligatoire")
    if not isinstance(data.get("actif", True), bool):
        raise BleuetError("Actif : oui ou non")
    _set(con, S["url"], url)
    _set(con, S["ca"], ca)
    _set(con, S["actif"], "1" if data.get("actif", True) else "0")
    return settings_view(con)


# ---------------------------------------------------------------- appel durci
def check_host(url: str) -> None:
    host = urlsplit(url).hostname or ""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        raise BleuetError("Nom d'hôte de Bleuet introuvable (DNS)") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if getattr(ip, "ipv4_mapped", None):
            ip = ip.ipv4_mapped
        if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved or ip in METADATA_IPS:
            raise BleuetError("Adresse de destination interdite (boucle locale, lien local ou non routable)")


def _client(ca: str | None, transport=None) -> httpx.Client:
    ctx = ssl.create_default_context(cadata=ca) if ca else ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return httpx.Client(verify=ctx, follow_redirects=False, trust_env=False, timeout=TIMEOUT_S, transport=transport,
                        headers={"Accept": "application/json", "User-Agent": "SCOPE"})


def fetch(con, du: str, au: str, transport=None) -> dict:
    """Lit les mesures [du, au[ chez Bleuet. ``transport`` : faux serveur des tests (aucun contrôle DNS alors)."""
    url, enc, ca = get_setting(con, S["url"]), get_setting(con, S["key"]), get_setting(con, S["ca"])
    if not url or not enc:
        raise BleuetError("Liaison avec Bleuet non configurée")
    try:
        key = box().decrypt(enc, "bleuet:key")
    except DecryptError as e:
        raise BleuetError("Clé d'API illisible (clé maître changée ?) : ressaisissez-la") from e
    if transport is None:
        check_host(url)
    try:
        with _client(ca, transport) as c, c.stream("GET", f"{url}/api/mesures/v1", params={"du": du, "au": au},
                                                   headers={"Authorization": f"Bearer {key}"}) as r:
            if r.status_code in (301, 302, 303, 307, 308):
                raise BleuetError("Bleuet a répondu par une redirection : refusée")
            body = b""
            for chunk in r.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise BleuetError("Réponse de Bleuet trop volumineuse")
            status = r.status_code
    except httpx.HTTPError as e:
        raise BleuetError(f"Bleuet injoignable : {type(e).__name__}") from e
    if status == 401:
        raise BleuetError("Bleuet refuse la clé d'API (révoquée, expirée ou inconnue)")
    if status == 403:
        raise BleuetError("Clé d'API sans le droit « Mesures pour SCOPE »")
    if status != 200:
        raise BleuetError(f"Bleuet a répondu {status}")
    try:
        data = json.loads(body)
    except ValueError as e:
        raise BleuetError("Réponse de Bleuet illisible (JSON attendu)") from e
    if not isinstance(data, dict) or data.get("version") not in VERSIONS or not isinstance(data.get("clients"), list):
        raise BleuetError("Réponse de Bleuet inattendue (format 1 ou 2 attendu)")
    return data


# ---------------------------------------------------------------- rangement
def _num(v) -> str | None:
    """Nombre reçu normalisé en chaîne décimale (jamais de flottant gardé), ou None."""
    if v is None or isinstance(v, bool):
        return None
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        return None
    if not d.is_finite() or d < 0 or d > Decimal("1e15"):
        return None
    return format(d.normalize(), "f")


def _counts(d, keylen: int = 40) -> dict:
    """Répartition reçue (par gravité, par plateforme…) : clés texte bornées, entiers positifs seulement."""
    if not isinstance(d, dict):
        return {}
    return {str(k)[:keylen]: int(v) for k, v in list(d.items())[:30] if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 10**12}


def _cell(c) -> tuple[str | None, str, str | None, dict | None]:
    if not isinstance(c, dict):
        return None, "absent", "valeur absente de la réponse", None
    etat = c.get("etat") if c.get("etat") in ETATS else "absent"
    raison = str(c["raison"])[:300] if isinstance(c.get("raison"), str) else None
    extra = {}
    if "par_gravite" in c:
        extra["par_gravite"] = _counts(c["par_gravite"], 20)
    if "par_plateforme" in c:
        extra["par_plateforme"] = _counts(c["par_plateforme"])
    if c.get("estime") is True:
        extra["estime"] = True
    return _num(c.get("valeur")), etat, raison, extra or None


def _instant(m: str, c: dict) -> tuple[str | None, str, str | None, dict]:
    """Valeur à l'instant : (valeur, état, raison, détail borné). Format 1 : postes couverts sans état (complet si valeur)."""
    valeur = _num(c.get("valeur"))
    etat = c.get("etat") if c.get("etat") in ETATS else ("complet" if valeur is not None else "absent")
    raison = str(c["raison"])[:300] if isinstance(c.get("raison"), str) else None
    detail: dict = {}
    if m == "postes_couverts":
        par = c.get("par_solution") if isinstance(c.get("par_solution"), dict) else {}
        detail = {"par_solution": {str(k)[:40]: _num(v) for k, v in list(par.items())[:30]}}
    elif m == "comptes_actifs":
        detail = {k: _num(c.get(k)) for k in ("active_directory", "entra_id", "jours")}
    elif m == "integrations":
        noms = c.get("noms") if isinstance(c.get("noms"), list) else []
        detail = {"noms": sorted({n for n in noms[:200] if isinstance(n, str) and INTEG_RE.fullmatch(n)})[:150], "jours": _num(c.get("jours"))}
    return valeur, etat, raison, detail


def store(con, data: dict, now: float | None = None) -> dict:
    """Range les mesures reçues ; renvoie le bilan (clients ranges, inconnus, jours)."""
    now = time.time() if now is None else now
    known = {r["namespace"]: r["id"] for r in con.execute("SELECT id, namespace FROM clients")}
    ranges, inconnus, jours = 0, 0, 0
    for cl in data["clients"]:
        if not isinstance(cl, dict) or not isinstance(cl.get("id_client"), str) or not NS_RE.fullmatch(cl["id_client"]):
            continue
        # Rapprochement sur n'importe quel namespace du client chez Bleuet (un réordonnancement là-bas ne change rien)
        noms = [cl["id_client"], *[n for n in (cl.get("namespaces") or []) if isinstance(n, str) and NS_RE.fullmatch(n)][:20]]
        cid = next((known[n] for n in noms if n in known), None)
        if cid is None:
            inconnus += 1
            continue
        ranges += 1
        for j in cl.get("jours") or []:
            if not isinstance(j, dict) or not isinstance(j.get("jour"), str) or not DAY_RE.fullmatch(j["jour"]):
                continue
            jours += 1
            for m in MESURES_JOUR:
                if m not in j and (m == "stockage_go" or data["version"] == 1):
                    continue                # mesure absente de ce format : rien à ranger (ni « absent » inventé)
                v, etat, raison, extra = _cell(j.get(m))
                con.execute("INSERT OR REPLACE INTO mesures(client_id, jour, mesure, valeur, etat, raison, detail, recu_le) VALUES (?,?,?,?,?,?,?,?)",
                            (cid, j["jour"], m, v, etat, raison, json.dumps(extra) if extra else None, now))
        inst = cl.get("instantane") or {}
        for m in MESURES_INSTANT:
            c = inst.get(m) if isinstance(inst, dict) else None
            if not isinstance(c, dict):
                continue
            valeur, etat, raison, detail = _instant(m, c)
            releve = c.get("releve_le") if isinstance(c.get("releve_le"), str) and len(c["releve_le"]) <= 40 else None
            con.execute("INSERT OR REPLACE INTO mesures_instant(client_id, mesure, valeur, detail, releve_le, recu_le, etat, raison) "
                        "VALUES (?,?,?,?,?,?,?,?)", (cid, m, valeur, json.dumps(detail, ensure_ascii=False), releve, now, etat, raison))
    return {"clients": ranges, "inconnus": inconnus, "jours": jours}


def sync(days: int = SYNC_DAYS, transport=None, now: float | None = None) -> dict:
    """Relève les ``days`` derniers jours clos chez Bleuet et les range ; état gardé en réglage (succès ou erreur)."""
    now = time.time() if now is None else now
    today = dt.datetime.fromtimestamp(now, dt.UTC).date()
    du, au = (today - dt.timedelta(days=days)).isoformat(), today.isoformat()
    with connect() as con:
        try:
            data = fetch(con, du, au, transport)
            bilan = store(con, data, now)
            etat = {"dernier_succes": now, "dernier_essai": now, "erreur": None, "du": du, "au": au, **bilan}
        except BleuetError as e:
            prev = json.loads(get_setting(con, S["etat"], "{}") or "{}")
            etat = {**prev, "dernier_essai": now, "erreur": str(e)[:300]}
        _set(con, S["etat"], json.dumps(etat, ensure_ascii=False))
    return etat


# ---------------------------------------------------------------- relève périodique
class Releve:
    """Fil de fond : relève les mesures une fois par jour (contrôle toutes les heures), si la liaison est configurée et
    active. Arrêt propre ; une erreur n'arrête jamais la boucle."""

    CHECK_S = 3600

    def __init__(self):
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None

    def due(self, now: float) -> bool:
        with connect() as con:
            v = settings_view(con)
        if not (v["url"] and v["cle"] and v["actif"]):
            return False
        last = v["etat"].get("dernier_succes") or 0
        tried = v["etat"].get("dernier_essai") or 0
        return now - last >= SYNC_EVERY_S and now - tried >= self.CHECK_S - 60

    def _loop(self) -> None:
        self.stop.wait(60)
        while not self.stop.is_set():
            try:
                if self.due(time.time()):
                    log.info(json.dumps({"event": {"action": "bleuet.releve", "dataset": "scope.app"}, "scope": sync()}, default=str))
            except Exception:  # la boucle ne s'arrête jamais
                log.exception("relève des mesures de Bleuet en échec")
            self.stop.wait(self.CHECK_S)

    def start(self) -> None:
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, daemon=True, name="scope-bleuet")
            self.thread.start()


RELEVE = Releve()
