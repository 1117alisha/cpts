"""
Lightweight database migration runner.

Why this exists
---------------
Schema changes used to mean editing the schema script and wiping the database.
That is fine for a throwaway prototype but not for a foundation you keep
building on: the moment there is data you care about, "change the schema" can no
longer mean "drop everything".

This runner applies versioned SQL files in `migrations/` exactly once each,
tracking what has run in a `schema_migrations` table. Re-running is safe — only
new files are applied — so the schema can evolve forward without data loss.

How to add a migration
-----------------------
Create a new file in `migrations/` with the next number, e.g.
`0002_add_supplier_rating.sql`. Files run in filename order. Inside a file,
separate individual statements with a line containing only:

    -- statement-breakpoint

That marker (not the semicolon) is what splits statements, so trigger and
stored-procedure bodies that contain their own semicolons stay intact.
"""

import os
import glob

import mysql.connector
from mysql.connector import Error

DB_NAME = os.environ.get("DB_NAME", "cpts")
MIGRATIONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations")
STATEMENT_SEPARATOR = "-- statement-breakpoint"

SERVER_CONFIG = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ.get("DB_PASSWORD", "cpts_password"),
    "port": int(os.environ.get("DB_PORT", "3306")),
}


def ensure_database():
    """Create the application database if it does not already exist."""
    conn = mysql.connector.connect(**SERVER_CONFIG)
    try:
        cursor = conn.cursor()
        cursor.execute(
            f"CREATE DATABASE IF NOT EXISTS {DB_NAME} "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
        conn.commit()
        cursor.close()
    finally:
        conn.close()


def _connect_db():
    return mysql.connector.connect(database=DB_NAME, **SERVER_CONFIG)


def _ensure_tracking_table(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version    VARCHAR(255) PRIMARY KEY,
            applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ) ENGINE=InnoDB
    """)


def _applied_versions(cursor):
    cursor.execute("SELECT version FROM schema_migrations")
    return {row[0] for row in cursor.fetchall()}


def _split_statements(sql_text):
    """
    Split a migration file into statements at lines that are exactly the
    breakpoint marker. Matching whole lines (not substrings) means the marker
    text can appear inside comments without causing a spurious split.
    """
    parts = []
    current = []
    for line in sql_text.splitlines():
        if line.strip() == STATEMENT_SEPARATOR:
            parts.append(current)
            current = []
        else:
            current.append(line)
    parts.append(current)

    statements = []
    for chunk_lines in parts:
        cleaned = "\n".join(
            line for line in chunk_lines
            if line.strip() and not line.strip().startswith("--")
        ).strip()
        if cleaned:
            statements.append(cleaned)
    return statements


def discover_migrations():
    """Return migration (version, path) pairs sorted by filename."""
    files = sorted(glob.glob(os.path.join(MIGRATIONS_DIR, "*.sql")))
    return [(os.path.basename(f), f) for f in files]


def apply_all(verbose=True):
    """
    Apply every migration that has not been applied yet, in order.
    Returns the list of versions applied during this call.
    """
    ensure_database()
    conn = _connect_db()
    applied_now = []
    try:
        cursor = conn.cursor()
        _ensure_tracking_table(cursor)
        conn.commit()
        done = _applied_versions(cursor)

        for version, path in discover_migrations():
            if version in done:
                continue
            with open(path, "r", encoding="utf-8") as fh:
                statements = _split_statements(fh.read())
            if verbose:
                print(f"[migrate] applying {version} ({len(statements)} statement(s))...")
            try:
                for stmt in statements:
                    cursor.execute(stmt)
                cursor.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s)", (version,)
                )
                conn.commit()
                applied_now.append(version)
            except Error:
                conn.rollback()
                raise

        if verbose:
            if applied_now:
                print(f"[migrate] applied {len(applied_now)} migration(s): {', '.join(applied_now)}")
            else:
                print("[migrate] database is up to date — nothing to apply.")
        return applied_now
    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    apply_all()
