"""
Master Data Management (F6) tests: access control plus create / edit / toggle
across the representative entity types (a simple one, an FK one, and users with
password handling).
"""

import db
from helpers import login


def _login_pm(client):
    login(client, "prm@cpts.ae")   # Procurement Manager


# --- access control -------------------------------------------------------

def test_master_requires_procurement_manager(client):
    login(client, "site.engineer@cpts.ae")
    resp = client.get("/master/projects", follow_redirects=False)
    assert resp.status_code == 302
    assert "/dashboard" in resp.headers["Location"]


def test_master_home_redirects_to_first_section(client):
    _login_pm(client)
    resp = client.get("/master", follow_redirects=False)
    assert resp.status_code == 302
    assert "/master/projects" in resp.headers["Location"]


def test_unknown_entity_redirects(client):
    _login_pm(client)
    resp = client.get("/master/nonsense", follow_redirects=False)
    assert resp.status_code == 302


# --- projects (simple entity, status-based deactivation) ------------------

def test_create_and_deactivate_project(client):
    _login_pm(client)
    resp = client.post("/master/projects/new", data={
        "ProjectName": "Test Tower X", "Client": "Test Client",
        "StartDate": "2026-01-01", "EndDate": "2026-12-31", "Status": "Active",
    }, follow_redirects=True)
    assert resp.status_code == 200
    row = db.query("SELECT ProjectID, Status FROM Project WHERE ProjectName='Test Tower X'",
                   fetch_one=True)
    assert row and row["Status"] == "Active"

    client.post(f"/master/projects/{row['ProjectID']}/toggle", follow_redirects=True)
    after = db.query("SELECT Status FROM Project WHERE ProjectID=%s", (row["ProjectID"],),
                     fetch_one=True)["Status"]
    assert after == "On Hold"   # deactivate sets On Hold


def test_project_end_before_start_is_rejected(client):
    _login_pm(client)
    resp = client.post("/master/projects/new", data={
        "ProjectName": "Bad Dates", "Client": "C",
        "StartDate": "2026-06-01", "EndDate": "2026-01-01", "Status": "Active",
    }, follow_redirects=True)
    assert b"before the start" in resp.data
    assert db.query("SELECT 1 FROM Project WHERE ProjectName='Bad Dates'", fetch_one=True) is None


# --- cost codes (FK to project) -------------------------------------------

def test_create_cost_code_under_project(client):
    _login_pm(client)
    pid = db.query("SELECT ProjectID FROM Project ORDER BY ProjectID LIMIT 1",
                   fetch_one=True)["ProjectID"]
    resp = client.post("/master/costcodes/new", data={
        "ProjectID": str(pid), "CodeName": "CC-TEST-99", "BudgetAmount": "150000",
    }, follow_redirects=True)
    assert resp.status_code == 200
    assert db.query("SELECT 1 FROM CostCode WHERE CodeName='CC-TEST-99'", fetch_one=True)


# --- users (password handling) --------------------------------------------

def test_create_user_hashes_password_and_can_login(client):
    _login_pm(client)
    role_id = db.query("SELECT RoleID FROM Role WHERE role_name='Site Engineer'",
                       fetch_one=True)["RoleID"]
    client.post("/master/users/new", data={
        "first_name": "New", "last_name": "Hire", "RoleID": str(role_id),
        "email": "new.hire@cpts.ae", "Password": "welcome123",
    }, follow_redirects=True)
    # Stored password must be a bcrypt hash, not plaintext.
    stored = db.query("SELECT Password FROM User WHERE email='new.hire@cpts.ae'",
                      fetch_one=True)["Password"]
    assert stored != "welcome123"
    assert stored.startswith("$2")
    # And the new user can actually log in.
    resp = login(client, "new.hire@cpts.ae", "welcome123")
    assert resp.status_code == 302


def test_edit_user_blank_password_keeps_existing(client):
    _login_pm(client)
    role_id = db.query("SELECT RoleID FROM Role WHERE role_name='Site Engineer'",
                       fetch_one=True)["RoleID"]
    # Create, capture hash, then edit without a password.
    client.post("/master/users/new", data={
        "first_name": "Keep", "last_name": "Pass", "RoleID": str(role_id),
        "email": "keep.pass@cpts.ae", "Password": "original123",
    }, follow_redirects=True)
    uid_row = db.query("SELECT UserID, Password FROM User WHERE email='keep.pass@cpts.ae'",
                       fetch_one=True)
    original_hash = uid_row["Password"]
    _login_pm(client)
    client.post(f"/master/users/{uid_row['UserID']}/edit", data={
        "first_name": "Keep", "last_name": "Pass-Edited", "RoleID": str(role_id),
        "email": "keep.pass@cpts.ae", "Password": "",
    }, follow_redirects=True)
    after = db.query("SELECT first_name, last_name, Password FROM User WHERE UserID=%s",
                     (uid_row["UserID"],), fetch_one=True)
    assert after["last_name"] == "Pass-Edited"     # edit applied
    assert after["Password"] == original_hash       # password unchanged
