"""
Master Data Management (F6) — definitions and DB operations for the five
lookup entities (Projects, Suppliers, Materials, Cost Codes, Users).

Each entity is described once here: how to list it, which columns to show, what
its add/edit form fields are, and how to create / update / activate /
deactivate it. The routes in app.py stay thin and drive generic list/form
templates from this registry, so adding a sixth entity later is a config block
rather than a new set of pages.

Deactivation differs by entity, matching the Phase 3 design:
  * Projects   -> Status 'On Hold' (reactivate -> 'Active')
  * Suppliers  -> ApprovalStatus 'Blacklisted' (reactivate -> 'Approved')
  * Materials / Cost Codes / Users -> IsActive flag
"""

import re

import db
import auth

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

UNIT_OPTIONS = ["bag", "kg", "m3", "m2", "ton", "drum", "pc", "lm"]
CATEGORY_OPTIONS = ["Cement", "Steel", "Blocks", "Concrete", "Waterproofing", "Finishes", "Other"]
APPROVAL_OPTIONS = ["Approved", "Pending", "Blacklisted"]
PROJECT_STATUS_OPTIONS = ["Active", "Completed", "On Hold"]


# --- lookups for FK / role dropdowns --------------------------------------

def role_options():
    rows = db.query("SELECT RoleID, role_name FROM Role ORDER BY role_name")
    return [(r["RoleID"], r["role_name"]) for r in rows]


def project_options():
    rows = db.query("SELECT ProjectID, ProjectName FROM Project ORDER BY ProjectName")
    return [(r["ProjectID"], r["ProjectName"]) for r in rows]


# --- helpers ---------------------------------------------------------------

def _truthy(form, name):
    return form.get(name) in ("on", "true", "1", True)


def _require(form, *names):
    """Return an error string for the first missing required field, else None."""
    for n in names:
        if not (form.get(n) or "").strip():
            return f"{n} is required."
    return None


# ===========================================================================
# PROJECTS
# ===========================================================================

def _projects_list():
    rows = db.query("""
        SELECT ProjectID, ProjectName, Client, StartDate, EndDate, Status
        FROM Project ORDER BY ProjectName
    """)
    for r in rows:
        r["_id"] = r["ProjectID"]
        r["_active"] = r["Status"] == "Active"
        r["_status"] = r["Status"]
    return rows


def _projects_fields(row=None):
    row = row or {}
    return [
        {"name": "ProjectName", "label": "Project Name", "type": "text",
         "value": row.get("ProjectName", ""), "required": True},
        {"name": "Client", "label": "Client", "type": "text",
         "value": row.get("Client", ""), "required": True},
        {"name": "StartDate", "label": "Start Date", "type": "date",
         "value": row.get("StartDate", ""), "required": True},
        {"name": "EndDate", "label": "End Date", "type": "date",
         "value": row.get("EndDate", ""), "required": False},
        {"name": "Status", "label": "Status", "type": "select",
         "options": [(s, s) for s in PROJECT_STATUS_OPTIONS],
         "value": row.get("Status", "Active")},
    ]


def _projects_create(form):
    err = _require(form, "ProjectName", "Client", "StartDate")
    if err:
        return False, err
    end = form.get("EndDate") or None
    if end and end < form["StartDate"]:
        return False, "End date cannot be before the start date."
    db.execute("""
        INSERT INTO Project (ProjectName, Client, StartDate, EndDate, Status)
        VALUES (%s, %s, %s, %s, %s)
    """, (form["ProjectName"].strip(), form["Client"].strip(), form["StartDate"],
          end, form.get("Status", "Active")))
    return True, None


def _projects_update(pid, form):
    err = _require(form, "ProjectName", "Client", "StartDate")
    if err:
        return False, err
    end = form.get("EndDate") or None
    if end and end < form["StartDate"]:
        return False, "End date cannot be before the start date."
    db.execute("""
        UPDATE Project SET ProjectName=%s, Client=%s, StartDate=%s, EndDate=%s, Status=%s
        WHERE ProjectID=%s
    """, (form["ProjectName"].strip(), form["Client"].strip(), form["StartDate"],
          end, form.get("Status", "Active"), pid))
    return True, None


def _projects_toggle(pid):
    row = db.query("SELECT Status FROM Project WHERE ProjectID=%s", (pid,), fetch_one=True)
    new_status = "On Hold" if row["Status"] == "Active" else "Active"
    db.execute("UPDATE Project SET Status=%s WHERE ProjectID=%s", (new_status, pid))


# ===========================================================================
# SUPPLIERS
# ===========================================================================

def _suppliers_list():
    rows = db.query("""
        SELECT SupplierID, SupplierName, ContactPerson, email, phone,
               ApprovalStatus, PerformanceScore, FrameworkAgreement
        FROM Supplier ORDER BY SupplierName
    """)
    for r in rows:
        r["_id"] = r["SupplierID"]
        r["_active"] = r["ApprovalStatus"] != "Blacklisted"
        r["_status"] = r["ApprovalStatus"]
        r["Framework"] = "Yes" if r["FrameworkAgreement"] else "No"
    return rows


def _suppliers_fields(row=None):
    row = row or {}
    return [
        {"name": "SupplierName", "label": "Supplier Name", "type": "text",
         "value": row.get("SupplierName", ""), "required": True},
        {"name": "ContactPerson", "label": "Contact Person", "type": "text",
         "value": row.get("ContactPerson", ""), "required": False},
        {"name": "email", "label": "Email", "type": "email",
         "value": row.get("email", ""), "required": False},
        {"name": "phone", "label": "Phone", "type": "text",
         "value": row.get("phone", ""), "required": False},
        {"name": "ApprovalStatus", "label": "Approval Status", "type": "select",
         "options": [(s, s) for s in APPROVAL_OPTIONS],
         "value": row.get("ApprovalStatus", "Pending")},
        {"name": "PerformanceScore", "label": "Performance Score (0–100)", "type": "number",
         "value": row.get("PerformanceScore", 75), "required": False,
         "help": "Past-performance rating used in DT-2 quotation scoring."},
        {"name": "FrameworkAgreement", "label": "Framework Agreement", "type": "checkbox",
         "value": bool(row.get("FrameworkAgreement", False))},
    ]


def _suppliers_validate(form):
    err = _require(form, "SupplierName")
    if err:
        return err
    email = (form.get("email") or "").strip()
    if email and not EMAIL_RE.match(email):
        return "Please enter a valid email address."
    perf = (form.get("PerformanceScore") or "").strip()
    if perf:
        try:
            p = int(float(perf))
            if p < 0 or p > 100:
                return "Performance score must be between 0 and 100."
        except ValueError:
            return "Performance score must be a number."
    return None


def _perf(form):
    raw = (form.get("PerformanceScore") or "").strip()
    return int(float(raw)) if raw else 75


def _suppliers_create(form):
    err = _suppliers_validate(form)
    if err:
        return False, err
    try:
        db.execute("""
            INSERT INTO Supplier (SupplierName, ContactPerson, email, phone,
                                  ApprovalStatus, PerformanceScore, FrameworkAgreement)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (form["SupplierName"].strip(), form.get("ContactPerson") or None,
              (form.get("email") or "").strip() or None, form.get("phone") or None,
              form.get("ApprovalStatus", "Pending"), _perf(form),
              _truthy(form, "FrameworkAgreement")))
    except Exception as e:
        return False, f"Could not save supplier (is the email already used?): {e}"
    return True, None


def _suppliers_update(sid, form):
    err = _suppliers_validate(form)
    if err:
        return False, err
    try:
        db.execute("""
            UPDATE Supplier SET SupplierName=%s, ContactPerson=%s, email=%s, phone=%s,
                                ApprovalStatus=%s, PerformanceScore=%s, FrameworkAgreement=%s
            WHERE SupplierID=%s
        """, (form["SupplierName"].strip(), form.get("ContactPerson") or None,
              (form.get("email") or "").strip() or None, form.get("phone") or None,
              form.get("ApprovalStatus", "Pending"), _perf(form),
              _truthy(form, "FrameworkAgreement"), sid))
    except Exception as e:
        return False, f"Could not update supplier: {e}"
    return True, None


def _suppliers_toggle(sid):
    row = db.query("SELECT ApprovalStatus FROM Supplier WHERE SupplierID=%s", (sid,), fetch_one=True)
    new_status = "Approved" if row["ApprovalStatus"] == "Blacklisted" else "Blacklisted"
    db.execute("UPDATE Supplier SET ApprovalStatus=%s WHERE SupplierID=%s", (new_status, sid))


# ===========================================================================
# MATERIALS
# ===========================================================================

def _materials_list():
    rows = db.query("""
        SELECT MaterialID, material_desc, specification, unitOfMeasure, Category, IsActive
        FROM Material ORDER BY material_desc
    """)
    for r in rows:
        r["_id"] = r["MaterialID"]
        r["_active"] = bool(r["IsActive"])
        r["_status"] = "Active" if r["IsActive"] else "Inactive"
    return rows


def _materials_fields(row=None):
    row = row or {}
    return [
        {"name": "material_desc", "label": "Description", "type": "text",
         "value": row.get("material_desc", ""), "required": True},
        {"name": "specification", "label": "Specification", "type": "text",
         "value": row.get("specification", ""), "required": False},
        {"name": "unitOfMeasure", "label": "Unit of Measure", "type": "select",
         "options": [(u, u) for u in UNIT_OPTIONS], "value": row.get("unitOfMeasure", "kg")},
        {"name": "Category", "label": "Category", "type": "select",
         "options": [(c, c) for c in CATEGORY_OPTIONS], "value": row.get("Category", "Other")},
    ]


def _materials_create(form):
    err = _require(form, "material_desc")
    if err:
        return False, err
    db.execute("""
        INSERT INTO Material (material_desc, specification, unitOfMeasure, Category)
        VALUES (%s, %s, %s, %s)
    """, (form["material_desc"].strip(), form.get("specification") or None,
          form.get("unitOfMeasure", "kg"), form.get("Category", "Other")))
    return True, None


def _materials_update(mid, form):
    err = _require(form, "material_desc")
    if err:
        return False, err
    db.execute("""
        UPDATE Material SET material_desc=%s, specification=%s, unitOfMeasure=%s, Category=%s
        WHERE MaterialID=%s
    """, (form["material_desc"].strip(), form.get("specification") or None,
          form.get("unitOfMeasure", "kg"), form.get("Category", "Other"), mid))
    return True, None


def _materials_toggle(mid):
    db.execute("UPDATE Material SET IsActive = NOT IsActive WHERE MaterialID=%s", (mid,))


# ===========================================================================
# COST CODES
# ===========================================================================

def _costcodes_list():
    rows = db.query("""
        SELECT cc.CostCodeID, cc.CodeName, cc.BudgetAmount, cc.IsActive,
               p.ProjectName
        FROM CostCode cc JOIN Project p ON p.ProjectID = cc.ProjectID
        ORDER BY p.ProjectName, cc.CodeName
    """)
    for r in rows:
        r["_id"] = r["CostCodeID"]
        r["_active"] = bool(r["IsActive"])
        r["_status"] = "Active" if r["IsActive"] else "Inactive"
    return rows


def _costcodes_fields(row=None):
    row = row or {}
    return [
        {"name": "ProjectID", "label": "Project", "type": "select",
         "options": project_options(), "value": row.get("ProjectID", "")},
        {"name": "CodeName", "label": "Code Name", "type": "text",
         "value": row.get("CodeName", ""), "required": True},
        {"name": "BudgetAmount", "label": "Budget Amount (AED)", "type": "number",
         "value": row.get("BudgetAmount", ""), "required": True},
    ]


def _costcodes_validate(form):
    err = _require(form, "ProjectID", "CodeName", "BudgetAmount")
    if err:
        return err
    try:
        if float(form["BudgetAmount"]) < 0:
            return "Budget amount cannot be negative."
    except ValueError:
        return "Budget amount must be a number."
    return None


def _costcodes_create(form):
    err = _costcodes_validate(form)
    if err:
        return False, err
    try:
        db.execute("""
            INSERT INTO CostCode (ProjectID, CodeName, BudgetAmount)
            VALUES (%s, %s, %s)
        """, (int(form["ProjectID"]), form["CodeName"].strip(), float(form["BudgetAmount"])))
    except Exception as e:
        return False, f"Could not save cost code (is the code already used on this project?): {e}"
    return True, None


def _costcodes_update(cid, form):
    err = _costcodes_validate(form)
    if err:
        return False, err
    try:
        db.execute("""
            UPDATE CostCode SET ProjectID=%s, CodeName=%s, BudgetAmount=%s WHERE CostCodeID=%s
        """, (int(form["ProjectID"]), form["CodeName"].strip(), float(form["BudgetAmount"]), cid))
    except Exception as e:
        return False, f"Could not update cost code: {e}"
    return True, None


def _costcodes_toggle(cid):
    db.execute("UPDATE CostCode SET IsActive = NOT IsActive WHERE CostCodeID=%s", (cid,))


# ===========================================================================
# USERS
# ===========================================================================

def _users_list():
    rows = db.query("""
        SELECT u.UserID, u.first_name, u.last_name, u.email, u.IsActive,
               r.role_name, r.department
        FROM User u JOIN Role r ON r.RoleID = u.RoleID
        ORDER BY u.first_name, u.last_name
    """)
    for r in rows:
        r["_id"] = r["UserID"]
        r["_active"] = bool(r["IsActive"])
        r["_status"] = "Active" if r["IsActive"] else "Inactive"
        r["Name"] = f"{r['first_name']} {r['last_name']}"
    return rows


def _users_fields(row=None):
    row = row or {}
    is_edit = bool(row)
    return [
        {"name": "first_name", "label": "First Name", "type": "text",
         "value": row.get("first_name", ""), "required": True},
        {"name": "last_name", "label": "Last Name", "type": "text",
         "value": row.get("last_name", ""), "required": True},
        {"name": "RoleID", "label": "Role", "type": "select",
         "options": role_options(), "value": row.get("RoleID", "")},
        {"name": "email", "label": "Email", "type": "email",
         "value": row.get("email", ""), "required": True},
        {"name": "Password", "label": "Password", "type": "password",
         "value": "", "required": not is_edit,
         "help": "Leave blank to keep the current password." if is_edit else None},
    ]


def _users_validate(form, require_password):
    err = _require(form, "first_name", "last_name", "RoleID", "email")
    if err:
        return err
    if not EMAIL_RE.match((form.get("email") or "").strip()):
        return "Please enter a valid email address."
    if require_password and not (form.get("Password") or "").strip():
        return "Password is required for a new user."
    return None


def _users_create(form):
    err = _users_validate(form, require_password=True)
    if err:
        return False, err
    try:
        db.execute("""
            INSERT INTO User (first_name, last_name, RoleID, email, Password)
            VALUES (%s, %s, %s, %s, %s)
        """, (form["first_name"].strip(), form["last_name"].strip(), int(form["RoleID"]),
              form["email"].strip(), auth.hash_password(form["Password"])))
    except Exception as e:
        return False, f"Could not create user (is the email already registered?): {e}"
    return True, None


def _users_update(uid, form):
    err = _users_validate(form, require_password=False)
    if err:
        return False, err
    try:
        if (form.get("Password") or "").strip():
            db.execute("""
                UPDATE User SET first_name=%s, last_name=%s, RoleID=%s, email=%s, Password=%s
                WHERE UserID=%s
            """, (form["first_name"].strip(), form["last_name"].strip(), int(form["RoleID"]),
                  form["email"].strip(), auth.hash_password(form["Password"]), uid))
        else:
            db.execute("""
                UPDATE User SET first_name=%s, last_name=%s, RoleID=%s, email=%s
                WHERE UserID=%s
            """, (form["first_name"].strip(), form["last_name"].strip(), int(form["RoleID"]),
                  form["email"].strip(), uid))
    except Exception as e:
        return False, f"Could not update user: {e}"
    return True, None


def _users_toggle(uid):
    db.execute("UPDATE User SET IsActive = NOT IsActive WHERE UserID=%s", (uid,))


def _users_get(uid):
    return db.query("""
        SELECT UserID, first_name, last_name, RoleID, email, IsActive
        FROM User WHERE UserID=%s
    """, (uid,), fetch_one=True)


# ===========================================================================
# Registry
# ===========================================================================

def _generic_get(table, pk):
    def _get(_id):
        return db.query(f"SELECT * FROM {table} WHERE {pk}=%s", (_id,), fetch_one=True)
    return _get


ENTITIES = {
    "projects": {
        "label": "Project", "plural": "Projects",
        "columns": [("Name", "ProjectName"), ("Client", "Client"),
                    ("Start", "StartDate"), ("End", "EndDate"), ("Status", "Status")],
        "list": _projects_list, "get": _generic_get("Project", "ProjectID"),
        "fields": _projects_fields, "create": _projects_create,
        "update": _projects_update, "toggle": _projects_toggle,
    },
    "suppliers": {
        "label": "Supplier", "plural": "Suppliers",
        "columns": [("Name", "SupplierName"), ("Contact", "ContactPerson"),
                    ("Email", "email"), ("Perf.", "PerformanceScore"),
                    ("Framework", "Framework"), ("Status", "ApprovalStatus")],
        "list": _suppliers_list, "get": _generic_get("Supplier", "SupplierID"),
        "fields": _suppliers_fields, "create": _suppliers_create,
        "update": _suppliers_update, "toggle": _suppliers_toggle,
    },
    "materials": {
        "label": "Material", "plural": "Materials",
        "columns": [("Description", "material_desc"), ("Specification", "specification"),
                    ("Unit", "unitOfMeasure"), ("Category", "Category"), ("Status", "_status")],
        "list": _materials_list, "get": _generic_get("Material", "MaterialID"),
        "fields": _materials_fields, "create": _materials_create,
        "update": _materials_update, "toggle": _materials_toggle,
    },
    "costcodes": {
        "label": "Cost Code", "plural": "Cost Codes",
        "columns": [("Project", "ProjectName"), ("Code", "CodeName"),
                    ("Budget (AED)", "BudgetAmount"), ("Status", "_status")],
        "list": _costcodes_list, "get": _generic_get("CostCode", "CostCodeID"),
        "fields": _costcodes_fields, "create": _costcodes_create,
        "update": _costcodes_update, "toggle": _costcodes_toggle,
    },
    "users": {
        "label": "User", "plural": "Users",
        "columns": [("Name", "Name"), ("Email", "email"),
                    ("Role", "role_name"), ("Department", "department"), ("Status", "_status")],
        "list": _users_list, "get": _users_get,
        "fields": _users_fields, "create": _users_create,
        "update": _users_update, "toggle": _users_toggle,
    },
}

# Order shown in the sidebar.
ENTITY_ORDER = ["projects", "suppliers", "materials", "costcodes", "users"]
