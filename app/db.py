"""
Database connection helper for CPTS.

Connections come from a pool rather than being opened one-per-query. Opening a
fresh TCP+auth handshake on every query is fine at demo load but wasteful and
slow under real concurrency; a pool reuses a fixed set of connections. Callers
still call .close() as before — for a pooled connection that returns it to the
pool rather than actually closing it, so existing code needs no changes.

Config is read from environment variables (defaults suit a local MySQL).
"""

import os
import mysql.connector
from mysql.connector import Error, pooling

DB_CONFIG = {
    "host": os.environ.get("DB_HOST", "localhost"),
    "user": os.environ.get("DB_USER", "root"),
    "password": os.environ.get("DB_PASSWORD", "cpts_password"),
    "port": int(os.environ.get("DB_PORT", "3306")),
    "database": os.environ.get("DB_NAME", "cpts"),
}

POOL_SIZE = int(os.environ.get("DB_POOL_SIZE", "5"))

# The pool is created lazily on first use so that importing this module never
# requires the database to be reachable (the app imports it at startup, before
# the DB may be ready).
_pool = None


def _get_pool():
    global _pool
    if _pool is None:
        _pool = pooling.MySQLConnectionPool(
            pool_name="cpts_pool",
            pool_size=POOL_SIZE,
            pool_reset_session=True,
            **DB_CONFIG,
        )
    return _pool


def get_connection():
    """Borrow a connection from the pool. Caller must .close() it (returns it to the pool)."""
    return _get_pool().get_connection()


def query(sql, params=None, fetch_one=False):
    """Execute a SELECT and return rows (or a single row with fetch_one=True)."""
    conn = get_connection()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(sql, params or ())
        if fetch_one:
            return cursor.fetchone()
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def execute(sql, params=None):
    """Execute an INSERT/UPDATE/DELETE. Returns lastrowid (useful for AUTO_INCREMENT inserts)."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(sql, params or ())
        conn.commit()
        return cursor.lastrowid
    finally:
        cursor.close()
        conn.close()


def execute_many(statements):
    """
    Execute multiple (sql, params) statements in a single transaction.
    Returns the list of lastrowids in order. Rolls back on any failure.
    """
    conn = get_connection()
    cursor = conn.cursor()
    last_ids = []
    try:
        for sql, params in statements:
            cursor.execute(sql, params or ())
            last_ids.append(cursor.lastrowid)
        conn.commit()
        return last_ids
    except Error:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()
