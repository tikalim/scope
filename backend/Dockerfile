# Image de production de SCOPE : minimale, utilisateur non privilégié, sans outils de build, tests ni scripts.
# Contexte de construction : racine du dépôt (voir docker-compose.yml). Même image de base que Bleuet (épinglée).
FROM docker.io/library/python:3.12.16-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Correctifs de sécurité du système de base appliqués à chaque construction
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 10001 scope \
 && useradd --uid 10001 --gid scope --no-create-home --shell /usr/sbin/nologin scope \
 && mkdir -p /data && chown scope:scope /data && chmod 700 /data

WORKDIR /app
COPY backend/requirements.txt .
# Verrou complet (dépendances transitives comprises) vérifié par empreinte SHA-256 : aucun paquet substitué
RUN pip install --no-cache-dir --require-hashes --no-deps -r requirements.txt && pip check

COPY backend/app ./app
COPY backend/static ./static
COPY CHANGELOG.md ./CHANGELOG.md
COPY LICENSE ./LICENSE
LABEL org.opencontainers.image.title="SCOPE" \
      org.opencontainers.image.vendor="Tikal" \
      org.opencontainers.image.licenses="LicenseRef-SCOPE-Proprietary"

USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request as u; u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:8000/healthz', timeout=3)"]

# En-têtes X-Forwarded-* acceptés du seul proxy (adresse fixe sur le réseau backend, réglée par docker-compose.yml)
ENV FORWARDED_ALLOW_IPS=127.0.0.1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--no-server-header", "--no-access-log"]
