"""
pytest configuration and shared fixtures.

Test isolation: the suite runs against a SEPARATE database (default `cpts_test`)
so it never touches your real `cpts` data. The env overrides below must happen
before any app module is imported, because db.py / migrate.py / app.py read their
configuration at import time — so this file sets them at the very top.
"""

import os

# --- Force a dedicated test database + safe app config (BEFORE app imports) ---
os.environ["DB_NAME"] = os.environ.get("TEST_DB_NAME", "cpts_test")
os.environ.setdefault("FLASK_SECRET_KEY", "test-secret-key")
os.environ["APP_ENV"] = "test"

import pytest  # noqa: E402

import migrate  # noqa: E402
import seed_users  # noqa: E402
import app as app_module  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _database():
    """
    Build a fresh test database once per test session: create it, migrate it,
    and seed the baseline demo data. Dropped at the end so each run is clean.
    """
    migrate.ensure_database()
    migrate.apply_all(verbose=False)

    # Seed baseline data (idempotent — safe even if the db already had rows).
    seed_users.seed_lookups()
    seed_users.seed_users()
    seed_users.seed_suppliers()
    seed_users.seed_sample_data()

    yield

    # Teardown: drop the whole test database.
    import mysql.connector
    conn = mysql.connector.connect(
        host=os.environ.get("DB_HOST", "localhost"),
        user=os.environ.get("DB_USER", "root"),
        password=os.environ.get("DB_PASSWORD", "cpts_password"),
        port=int(os.environ.get("DB_PORT", "3306")),
    )
    cur = conn.cursor()
    cur.execute(f"DROP DATABASE IF EXISTS {os.environ['DB_NAME']}")
    conn.commit()
    cur.close()
    conn.close()


@pytest.fixture
def client():
    """A fresh Flask test client per test (isolated session/cookies)."""
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()
