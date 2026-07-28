"""
Authentication and access-control tests.
"""

from helpers import login


def test_login_success_redirects_to_dashboard(client):
    resp = login(client, "pm@cpts.ae")
    assert resp.status_code == 302
    assert "/dashboard" in resp.headers["Location"]


def test_login_wrong_password_is_rejected(client):
    resp = client.post("/login", data={"email": "pm@cpts.ae", "password": "wrong"},
                       follow_redirects=True)
    assert resp.status_code == 200
    assert b"incorrect" in resp.data.lower()


def test_protected_route_requires_login(client):
    resp = client.get("/dashboard", follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]


def test_role_restricted_route_blocks_wrong_role(client):
    # A site engineer should not reach the PO approval inbox (Procurement Manager only).
    login(client, "site.engineer@cpts.ae")
    resp = client.get("/po", follow_redirects=False)
    assert resp.status_code == 302
    assert "/dashboard" in resp.headers["Location"]


def test_logout_clears_session(client):
    login(client, "pm@cpts.ae")
    client.get("/logout")
    resp = client.get("/dashboard", follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]
