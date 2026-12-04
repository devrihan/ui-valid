#!/usr/bin/env bash
# Runs loam_validator against prod with the DB password pulled from the secrets
# store at run time (never written to disk). Needs `prod_tunnel` open (port 5434).
# Usage: ./run_prod.sh db-check --connect
export LOAM_DB_PASSWORD="$(secret get rihan_prod_loam_ro_pw)"
exec "$(dirname "$0")/.venv/Scripts/python" -m loam_validator "$@"
