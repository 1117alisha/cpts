"""
Reusable helpers for the test suite.

These wrap the common multi-step flows (log in, raise a request, approve it, add
a quotation, ...) so individual tests read as a few lines of intent rather than
repeated boilerplate. Add a feature -> add a helper here, then assert on it in a
test file.
"""

from datetime import date, timedelta

import db

DEFAULT_PASSWORD = "cpts123"
TODAY = date.today().isoformat()
SOON = (date.today() + timedelta(days=5)).isoformat()
NEXT_MONTH = (date.today() + timedelta(days=30)).isoformat()


def login(client, email, password=DEFAULT_PASSWORD):
    """Log a client in. Returns the response (302 on success)."""
    client.get("/logout")
    return client.post("/login", data={"email": email, "password": password},
                       follow_redirects=False)


def first_cost_code():
    return db.query("SELECT CostCodeID FROM CostCode ORDER BY CostCodeID LIMIT 1",
                    fetch_one=True)["CostCodeID"]


def first_material():
    return db.query("SELECT MaterialID FROM Material ORDER BY MaterialID LIMIT 1",
                    fetch_one=True)["MaterialID"]


def supplier_id(name):
    return db.query("SELECT SupplierID FROM Supplier WHERE SupplierName = %s",
                    (name,), fetch_one=True)["SupplierID"]


def create_request(client, value, cost_code_id=None, material_id=None,
                   quantity="10", required_by=SOON):
    """Create a material request (client must be logged in as a requester). Returns RequestID."""
    cost_code_id = cost_code_id or first_cost_code()
    material_id = material_id or first_material()
    resp = client.post("/requests/new", data={
        "cost_code_id": str(cost_code_id),
        "required_by_date": required_by,
        "estimated_value": str(value),
        "delivery_location": "Site gate 3",
        "special_notes": "",
        "material_id[]": [str(material_id)],
        "quantity[]": [quantity],
        "spec_reference[]": [""],
    }, follow_redirects=True)
    assert resp.status_code == 200, "request creation did not return 200"
    return db.query("SELECT RequestID FROM MaterialRequest ORDER BY RequestID DESC LIMIT 1",
                    fetch_one=True)["RequestID"]


def request_status(request_id):
    return db.query("SELECT Status FROM MaterialRequest WHERE RequestID = %s",
                    (request_id,), fetch_one=True)["Status"]


def approve_request(client, email, request_id, comment="ok"):
    """Approve a request as the given approver. Returns the response."""
    login(client, email)
    return client.post(f"/approvals/{request_id}/approve",
                       data={"comment": comment}, follow_redirects=True)


def add_quotation(client, request_id, supplier_name, unit_price,
                  tech_compliant=True, spec_deviation=False, lead_time=14):
    """Add a supplier quotation to a request. Returns QuotationID."""
    line_id = db.query("SELECT RequestLineID FROM RequestLine WHERE RequestID = %s LIMIT 1",
                       (request_id,), fetch_one=True)["RequestLineID"]
    data = {
        "supplier_id": str(supplier_id(supplier_name)),
        "submitted_date": TODAY,
        "valid_until": NEXT_MONTH,
        "lead_time_days": str(lead_time),
        "payment_terms": "Net 30",
        f"unit_price_{line_id}": str(unit_price),
    }
    if tech_compliant:
        data["tech_compliant"] = "on"
    if spec_deviation:
        data["spec_deviation"] = "on"
    resp = client.post(f"/requests/{request_id}/quotations/new", data=data,
                       follow_redirects=True)
    assert resp.status_code == 200, "add quotation did not return 200"
    return db.query("SELECT QuotationID FROM Quotation WHERE RequestID = %s "
                    "ORDER BY QuotationID DESC LIMIT 1", (request_id,),
                    fetch_one=True)["QuotationID"]


def recommend(client, request_id, quotation_id, override_reason=""):
    return client.post(f"/requests/{request_id}/compare",
                       data={"recommended_quotation_id": str(quotation_id),
                             "override_reason": override_reason},
                       follow_redirects=True)


def create_po(client, request_id):
    """Raise a PO for a request. Returns the PO row (PurchaseOrderID, Status)."""
    client.post(f"/requests/{request_id}/po/create", follow_redirects=True)
    return db.query("SELECT PurchaseOrderID, Status FROM PurchaseOrder WHERE RequestID = %s",
                    (request_id,), fetch_one=True)


def create_temp_user(email, password=DEFAULT_PASSWORD, role_name="Project Manager"):
    """
    Insert a throwaway user with a known password so lockout tests can operate on
    a dedicated account without poisoning the shared demo users. Idempotent:
    re-creating the same email resets it to a clean, unlocked state.
    """
    import auth
    role = db.query("SELECT RoleID FROM Role WHERE role_name = %s", (role_name,),
                    fetch_one=True)["RoleID"]
    existing = db.query("SELECT UserID FROM User WHERE email = %s", (email,), fetch_one=True)
    pw_hash = auth.hash_password(password)
    if existing:
        db.execute(
            "UPDATE User SET Password = %s, failed_login_attempts = 0, locked_at = NULL "
            "WHERE email = %s", (pw_hash, email))
        return existing["UserID"]
    return db.execute(
        "INSERT INTO User (first_name, last_name, RoleID, email, Password) "
        "VALUES ('Temp', 'User', %s, %s, %s)", (role, email, pw_hash))


def user_row(email):
    return db.query(
        "SELECT failed_login_attempts, locked_at FROM User WHERE email = %s",
        (email,), fetch_one=True)
