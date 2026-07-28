"""
Tests for the one-time administrator setup flow and its 'only when empty' guard
— the load-bearing security check that stops /setup being a standing way to
mint admin accounts.
"""

import db
import setup
from helpers import login


def test_setup_complete_true_when_users_exist():
    # The test DB is seeded with demo users, so setup is already complete.
    assert setup.setup_complete() is True


def test_setup_route_refuses_get_when_complete(client):
    resp = client.get("/setup", follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]


def test_setup_route_refuses_post_when_complete(client):
    before = db.query("SELECT COUNT(*) AS n FROM User", fetch_one=True)["n"]
    client.post("/setup", data={
        "first_name": "Sneaky", "last_name": "Admin",
        "email": "sneaky@cpts.ae", "password": "password123",
    }, follow_redirects=True)
    after = db.query("SELECT COUNT(*) AS n FROM User", fetch_one=True)["n"]
    assert after == before                       # no account created
    assert db.query("SELECT 1 FROM User WHERE email='sneaky@cpts.ae'", fetch_one=True) is None


def test_setup_form_shows_when_incomplete(client, monkeypatch):
    monkeypatch.setattr(setup, "setup_complete", lambda: False)
    resp = client.get("/setup")
    assert resp.status_code == 200
    assert b"Create Administrator" in resp.data


def test_setup_creates_procurement_manager_when_incomplete(client, monkeypatch):
    monkeypatch.setattr(setup, "setup_complete", lambda: False)
    resp = client.post("/setup", data={
        "first_name": "Boot", "last_name": "Admin",
        "email": "boot.admin@cpts.ae", "password": "strongpass123",
    }, follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]

    row = db.query("""
        SELECT r.role_name, u.Password FROM User u JOIN Role r ON r.RoleID = u.RoleID
        WHERE u.email = 'boot.admin@cpts.ae'
    """, fetch_one=True)
    assert row["role_name"] == "Procurement Manager"
    assert row["Password"].startswith("$2")       # bcrypt, not plaintext
    # The new admin can actually log in.
    assert login(client, "boot.admin@cpts.ae", "strongpass123").status_code == 302


def test_login_page_links_to_setup_only_when_needed(client, monkeypatch):
    # Complete -> no setup link.
    resp = client.get("/login")
    assert b"Create the administrator account" not in resp.data
    # Incomplete -> setup link shown.
    monkeypatch.setattr(setup, "setup_complete", lambda: False)
    resp = client.get("/login")
    assert b"Create the administrator account" in resp.data


# --- create_admin validation ----------------------------------------------

def test_create_admin_rejects_short_password():
    ok, err = setup.create_admin("A", "B", "shortpw@cpts.ae", "short")
    assert ok is False and err


def test_create_admin_rejects_bad_email():
    ok, err = setup.create_admin("A", "B", "not-an-email", "longenough123")
    assert ok is False and err
