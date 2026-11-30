# Sécurité

Signaler une vulnérabilité au titulaire (Tikal) directement, jamais dans un ticket public.

Mesures en place : voir docs/architecture.md (authentification, droits, CSP) et CLAUDE.md (règles non négociables).
Contrôles automatiques : ruff (règles bandit), bandit, ESLint (no-unsanitized), tests de couverture des droits
(tests/test_rbac.py) et des exigences de déploiement (tests/test_deploy.py).
