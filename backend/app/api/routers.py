"""Routeurs de l'API, déclarés ici (un nouveau routeur s'ajoute à cette liste)."""
from app.api import admin, auth, business

ROUTERS = [auth.router, admin.router, business.router]
