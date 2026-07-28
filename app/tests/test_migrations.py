"""
Tests for the migration runner: the initial migration is recorded, and applying
again is a safe no-op (the property that lets restarts evolve the schema without
re-running or wiping anything).
"""

import migrate


def test_initial_migration_is_recorded():
    versions = [v for v, _ in migrate.discover_migrations()]
    assert "0001_initial_schema.sql" in versions


def test_apply_all_is_idempotent():
    # The session fixture already migrated, so a second call applies nothing.
    applied = migrate.apply_all(verbose=False)
    assert applied == []


def test_schema_migrations_table_tracks_applied():
    import db
    rows = db.query("SELECT version FROM schema_migrations")
    recorded = {r["version"] for r in rows}
    assert "0001_initial_schema.sql" in recorded
