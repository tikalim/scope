"""Application SCOPE (FastAPI) : en-têtes de sécurité, limites de requête, garde d'audit, routes et fichiers statiques.

Lancement : uvicorn app.main:app (voir backend/Dockerfile).
"""
from __future__ import annotations

import logging
import re
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.routers import ROUTERS
from app.core.audit import REQUEST, audit
from app.core.crypto import box
from app.core.db import connect, init_db
from app.services.catalogue import CatalogueError

logging.basicConfig(stream=sys.stdout, level=logging.INFO, format="%(message)s")
log = logging.getLogger("scope")
STATIC = Path(__file__).resolve().parent.parent / "static"
VERSION = "0.3.0"

# CSP stricte : aucune ressource tierce, aucun style ni script en ligne, Trusted Types sans politique (le DOM est construit
# sans HTML : tout point d'injection HTML est refusé par le navigateur).
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; "
       "form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; "
       "require-trusted-types-for 'script'; trusted-types 'none'")
HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "require-corp",
    "Origin-Agent-Cluster": "?1",
    "X-Permitted-Cross-Domain-Policies": "none",
    "Permissions-Policy": "accelerometer=(), camera=(), geolocation=(), gyroscope=(), microphone=(), payment=(), usb=()",
}
BODY_LIMIT = 2_000_000
# Seule exception : le dépôt d'un PDF de contrat (20 Mo de fichier au plus, services/documents.py)
DEPOT_RE = re.compile(r"^/api/contrats/versions/[0-9]+/documents$")
DEPOT_LIMIT = 21 * 1024 * 1024


@asynccontextmanager
async def lifespan(_app):
    box()          # clé maître vérifiée au démarrage : pas de démarrage sans elle
    init_db()
    from app.services.bleuet import RELEVE
    RELEVE.start()          # relève quotidienne des mesures de Bleuet (si la liaison est configurée et active)
    log.info('{"event": {"action": "scope.start", "dataset": "scope.app"}, "scope": {"version": "%s"}}', VERSION)
    yield
    RELEVE.stop.set()
    from app.core.db import is_pg
    if is_pg():
        from app.core import pg
        pg.close_pool()


app = FastAPI(title="SCOPE", version=VERSION, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


class BodyLimit:
    """Plafonne le corps des requêtes (2 Mo ; 21 Mo pour le dépôt d'un PDF de contrat), y compris sans Content-Length
    (transfert « chunked »)."""

    def __init__(self, app_, limit: int = BODY_LIMIT):
        self.app, self.default_limit = app_, limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            return await self.app(scope, receive, send)
        depot = scope.get("method") == "POST" and DEPOT_RE.fullmatch(scope.get("path", "")) is not None
        limit = DEPOT_LIMIT if depot else self.default_limit
        headers = dict(scope.get("headers") or [])
        cl = headers.get(b"content-length")
        too_big = JSONResponse({"detail": "Requête trop volumineuse"}, status_code=413)
        if cl is not None and (not cl.isdigit() or int(cl) > limit):
            return await too_big(scope, receive, send)
        chunks, size = [], 0
        while True:
            msg = await receive()
            if msg["type"] != "http.request":
                chunks.append(msg)
                break
            size += len(msg.get("body", b""))
            if size > limit:
                return await too_big(scope, receive, send)
            chunks.append(msg)
            if not msg.get("more_body"):
                break

        async def replay():
            return chunks.pop(0) if chunks else await receive()
        await self.app(scope, replay, send)


class AuditGuard:
    """Identifiant de requête (X-Request-ID) et contexte d'audit ; toute requête modifiante d'un compte authentifié
    qu'aucune route n'a inscrite au journal y est inscrite ici (« http.<méthode> », chemin, statut)."""

    MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})

    def __init__(self, app_):
        self.app = app_

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        rid = uuid.uuid4().hex
        ctx = {"rid": rid, "ua": headers.get(b"user-agent", b"")[:200].decode("latin-1") or None,
               "ip": (scope.get("client") or ("?",))[0], "user": None, "audited": False}
        token = REQUEST.set(ctx)
        status = {"code": 500}

        async def wrapped(msg):
            if msg["type"] == "http.response.start":
                status["code"] = msg["status"]
                extra = [(b"x-request-id", rid.encode())]
                existing = {k.lower() for k, _ in msg.get("headers", [])}
                extra += [(k.lower().encode(), v.encode()) for k, v in HEADERS.items() if k.lower().encode() not in existing]
                path = scope.get("path", "")
                if b"cache-control" not in existing:
                    extra.append((b"cache-control", b"no-cache" if path.startswith("/static/") else b"no-store"))
                msg["headers"] = [*msg.get("headers", []), *extra]
            await send(msg)
        try:
            await self.app(scope, receive, wrapped)
        finally:
            REQUEST.reset(token)
            if (scope.get("method") in self.MUTATING and scope.get("path", "").startswith("/api/") and ctx["user"]
                    and (not ctx["audited"] or status["code"] >= 500)):
                from starlette.concurrency import run_in_threadpool
                await run_in_threadpool(_guard_audit, ctx, scope.get("method"), scope.get("path", ""), status["code"])


def _guard_audit(ctx: dict, method: str, path: str, code: int) -> None:
    token = REQUEST.set(ctx)
    try:
        with connect() as con:
            audit(con, ctx["user"], ctx["ip"], f"http.{method.lower()}", "ok" if code < 400 else "failure", path=path[:300], status=code)
    except Exception:  # la réponse est partie : l'échec reste dans les journaux
        log.exception("garde d'audit : écriture impossible (%s %s)", method, path[:200])
    finally:
        REQUEST.reset(token)


@app.exception_handler(CatalogueError)
async def _business(request: Request, exc: CatalogueError):
    return JSONResponse({"detail": str(exc)}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def _validation(request: Request, exc: RequestValidationError):
    msgs = []
    for e in exc.errors():
        field = ".".join(str(x) for x in e.get("loc", [])[1:])
        msg = str(e.get("msg", "")).removeprefix("Value error, ")
        msgs.append(f"{field} : {msg}" if field else msg)
    return JSONResponse({"detail": " ; ".join(msgs)[:1000]}, status_code=422)


@app.exception_handler(StarletteHTTPException)
async def _http(request: Request, exc: StarletteHTTPException):
    detail = exc.detail if isinstance(exc.detail, str) else "Erreur"
    return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    log.error("erreur non gérée sur %s", request.url.path, exc_info=exc)
    ctx = REQUEST.get(None) or {}
    extra = {"X-Request-ID": ctx["rid"]} if ctx.get("rid") else {}
    return JSONResponse({"detail": "Erreur interne"}, status_code=500, headers={**HEADERS, "Cache-Control": "no-store", **extra})


app.add_middleware(BodyLimit)
app.add_middleware(AuditGuard)
for router in ROUTERS:
    app.include_router(router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html", media_type="text/html; charset=utf-8")
