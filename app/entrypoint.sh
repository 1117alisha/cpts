#!/usr/bin/env bash
# Container entrypoint: initialise the database (idempotent), then serve the app.
set -e

echo "[entrypoint] Initialising database..."
python init_db.py

# Ensure all gunicorn workers share ONE session-signing key. Without this, each
# worker would generate its own random key and reject the others' session
# cookies, which shows up as "login succeeds then bounces back to the login page".
# In production we deliberately do NOT auto-generate (app.py fails fast so the
# operator must set a real, persistent key).
if [ "${APP_ENV:-development}" != "production" ]; then
    if [ -z "${FLASK_SECRET_KEY}" ] || [ "${FLASK_SECRET_KEY}" = "dev-insecure-change-me" ]; then
        export FLASK_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
        echo "[entrypoint] No FLASK_SECRET_KEY set - generated a shared ephemeral key for this run."
        echo "[entrypoint] Set FLASK_SECRET_KEY in .env to keep sessions valid across restarts."
    fi
fi

echo "[entrypoint] Starting web server on port ${PORT:-5000}..."
exec gunicorn \
    --bind "0.0.0.0:${PORT:-5000}" \
    --workers "${GUNICORN_WORKERS:-3}" \
    --access-logfile - \
    --error-logfile - \
    app:app
