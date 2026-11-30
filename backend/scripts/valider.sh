#!/usr/bin/env bash
# Validation complète de SCOPE avec une sortie courte : une ligne par contrôle, et la fin du journal d'un contrôle
# en échec. Les journaux complets restent dans /tmp/scope-validation/.
#
#   scripts/valider.sh            # ruff, eslint, bandit, compose, suite SQLite (couverture >= 75 %), suite PostgreSQL
#   scripts/valider.sh --rapide   # sans couverture ni PostgreSQL (contrôle intermédiaire)
#   scripts/valider.sh --sans-pg  # tout sauf la suite PostgreSQL
#
# La suite PostgreSQL utilise SCOPE_TEST_DATABASE_URL, par défaut la base jetable locale (port 55433).
set -u
cd "$(dirname "$0")/.." || exit 1
LOGS=/tmp/scope-validation
mkdir -p "$LOGS"
RAPIDE=0; PG=1
for a in "$@"; do
  case "$a" in
    --rapide) RAPIDE=1; PG=0 ;;
    --sans-pg) PG=0 ;;
    *) echo "option inconnue : $a" >&2; exit 2 ;;
  esac
done
ECHECS=0

etape() {   # etape <nom> <commande…>
  local nom=$1; shift
  local debut=$SECONDS
  if "$@" >"$LOGS/$nom.log" 2>&1; then
    printf '✔ %-10s %4ss\n' "$nom" $((SECONDS - debut))
  else
    ECHECS=$((ECHECS + 1))
    printf '✘ %-10s %4ss  (journal : %s)\n' "$nom" $((SECONDS - debut)) "$LOGS/$nom.log"
    grep -E '^(FAILED|ERROR)|Error|error|✖|[0-9]+ problems?|Required test coverage|^[A-Z][0-9]{3,4} |\.py:[0-9]+:' "$LOGS/$nom.log" \
      | head -25 | sed 's/^/    /'
  fi
}

etape ruff     ruff check app tests scripts
etape eslint   npm run --silent lint
etape bandit   bandit -q -r app -c pyproject.toml
etape compose  docker compose -f ../docker-compose.yml config -q
if [ "$RAPIDE" = 1 ]; then
  etape pytest python -m pytest -p no:cacheprovider --no-header --tb=line -rfE --disable-warnings
else
  etape pytest python -m pytest -p no:cacheprovider --no-header --tb=line -rfE --disable-warnings --cov=app --cov-fail-under=75
fi
if [ "$PG" = 1 ]; then
  export SCOPE_TEST_DATABASE_URL="${SCOPE_TEST_DATABASE_URL:-postgresql://scope@127.0.0.1:55433/scope_test}"
  etape postgres python -m pytest -p no:cacheprovider --no-header --tb=line -rfE --disable-warnings
fi
if [ -f "$LOGS/pytest.log" ]; then
  tail -3 "$LOGS/pytest.log" | grep -E 'TOTAL|passed|failed' | sed 's/^/  pytest : /'
fi
[ "$ECHECS" = 0 ] && echo "Validation : tout est à 0." || echo "Validation : $ECHECS contrôle(s) en échec."
exit "$ECHECS"
