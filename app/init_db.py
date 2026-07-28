"""
One-shot startup initialiser, run before the web server.

Responsibilities:
  1. Wait until MySQL is accepting connections.
  2. Apply any pending database migrations (idempotent - only new ones run).
  3. Seed demo users + sample data on a fresh (empty) database only.

Step 2 runs every startup but only applies migrations that haven't been applied
before, so restarting the stack evolves the schema forward without wiping data.
"""

import os
import sys
import time

import mysql.connector
from mysql.connector import Error

import migrate

DB_NAME = os.environ.get("DB_NAME", "cpts")

SERVER_CONFIG = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ.get("DB_PASSWORD", "cpts_password"),
    "port": int(os.environ.get("DB_PORT", "3306")),
}


def wait_for_mysql(max_attempts=60, delay=2):
    """Block until MySQL accepts a connection, or give up after max_attempts."""
    for attempt in range(1, max_attempts + 1):
        try:
            conn = mysql.connector.connect(**SERVER_CONFIG)
            conn.close()
            print(f"[init_db] MySQL is up (after {attempt} attempt(s)).")
            return
        except Error as err:
            print(f"[init_db] Waiting for MySQL ({attempt}/{max_attempts})... {err}")
            time.sleep(delay)
    print("[init_db] ERROR: MySQL did not become available in time.")
    sys.exit(1)


def needs_seed():
    """True if the User table is empty (or absent) - i.e. a fresh database."""
    try:
        conn = mysql.connector.connect(database=DB_NAME, **SERVER_CONFIG)
    except Error:
        return True
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM User")
        (count,) = cursor.fetchone()
        cursor.close()
        return count == 0
    except Error:
        return True
    finally:
        conn.close()


def _demo_enabled():
    return os.environ.get("SEED_DEMO", "false").lower() in ("1", "true", "yes")


def main():
    wait_for_mysql()

    print("[init_db] Applying database migrations...")
    migrate.apply_all()

    # Roles are reference data the app needs (the first admin is assigned one),
    # so they are always seeded. They're idempotent.
    import seed_users
    seed_users.seed_lookups()

    if _demo_enabled():
        if needs_seed():
            print("[init_db] SEED_DEMO is on and the database is empty - loading demo data...")
            seed_users.seed_users()
            seed_users.seed_suppliers()
            seed_users.seed_sample_data()
            print("[init_db] Demo data loaded.")
        else:
            print("[init_db] SEED_DEMO is on but data already exists - skipping.")
    else:
        if needs_seed():
            print("[init_db] No users yet. Open the app and create the administrator "
                  "account at /setup (demo data is off; set SEED_DEMO=true to load it).")
        else:
            print("[init_db] Existing users found - ready.")

    print("[init_db] Initialisation complete.")


if __name__ == "__main__":
    main()
