"""
CPTS — Construction Procurement Tracking System
Phase 4 implementation, core workflow scope.

Forms implemented: F1 (Login), F2 (Material Request), F3 (Approval Inbox)
Reports implemented: R1 (My Requests), R2 (Pending Approvals)

Run with:
    pip install -r requirements.txt
    python app.py
Then open http://localhost:5000
"""

import os

from flask import Flask, render_template, request, redirect, url_for, flash, session
from datetime import datetime, date

import db
import auth
import master_data
import exports
import ai
import reporting
import setup as setup_module
from decision_tables import (
    required_approvers_request_stage,
    can_user_act_on_approval,
    next_pending_approval_role,
    APPROVAL_ROLE_TO_USER_ROLE,
    po_approval_plan,
    recommend_quotation,
)

app = Flask(__name__)

# --- Session secret key ---------------------------------------------------
# A foundation must not ship a known, hardcoded session key (it would let anyone
# forge a logged-in session). Rules:
#   * A real key set via FLASK_SECRET_KEY is always used.
#   * If it's missing or still the placeholder:
#       - in production (APP_ENV=production) -> refuse to start, loudly.
#       - otherwise -> generate a random ephemeral key so the app still runs,
#         but warn that sessions won't survive a restart until a real key is set.
_INSECURE_DEFAULT = "dev-insecure-change-me"
_secret = os.environ.get("FLASK_SECRET_KEY", "")
if _secret and _secret != _INSECURE_DEFAULT:
    app.secret_key = _secret
elif os.environ.get("APP_ENV", "").lower() == "production":
    raise RuntimeError(
        "FLASK_SECRET_KEY is not set (or is the insecure default) while "
        "APP_ENV=production. Set a strong random value, e.g.:\n"
        "  python -c \"import secrets; print(secrets.token_hex(32))\""
    )
else:
    import secrets
    app.secret_key = secrets.token_hex(32)
    print("[app] WARNING: no FLASK_SECRET_KEY set — using a random ephemeral key. "
          "Sessions will not persist across restarts. Set FLASK_SECRET_KEY for a stable key.")


# ===========================================================================
# F1 — LOGIN / LOGOUT
# ===========================================================================

@app.route("/")
def index():
    """Home redirects to dashboard if logged in, login page otherwise."""
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    setup_needed = not setup_module.setup_complete()
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Please enter both email and password.", "danger")
            return render_template("login.html", setup_needed=setup_needed)

        user, status = auth.authenticate(email, password)
        if status == "locked":
            flash("This account is locked after too many failed attempts. "
                  "Please contact your administrator.", "danger")
            return render_template("login.html", setup_needed=setup_needed)
        if status != "ok":
            flash("Email or password is incorrect.", "danger")
            return render_template("login.html", setup_needed=setup_needed)

        auth.login_user(user)
        flash(f"Welcome, {user['first_name']}!", "success")
        return redirect(url_for("dashboard"))

    return render_template("login.html", setup_needed=setup_needed)


@app.route("/logout")
def logout():
    auth.logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


@app.route("/setup", methods=["GET", "POST"])
def setup():
    """One-time creation of the first administrator. Closes once any user exists."""
    if setup_module.setup_complete():
        flash("Setup is already complete. Please log in.", "info")
        return redirect(url_for("login"))

    if request.method == "POST":
        ok, err = setup_module.create_admin(
            request.form.get("first_name"), request.form.get("last_name"),
            request.form.get("email"), request.form.get("password"))
        if ok:
            flash("Administrator account created. Please log in.", "success")
            return redirect(url_for("login"))
        flash(err, "danger")
        return render_template("setup.html", form=request.form)

    return render_template("setup.html", form={})


# ===========================================================================
# DASHBOARD — role-based landing page
# ===========================================================================

@app.route("/dashboard")
@auth.login_required
def dashboard():
    user = auth.current_user()
    return render_template("dashboard.html", user=user)


# ===========================================================================
# F2 — MATERIAL REQUEST FORM (create new request)
# ===========================================================================

@app.route("/requests/new", methods=["GET", "POST"])
@auth.login_required
@auth.role_required("Site Engineer", "Quantity Surveyor", "Project Manager")
def new_request():
    user = auth.current_user()

    # Load dropdowns for the form
    cost_codes = db.query("""
        SELECT cc.CostCodeID, cc.CodeName, cc.BudgetAmount,
               p.ProjectID, p.ProjectName
        FROM CostCode cc
        JOIN Project p ON p.ProjectID = cc.ProjectID
        WHERE cc.IsActive = TRUE AND p.Status = 'Active'
        ORDER BY p.ProjectName, cc.CodeName
    """)
    materials = db.query("""
        SELECT MaterialID, material_desc, unitOfMeasure, Category
        FROM Material
        WHERE IsActive = TRUE
        ORDER BY Category, material_desc
    """)

    if request.method == "POST":
        # Extract header fields
        cost_code_id = request.form.get("cost_code_id")
        required_by_date = request.form.get("required_by_date")
        estimated_value = request.form.get("estimated_value")
        delivery_location = request.form.get("delivery_location", "").strip()
        special_notes = request.form.get("special_notes", "").strip()

        # Extract line items (lists of parallel form fields)
        material_ids = request.form.getlist("material_id[]")
        quantities = request.form.getlist("quantity[]")
        spec_refs = request.form.getlist("spec_reference[]")

        # ---- Validation ----
        errors = []
        if not cost_code_id:
            errors.append("Please select a cost code.")
        if not required_by_date:
            errors.append("Please enter a required by date.")
        else:
            try:
                rb = datetime.strptime(required_by_date, "%Y-%m-%d").date()
                if rb <= date.today():
                    errors.append("Required by date must be at least one day after today.")
            except ValueError:
                errors.append("Required by date is not a valid date.")

        try:
            est_val = float(estimated_value)
            if est_val <= 0:
                errors.append("Estimated value must be greater than 0.")
        except (TypeError, ValueError):
            errors.append("Please enter a valid estimated value.")
            est_val = 0

        if special_notes and len(special_notes) > 500:
            errors.append("Special notes cannot exceed 500 characters.")

        # Filter line items to those with non-empty material+quantity
        valid_lines = []
        for mid, qty, spec in zip(material_ids, quantities, spec_refs):
            if not mid or not qty:
                continue
            try:
                qty_f = float(qty)
                if qty_f <= 0:
                    errors.append(f"Quantity must be greater than 0 (line with material ID {mid}).")
                    continue
                valid_lines.append((int(mid), qty_f, spec.strip() or None))
            except ValueError:
                errors.append(f"Invalid quantity '{qty}'.")

        if not valid_lines:
            errors.append("Please add at least one material line.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("new_request.html",
                                   user=user,
                                   cost_codes=cost_codes,
                                   materials=materials,
                                   form=request.form)

        # ---- Insert request + lines in a single transaction ----
        try:
            request_sql = """
                INSERT INTO MaterialRequest
                    (CostCodeID, RequestedBy, RequiredByDate, EstimatedValue,
                     DeliveryLocation, Status, SpecialNotes)
                VALUES (%s, %s, %s, %s, %s, 'Pending', %s)
            """
            stmts = [(request_sql, (
                int(cost_code_id),
                user["user_id"],
                required_by_date,
                est_val,
                delivery_location or None,
                special_notes or None,
            ))]
            ids = db.execute_many(stmts)
            request_id = ids[0]

            # Insert lines
            line_stmts = []
            for mid, qty, spec in valid_lines:
                line_stmts.append((
                    "INSERT INTO RequestLine (RequestID, MaterialID, Quantity, SpecReference) VALUES (%s, %s, %s, %s)",
                    (request_id, mid, qty, spec)
                ))
            db.execute_many(line_stmts)

            flash(f"Material Request {request_id} submitted successfully and is now pending approval.",
                  "success")
            return redirect(url_for("my_requests"))

        except Exception as e:
            flash(f"Could not save request: {e}", "danger")
            return render_template("new_request.html",
                                   user=user,
                                   cost_codes=cost_codes,
                                   materials=materials,
                                   form=request.form)

    # GET request — empty form
    return render_template("new_request.html",
                           user=user,
                           cost_codes=cost_codes,
                           materials=materials,
                           form={})


# ===========================================================================
# R1 — MY REQUESTS STATUS REPORT
# ===========================================================================

def _my_requests_data(user_id):
    return db.query("""
        SELECT
            mr.RequestID, mr.RequiredByDate, mr.EstimatedValue, mr.Status,
            p.ProjectName, cc.CodeName AS CostCode,
            (SELECT al.ApprovalRole FROM ApprovalLog al
             WHERE al.RequestID = mr.RequestID
             ORDER BY al.DecisionDate DESC LIMIT 1) AS LastAction
        FROM MaterialRequest mr
        JOIN CostCode cc ON cc.CostCodeID = mr.CostCodeID
        JOIN Project p   ON p.ProjectID   = cc.ProjectID
        WHERE mr.RequestedBy = %s
        ORDER BY mr.RequestDate DESC
    """, (user_id,))


@app.route("/requests/mine")
@auth.login_required
def my_requests():
    user = auth.current_user()
    rows = _my_requests_data(user["user_id"])
    return render_template("my_requests.html", user=user, requests=rows)


@app.route("/requests/mine/export.xlsx")
@auth.login_required
def my_requests_export():
    user = auth.current_user()
    rows = _my_requests_data(user["user_id"])
    columns = [("Request ID", "RequestID"), ("Project", "ProjectName"),
               ("Cost Code", "CostCode"), ("Estimated Value (AED)", "EstimatedValue"),
               ("Required By", "RequiredByDate"), ("Status", "Status"),
               ("Last Action", "LastAction")]
    return exports.xlsx_response("my_requests.xlsx", "My Requests", columns, rows)


# ===========================================================================
# F3 — REQUEST APPROVAL INBOX
# ===========================================================================

@app.route("/approvals")
@auth.login_required
@auth.role_required("Project Manager", "Procurement Manager",
                    "Commercial Manager", "General Manager")
def approval_inbox():
    user = auth.current_user()

    # Fetch all 'Pending' requests, then filter in Python by who's next to approve.
    # For a course project this is fine; in production you'd push the filter into SQL.
    pending = db.query("""
        SELECT
            mr.RequestID, mr.RequiredByDate, mr.EstimatedValue, mr.RequestDate,
            p.ProjectName, cc.CodeName AS CostCode,
            CONCAT(u.first_name, ' ', u.last_name) AS Requester,
            TIMESTAMPDIFF(HOUR, mr.RequestDate, NOW()) AS AgingHours
        FROM MaterialRequest mr
        JOIN CostCode cc ON cc.CostCodeID = mr.CostCodeID
        JOIN Project p   ON p.ProjectID   = cc.ProjectID
        JOIN User u      ON u.UserID      = mr.RequestedBy
        WHERE mr.Status = 'Pending'
        ORDER BY mr.RequestDate ASC
    """)

    inbox = []
    for r in pending:
        # Get list of approval role codes that have already approved this request
        existing = db.query("""
            SELECT ApprovalRole FROM ApprovalLog
            WHERE RequestID = %s AND Decision = 'Approved'
        """, (r["RequestID"],))
        existing_codes = [e["ApprovalRole"] for e in existing]

        next_role = next_pending_approval_role(r["EstimatedValue"], existing_codes)
        if next_role and can_user_act_on_approval(user["role_name"], next_role):
            r["NextApprovalRole"] = next_role
            inbox.append(r)

    return render_template("approval_inbox.html", user=user, inbox=inbox)


@app.route("/approvals/<int:request_id>/<action>", methods=["POST"])
@auth.login_required
@auth.role_required("Project Manager", "Procurement Manager",
                    "Commercial Manager", "General Manager")
def submit_approval(request_id, action):
    """Handle Approve / Reject / Send Back actions from the inbox."""
    user = auth.current_user()
    comment = request.form.get("comment", "").strip()

    if action not in ("approve", "reject", "send_back"):
        flash("Invalid action.", "danger")
        return redirect(url_for("approval_inbox"))

    if action in ("reject", "send_back") and len(comment) < 1:
        flash("A comment is required when rejecting or sending back a request.", "danger")
        return redirect(url_for("approval_inbox"))

    # Fetch the request
    req = db.query(
        "SELECT RequestID, EstimatedValue, Status FROM MaterialRequest WHERE RequestID = %s",
        (request_id,), fetch_one=True
    )
    if not req or req["Status"] != "Pending":
        flash("This request is not currently pending approval.", "danger")
        return redirect(url_for("approval_inbox"))

    # Determine which approval role this user is acting in
    existing = db.query(
        "SELECT ApprovalRole FROM ApprovalLog WHERE RequestID = %s AND Decision = 'Approved'",
        (request_id,)
    )
    existing_codes = [e["ApprovalRole"] for e in existing]
    next_role = next_pending_approval_role(req["EstimatedValue"], existing_codes)

    if not next_role:
        flash("This request already has all required approvals.", "info")
        return redirect(url_for("approval_inbox"))

    if not can_user_act_on_approval(user["role_name"], next_role):
        flash("You are not the next required approver for this request.", "danger")
        return redirect(url_for("approval_inbox"))

    # Map action -> Decision enum value
    decision_map = {"approve": "Approved", "reject": "Rejected", "send_back": "Sent Back"}
    decision = decision_map[action]

    # Insert approval log entry
    db.execute("""
        INSERT INTO ApprovalLog (RequestID, ApproverUserID, ApprovalRole, Decision, Comments)
        VALUES (%s, %s, %s, %s, %s)
    """, (request_id, user["user_id"], next_role, decision, comment or None))

    # Update request status based on the decision
    if decision == "Rejected":
        db.execute("UPDATE MaterialRequest SET Status = 'Rejected' WHERE RequestID = %s",
                   (request_id,))
        flash(f"Request {request_id} has been rejected.", "info")
    elif decision == "Sent Back":
        db.execute("UPDATE MaterialRequest SET Status = 'Sent Back' WHERE RequestID = %s",
                   (request_id,))
        flash(f"Request {request_id} has been sent back to the requester.", "info")
    else:
        # Approved — check if more approvals are needed
        new_existing = existing_codes + [next_role]
        still_pending = next_pending_approval_role(req["EstimatedValue"], new_existing)
        if still_pending is None:
            db.execute("UPDATE MaterialRequest SET Status = 'Approved' WHERE RequestID = %s",
                       (request_id,))
            flash(f"Request {request_id} fully approved.", "success")
        else:
            flash(f"Request {request_id} approved at your level. "
                  f"Now pending {APPROVAL_ROLE_TO_USER_ROLE[still_pending]}.", "success")

    return redirect(url_for("approval_inbox"))


# ===========================================================================
# R2 — PENDING APPROVALS REPORT
# ===========================================================================

def _pending_data():
    rows = db.query("""
        SELECT
            mr.RequestID, mr.EstimatedValue, mr.Status, mr.RequestDate,
            p.ProjectName,
            CONCAT(u.first_name, ' ', u.last_name) AS Requester,
            TIMESTAMPDIFF(HOUR,
                COALESCE((SELECT MAX(DecisionDate) FROM ApprovalLog
                          WHERE RequestID = mr.RequestID), mr.RequestDate),
                NOW()) AS AgingHours
        FROM MaterialRequest mr
        JOIN CostCode cc ON cc.CostCodeID = mr.CostCodeID
        JOIN Project p   ON p.ProjectID   = cc.ProjectID
        JOIN User u      ON u.UserID      = mr.RequestedBy
        WHERE mr.Status = 'Pending'
        ORDER BY AgingHours DESC
    """)
    for r in rows:
        existing = db.query(
            "SELECT ApprovalRole FROM ApprovalLog WHERE RequestID = %s AND Decision = 'Approved'",
            (r["RequestID"],)
        )
        existing_codes = [e["ApprovalRole"] for e in existing]
        next_role = next_pending_approval_role(r["EstimatedValue"], existing_codes)
        r["PendingWith"] = APPROVAL_ROLE_TO_USER_ROLE.get(next_role, "—")
    return rows


@app.route("/reports/pending")
@auth.login_required
@auth.role_required("Project Manager", "Procurement Manager",
                    "Commercial Manager", "General Manager")
def pending_approvals():
    user = auth.current_user()
    rows = _pending_data()
    return render_template("pending_approvals.html", user=user, rows=rows)


@app.route("/reports/pending/export.xlsx")
@auth.login_required
@auth.role_required("Project Manager", "Procurement Manager",
                    "Commercial Manager", "General Manager")
def pending_export():
    rows = _pending_data()
    columns = [("Request ID", "RequestID"), ("Project", "ProjectName"),
               ("Requester", "Requester"), ("Estimated Value (AED)", "EstimatedValue"),
               ("Pending With", "PendingWith"), ("Aging (hours)", "AgingHours")]
    return exports.xlsx_response("pending_approvals.xlsx", "Pending Approvals", columns, rows)


# ===========================================================================
# REQUEST DETAIL — read-only view (used from My Requests and Approval Inbox)
# ===========================================================================

@app.route("/requests/<int:request_id>")
@auth.login_required
def request_detail(request_id):
    user = auth.current_user()
    req = db.query("""
        SELECT mr.*, p.ProjectName, cc.CodeName AS CostCode,
               CONCAT(u.first_name, ' ', u.last_name) AS RequesterName
        FROM MaterialRequest mr
        JOIN CostCode cc ON cc.CostCodeID = mr.CostCodeID
        JOIN Project p   ON p.ProjectID   = cc.ProjectID
        JOIN User u      ON u.UserID      = mr.RequestedBy
        WHERE mr.RequestID = %s
    """, (request_id,), fetch_one=True)

    if not req:
        flash("Request not found.", "danger")
        return redirect(url_for("dashboard"))

    lines = db.query("""
        SELECT rl.RequestLineID, rl.Quantity, rl.SpecReference,
               m.material_desc, m.unitOfMeasure, m.Category
        FROM RequestLine rl
        JOIN Material m ON m.MaterialID = rl.MaterialID
        WHERE rl.RequestID = %s
    """, (request_id,))

    approvals = db.query("""
        SELECT al.ApprovalRole, al.Decision, al.DecisionDate, al.Comments,
               CONCAT(u.first_name, ' ', u.last_name) AS Approver
        FROM ApprovalLog al
        JOIN User u ON u.UserID = al.ApproverUserID
        WHERE al.RequestID = %s
        ORDER BY al.DecisionDate ASC
    """, (request_id,))

    # --- Procurement stage data (quotations, comparison, purchase order) ---
    quotations = db.query("""
        SELECT q.QuotationID, q.SubmittedDate, q.valid_until, q.lead_time_days,
               q.PaymentTerms, q.SpecDeviationFlag, q.TechCompliant,
               s.SupplierName, s.FrameworkAgreement,
               COALESCE((SELECT SUM(ql.LineTotal) FROM QuotationLine ql
                         WHERE ql.QuotationID = q.QuotationID), 0) AS TotalPrice
        FROM Quotation q
        JOIN Supplier s ON s.SupplierID = q.SupplierID
        WHERE q.RequestID = %s
        ORDER BY q.QuotationID
    """, (request_id,))

    comparison = db.query("""
        SELECT c.ComparisonID, c.RecommendedQuotationID, c.OverrideReason,
               c.PreparedDate, CONCAT(u.first_name, ' ', u.last_name) AS PreparedByName,
               s.SupplierName AS RecommendedSupplier
        FROM Comparison c
        JOIN User u ON u.UserID = c.PreparedBy
        LEFT JOIN Quotation q ON q.QuotationID = c.RecommendedQuotationID
        LEFT JOIN Supplier s ON s.SupplierID = q.SupplierID
        WHERE c.RequestID = %s
    """, (request_id,), fetch_one=True)

    purchase_order = db.query("""
        SELECT po.PurchaseOrderID, po.IssueDate, po.Status,
               s.SupplierName, s.FrameworkAgreement,
               COALESCE((SELECT SUM(ql.LineTotal) FROM QuotationLine ql
                         WHERE ql.QuotationID = po.QuotationID), 0) AS POValue
        FROM PurchaseOrder po
        JOIN Quotation q ON q.QuotationID = po.QuotationID
        JOIN Supplier s ON s.SupplierID = q.SupplierID
        WHERE po.RequestID = %s
    """, (request_id,), fetch_one=True)

    po_approvals = []
    if purchase_order:
        po_approvals = db.query("""
            SELECT al.ApprovalRole, al.Decision, al.DecisionDate, al.Comments,
                   CONCAT(u.first_name, ' ', u.last_name) AS Approver
            FROM ApprovalLog al
            JOIN User u ON u.UserID = al.ApproverUserID
            WHERE al.PurchaseOrderID = %s
            ORDER BY al.DecisionDate ASC
        """, (purchase_order["PurchaseOrderID"],))

    return render_template("request_detail.html",
                           user=user, request=req, lines=lines, approvals=approvals,
                           quotations=quotations, comparison=comparison,
                           purchase_order=purchase_order, po_approvals=po_approvals)


# ===========================================================================
# F4 — QUOTATION COMPARISON (procurement stage)
# ===========================================================================

PROCUREMENT_ROLES = ("Procurement Officer", "Procurement Manager")
PAYMENT_TERMS = ("Advance", "Net 30", "Net 60", "Net 90", "On Delivery")


def _load_request_or_redirect(request_id):
    """Helper: fetch a request with project/cost code, or None."""
    return db.query("""
        SELECT mr.RequestID, mr.EstimatedValue, mr.Status,
               p.ProjectName, cc.CodeName AS CostCode
        FROM MaterialRequest mr
        JOIN CostCode cc ON cc.CostCodeID = mr.CostCodeID
        JOIN Project p   ON p.ProjectID   = cc.ProjectID
        WHERE mr.RequestID = %s
    """, (request_id,), fetch_one=True)


@app.route("/requests/<int:request_id>/quotations/new", methods=["GET", "POST"])
@auth.login_required
@auth.role_required(*PROCUREMENT_ROLES)
def add_quotation(request_id):
    user = auth.current_user()
    req = _load_request_or_redirect(request_id)
    if not req:
        flash("Request not found.", "danger")
        return redirect(url_for("dashboard"))
    if req["Status"] != "Approved":
        flash("Quotations can only be added to approved requests.", "danger")
        return redirect(url_for("request_detail", request_id=request_id))

    lines = db.query("""
        SELECT rl.RequestLineID, rl.Quantity, rl.SpecReference,
               m.material_desc, m.unitOfMeasure
        FROM RequestLine rl
        JOIN Material m ON m.MaterialID = rl.MaterialID
        WHERE rl.RequestID = %s
        ORDER BY rl.RequestLineID
    """, (request_id,))

    suppliers = db.query("""
        SELECT SupplierID, SupplierName, FrameworkAgreement
        FROM Supplier
        WHERE ApprovalStatus = 'Approved'
        ORDER BY SupplierName
    """)

    if request.method == "POST":
        supplier_id = request.form.get("supplier_id")
        submitted_date = request.form.get("submitted_date")
        valid_until = request.form.get("valid_until")
        lead_time_days = request.form.get("lead_time_days")
        payment_terms = request.form.get("payment_terms")
        tech_compliant = request.form.get("tech_compliant") == "on"
        spec_deviation = request.form.get("spec_deviation") == "on"

        errors = []
        if not supplier_id:
            errors.append("Please select a supplier.")
        if not submitted_date:
            errors.append("Please enter the submitted date.")
        if not valid_until:
            errors.append("Please enter the valid-until date.")
        if submitted_date and valid_until and valid_until < submitted_date:
            errors.append("Valid-until date cannot be before the submitted date.")
        try:
            lead = int(lead_time_days)
            if lead < 1:
                errors.append("Lead time must be at least 1 day.")
        except (TypeError, ValueError):
            errors.append("Please enter a valid lead time in days.")
            lead = 0
        if payment_terms not in PAYMENT_TERMS:
            errors.append("Please select valid payment terms.")

        # Unit prices, one per request line
        line_prices = {}
        for line in lines:
            raw = request.form.get(f"unit_price_{line['RequestLineID']}", "").strip()
            try:
                price = float(raw)
                if price <= 0:
                    errors.append(f"Unit price for {line['material_desc']} must be greater than 0.")
                else:
                    line_prices[line["RequestLineID"]] = (price, float(line["Quantity"]))
            except ValueError:
                errors.append(f"Please enter a valid unit price for {line['material_desc']}.")

        # Prevent a duplicate quotation from the same supplier
        if supplier_id:
            dup = db.query(
                "SELECT QuotationID FROM Quotation WHERE RequestID = %s AND SupplierID = %s",
                (request_id, supplier_id), fetch_one=True
            )
            if dup:
                errors.append("This supplier has already submitted a quotation for this request.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("add_quotation.html", user=user, request=req,
                                   lines=lines, suppliers=suppliers,
                                   payment_terms=PAYMENT_TERMS, form=request.form)

        try:
            quotation_id = db.execute("""
                INSERT INTO Quotation
                    (RequestID, SupplierID, SubmittedDate, valid_until, lead_time_days,
                     PaymentTerms, SpecDeviationFlag, TechCompliant)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (request_id, int(supplier_id), submitted_date, valid_until, lead,
                  payment_terms, spec_deviation, tech_compliant))

            line_stmts = []
            for line_id, (price, qty) in line_prices.items():
                line_stmts.append((
                    "INSERT INTO QuotationLine (QuotationID, RequestLineID, UnitPrice, LineTotal) "
                    "VALUES (%s, %s, %s, %s)",
                    (quotation_id, line_id, price, round(price * qty, 2))
                ))
            db.execute_many(line_stmts)

            flash(f"Quotation {quotation_id} recorded. Add more or move to comparison.", "success")
            return redirect(url_for("compare_quotations", request_id=request_id))
        except Exception as e:
            flash(f"Could not save quotation: {e}", "danger")

    return render_template("add_quotation.html", user=user, request=req,
                           lines=lines, suppliers=suppliers,
                           payment_terms=PAYMENT_TERMS, form={})


@app.route("/requests/<int:request_id>/compare", methods=["GET", "POST"])
@auth.login_required
@auth.role_required(*PROCUREMENT_ROLES)
def compare_quotations(request_id):
    user = auth.current_user()
    req = _load_request_or_redirect(request_id)
    if not req:
        flash("Request not found.", "danger")
        return redirect(url_for("dashboard"))

    quotations = db.query("""
        SELECT q.QuotationID, q.SubmittedDate, q.valid_until, q.lead_time_days,
               q.PaymentTerms, q.SpecDeviationFlag, q.TechCompliant,
               s.SupplierName, s.FrameworkAgreement, s.PerformanceScore,
               COALESCE((SELECT SUM(ql.LineTotal) FROM QuotationLine ql
                         WHERE ql.QuotationID = q.QuotationID), 0) AS TotalPrice
        FROM Quotation q
        JOIN Supplier s ON s.SupplierID = q.SupplierID
        WHERE q.RequestID = %s
        ORDER BY q.QuotationID
    """, (request_id,))

    # Apply DT-2 weighted scoring to get the system recommendation + breakdown.
    recommended_id, reason, quotations = (
        recommend_quotation(quotations) if quotations else (None, "", []))

    existing = db.query("SELECT RecommendedQuotationID, OverrideReason FROM Comparison "
                        "WHERE RequestID = %s", (request_id,), fetch_one=True)

    if request.method == "POST":
        if req["Status"] != "Approved":
            flash("A recommendation can only be confirmed on an approved request.", "danger")
            return redirect(url_for("request_detail", request_id=request_id))
        chosen = request.form.get("recommended_quotation_id")
        override_reason = request.form.get("override_reason", "").strip()
        if not chosen:
            flash("Please select a quotation to recommend.", "danger")
            return redirect(url_for("compare_quotations", request_id=request_id))
        chosen_id = int(chosen)
        # If the officer overrides the DT-2 recommendation, a reason is required
        if recommended_id and chosen_id != recommended_id and not override_reason:
            flash("Selecting a different quotation than the system recommendation requires a reason.",
                  "danger")
            return redirect(url_for("compare_quotations", request_id=request_id))

        if existing:
            db.execute("""
                UPDATE Comparison SET PreparedBy = %s, RecommendedQuotationID = %s,
                       OverrideReason = %s, PreparedDate = NOW()
                WHERE RequestID = %s
            """, (user["user_id"], chosen_id, override_reason or None, request_id))
        else:
            db.execute("""
                INSERT INTO Comparison (RequestID, PreparedBy, RecommendedQuotationID, OverrideReason)
                VALUES (%s, %s, %s, %s)
            """, (request_id, user["user_id"], chosen_id, override_reason or None))

        flash("Recommendation saved. You can now raise the purchase order.", "success")
        return redirect(url_for("request_detail", request_id=request_id))

    return render_template("compare_quotations.html", user=user, request=req,
                           quotations=quotations, recommended_id=recommended_id,
                           reason=reason, existing=existing)


# ===========================================================================
# F5 — PURCHASE ORDER CREATION, APPROVAL & ISSUANCE
# ===========================================================================

@app.route("/requests/<int:request_id>/po/create", methods=["POST"])
@auth.login_required
@auth.role_required(*PROCUREMENT_ROLES)
def create_po(request_id):
    user = auth.current_user()
    req = db.query("SELECT RequestID, EstimatedValue, Status FROM MaterialRequest "
                  "WHERE RequestID = %s", (request_id,), fetch_one=True)
    if not req:
        flash("Request not found.", "danger")
        return redirect(url_for("dashboard"))
    if req["Status"] != "Approved":
        flash("A purchase order can only be raised for an approved request.", "danger")
        return redirect(url_for("request_detail", request_id=request_id))
    if db.query("SELECT PurchaseOrderID FROM PurchaseOrder WHERE RequestID = %s",
                (request_id,), fetch_one=True):
        flash("A purchase order already exists for this request.", "info")
        return redirect(url_for("request_detail", request_id=request_id))

    comp = db.query("""
        SELECT c.RecommendedQuotationID, s.FrameworkAgreement, s.SupplierName
        FROM Comparison c
        JOIN Quotation q ON q.QuotationID = c.RecommendedQuotationID
        JOIN Supplier s ON s.SupplierID = q.SupplierID
        WHERE c.RequestID = %s
    """, (request_id,), fetch_one=True)
    if not comp or not comp["RecommendedQuotationID"]:
        flash("Record a quotation recommendation before raising the purchase order.", "danger")
        return redirect(url_for("compare_quotations", request_id=request_id))

    po_id = db.execute("""
        INSERT INTO PurchaseOrder (RequestID, QuotationID, IssueDate, Status)
        VALUES (%s, %s, CURDATE(), 'Pending')
    """, (request_id, comp["RecommendedQuotationID"]))

    mode, role = po_approval_plan(req["EstimatedValue"], bool(comp["FrameworkAgreement"]))

    if mode == "auto":
        # DT-1 Rule R1 — framework supplier under 5K: auto-approve and issue
        db.execute("""
            INSERT INTO ApprovalLog (PurchaseOrderID, ApproverUserID, ApprovalRole, Decision, Comments)
            VALUES (%s, %s, %s, 'Approved', %s)
        """, (po_id, user["user_id"], role,
              "Auto-approved under DT-1 Rule R1 (framework supplier, value below 5,000 AED)."))
        db.execute("UPDATE PurchaseOrder SET Status = 'Issued' WHERE PurchaseOrderID = %s", (po_id,))
        flash(f"PO {po_id} auto-approved under DT-1 R1 ({comp['SupplierName']}) and issued.",
              "success")
    else:
        flash(f"PO {po_id} created and sent to the Procurement Manager for approval.", "success")

    return redirect(url_for("request_detail", request_id=request_id))


@app.route("/po")
@auth.login_required
@auth.role_required("Procurement Manager")
def po_inbox():
    user = auth.current_user()
    rows = db.query("""
        SELECT po.PurchaseOrderID, po.IssueDate, po.Status,
               mr.RequestID, mr.EstimatedValue,
               p.ProjectName, s.SupplierName, s.FrameworkAgreement,
               COALESCE((SELECT SUM(ql.LineTotal) FROM QuotationLine ql
                         WHERE ql.QuotationID = po.QuotationID), 0) AS POValue
        FROM PurchaseOrder po
        JOIN Quotation q ON q.QuotationID = po.QuotationID
        JOIN Supplier s  ON s.SupplierID  = q.SupplierID
        JOIN MaterialRequest mr ON mr.RequestID = po.RequestID
        JOIN CostCode cc ON cc.CostCodeID = mr.CostCodeID
        JOIN Project p   ON p.ProjectID   = cc.ProjectID
        WHERE po.Status = 'Pending'
        ORDER BY po.PurchaseOrderID ASC
    """)
    return render_template("po_inbox.html", user=user, inbox=rows)


@app.route("/po/<int:po_id>/<action>", methods=["POST"])
@auth.login_required
@auth.role_required("Procurement Manager")
def submit_po_decision(po_id, action):
    user = auth.current_user()
    comment = request.form.get("comment", "").strip()
    if action not in ("approve", "reject"):
        flash("Invalid action.", "danger")
        return redirect(url_for("po_inbox"))
    if action == "reject" and not comment:
        flash("A comment is required when rejecting a purchase order.", "danger")
        return redirect(url_for("po_inbox"))

    po = db.query("SELECT PurchaseOrderID, RequestID, Status FROM PurchaseOrder "
                  "WHERE PurchaseOrderID = %s", (po_id,), fetch_one=True)
    if not po or po["Status"] != "Pending":
        flash("This purchase order is not pending approval.", "danger")
        return redirect(url_for("po_inbox"))

    decision = "Approved" if action == "approve" else "Rejected"
    db.execute("""
        INSERT INTO ApprovalLog (PurchaseOrderID, ApproverUserID, ApprovalRole, Decision, Comments)
        VALUES (%s, %s, 'PrM', %s, %s)
    """, (po_id, user["user_id"], decision, comment or None))

    if action == "approve":
        db.execute("UPDATE PurchaseOrder SET Status = 'Issued' WHERE PurchaseOrderID = %s", (po_id,))
        flash(f"PO {po_id} approved and issued.", "success")
    else:
        db.execute("UPDATE PurchaseOrder SET Status = 'Cancelled' WHERE PurchaseOrderID = %s", (po_id,))
        flash(f"PO {po_id} rejected and cancelled.", "info")

    return redirect(url_for("po_inbox"))


# ===========================================================================
# R3 — PO ISSUANCE SUMMARY REPORT
# ===========================================================================

PO_REPORT_ROLES = ("Project Manager", "Procurement Manager", "Commercial Manager",
                   "General Manager", "Procurement Officer")


def _po_summary_data():
    return db.query("""
        SELECT po.PurchaseOrderID, po.IssueDate, po.Status,
               mr.RequestID, mr.EstimatedValue,
               p.ProjectName, s.SupplierName, s.FrameworkAgreement,
               COALESCE((SELECT SUM(ql.LineTotal) FROM QuotationLine ql
                         WHERE ql.QuotationID = po.QuotationID), 0) AS POValue
        FROM PurchaseOrder po
        JOIN Quotation q ON q.QuotationID = po.QuotationID
        JOIN Supplier s  ON s.SupplierID  = q.SupplierID
        JOIN MaterialRequest mr ON mr.RequestID = po.RequestID
        JOIN CostCode cc ON cc.CostCodeID = mr.CostCodeID
        JOIN Project p   ON p.ProjectID   = cc.ProjectID
        ORDER BY po.PurchaseOrderID DESC
    """)


@app.route("/reports/po")
@auth.login_required
@auth.role_required(*PO_REPORT_ROLES)
def po_summary():
    user = auth.current_user()
    rows = _po_summary_data()
    totals = {
        "issued": sum(float(r["POValue"]) for r in rows if r["Status"] == "Issued"),
        "count_issued": sum(1 for r in rows if r["Status"] == "Issued"),
        "count_pending": sum(1 for r in rows if r["Status"] == "Pending"),
        "count_cancelled": sum(1 for r in rows if r["Status"] == "Cancelled"),
    }
    return render_template("po_summary.html", user=user, rows=rows, totals=totals)


@app.route("/reports/po/export.xlsx")
@auth.login_required
@auth.role_required(*PO_REPORT_ROLES)
def po_summary_export():
    rows = _po_summary_data()
    columns = [("PO ID", "PurchaseOrderID"), ("Request", "RequestID"),
               ("Project", "ProjectName"), ("Supplier", "SupplierName"),
               ("PO Value (AED)", "POValue"), ("Issue Date", "IssueDate"),
               ("Status", "Status")]
    return exports.xlsx_response("po_issuance_summary.xlsx", "PO Summary", columns, rows)


@app.route("/po/<int:po_id>/print")
@auth.login_required
@auth.role_required(*PO_REPORT_ROLES)
def po_print(po_id):
    user = auth.current_user()
    po = db.query("""
        SELECT po.PurchaseOrderID, po.IssueDate, po.Status, po.QuotationID,
               mr.RequestID, mr.DeliveryLocation,
               p.ProjectName, cc.CodeName AS CostCode,
               s.SupplierName, s.ContactPerson, s.email AS SupplierEmail, s.phone AS SupplierPhone,
               q.PaymentTerms, q.lead_time_days
        FROM PurchaseOrder po
        JOIN Quotation q ON q.QuotationID = po.QuotationID
        JOIN Supplier s  ON s.SupplierID  = q.SupplierID
        JOIN MaterialRequest mr ON mr.RequestID = po.RequestID
        JOIN CostCode cc ON cc.CostCodeID = mr.CostCodeID
        JOIN Project p   ON p.ProjectID   = cc.ProjectID
        WHERE po.PurchaseOrderID = %s
    """, (po_id,), fetch_one=True)
    if not po:
        flash("Purchase order not found.", "danger")
        return redirect(url_for("po_summary"))

    lines = db.query("""
        SELECT m.material_desc, m.unitOfMeasure, rl.Quantity,
               ql.UnitPrice, ql.LineTotal
        FROM QuotationLine ql
        JOIN RequestLine rl ON rl.RequestLineID = ql.RequestLineID
        JOIN Material m     ON m.MaterialID     = rl.MaterialID
        WHERE ql.QuotationID = %s
        ORDER BY ql.QuotationLineID
    """, (po["QuotationID"],))
    total = sum(float(l["LineTotal"]) for l in lines)
    return render_template("po_print.html", user=user, po=po, lines=lines, total=total)


# ===========================================================================
# F6 — MASTER DATA MANAGEMENT (Procurement Manager only)
# ===========================================================================

MASTER_ROLE = "Procurement Manager"


def _entity_or_404(entity):
    spec = master_data.ENTITIES.get(entity)
    if not spec:
        flash("Unknown master-data section.", "danger")
        return None
    return spec


@app.route("/master")
@auth.login_required
@auth.role_required(MASTER_ROLE)
def master_home():
    return redirect(url_for("master_list", entity=master_data.ENTITY_ORDER[0]))


@app.route("/master/<entity>")
@auth.login_required
@auth.role_required(MASTER_ROLE)
def master_list(entity):
    user = auth.current_user()
    spec = _entity_or_404(entity)
    if not spec:
        return redirect(url_for("master_home"))
    rows = spec["list"]()
    return render_template("master/list.html", user=user, entity=entity, spec=spec,
                           rows=rows, sections=master_data.ENTITY_ORDER,
                           entities=master_data.ENTITIES)


@app.route("/master/<entity>/new", methods=["GET", "POST"])
@auth.login_required
@auth.role_required(MASTER_ROLE)
def master_new(entity):
    user = auth.current_user()
    spec = _entity_or_404(entity)
    if not spec:
        return redirect(url_for("master_home"))
    if request.method == "POST":
        ok, err = spec["create"](request.form)
        if ok:
            flash(f"{spec['label']} created.", "success")
            return redirect(url_for("master_list", entity=entity))
        flash(err, "danger")
        fields = spec["fields"]()
        # keep what the user typed
        for f in fields:
            if f["type"] == "checkbox":
                f["value"] = master_data._truthy(request.form, f["name"])
            else:
                f["value"] = request.form.get(f["name"], f.get("value", ""))
        return render_template("master/form.html", user=user, entity=entity, spec=spec,
                               fields=fields, mode="new", sections=master_data.ENTITY_ORDER,
                               entities=master_data.ENTITIES)
    return render_template("master/form.html", user=user, entity=entity, spec=spec,
                           fields=spec["fields"](), mode="new",
                           sections=master_data.ENTITY_ORDER, entities=master_data.ENTITIES)


@app.route("/master/<entity>/<int:item_id>/edit", methods=["GET", "POST"])
@auth.login_required
@auth.role_required(MASTER_ROLE)
def master_edit(entity, item_id):
    user = auth.current_user()
    spec = _entity_or_404(entity)
    if not spec:
        return redirect(url_for("master_home"))
    row = spec["get"](item_id)
    if not row:
        flash(f"{spec['label']} not found.", "danger")
        return redirect(url_for("master_list", entity=entity))
    if request.method == "POST":
        ok, err = spec["update"](item_id, request.form)
        if ok:
            flash(f"{spec['label']} updated.", "success")
            return redirect(url_for("master_list", entity=entity))
        flash(err, "danger")
        fields = spec["fields"](row)
        for f in fields:
            if f["type"] == "checkbox":
                f["value"] = master_data._truthy(request.form, f["name"])
            elif f["type"] != "password":
                f["value"] = request.form.get(f["name"], f.get("value", ""))
        return render_template("master/form.html", user=user, entity=entity, spec=spec,
                               fields=fields, mode="edit", item_id=item_id,
                               sections=master_data.ENTITY_ORDER, entities=master_data.ENTITIES)
    return render_template("master/form.html", user=user, entity=entity, spec=spec,
                           fields=spec["fields"](row), mode="edit", item_id=item_id,
                           sections=master_data.ENTITY_ORDER, entities=master_data.ENTITIES)


@app.route("/master/<entity>/<int:item_id>/toggle", methods=["POST"])
@auth.login_required
@auth.role_required(MASTER_ROLE)
def master_toggle(entity, item_id):
    spec = _entity_or_404(entity)
    if not spec:
        return redirect(url_for("master_home"))
    spec["toggle"](item_id)
    flash(f"{spec['label']} status changed.", "info")
    return redirect(url_for("master_list", entity=entity))


# ===========================================================================
# AI REQUEST DRAFTING (optional; provider chosen by AI_PROVIDER, off by default)
# ===========================================================================

@app.context_processor
def inject_ai_flag():
    return {"ai_enabled": ai.is_enabled()}


@app.route("/requests/ai-draft", methods=["POST"])
@auth.login_required
def ai_draft():
    """Turn a free-text description into proposed material lines (AI proposes; the user confirms)."""
    if not ai.is_enabled():
        return {"error": "AI drafting is not configured."}, 503
    payload = request.get_json(silent=True) or {}
    description = (payload.get("description") or "").strip()
    if not description:
        return {"error": "Please enter a description first."}, 400
    catalogue = db.query("""
        SELECT MaterialID, material_desc, unitOfMeasure, Category
        FROM Material WHERE IsActive = TRUE ORDER BY material_desc
    """)
    try:
        lines = ai.draft_request_lines(description, catalogue)
    except ai.AIError as e:
        return {"error": str(e)}, 502
    return {"lines": lines}


@app.route("/reports/ask", methods=["GET", "POST"])
@auth.login_required
@auth.role_required("Project Manager", "Procurement Manager", "Commercial Manager",
                    "General Manager", "Procurement Officer")
def ask_report():
    """Natural-language questions answered strictly from a computed data snapshot."""
    user = auth.current_user()
    if not ai.is_enabled():
        flash("AI reporting is not configured.", "info")
        return redirect(url_for("dashboard"))

    question = ""
    answer_text = None
    context_used = None
    if request.method == "POST":
        question = (request.form.get("question") or "").strip()
        try:
            answer_text, context_used = reporting.answer(question)
        except ai.AIError as e:
            flash(str(e), "danger")

    return render_template("ask_report.html", user=user, question=question,
                           answer=answer_text, context_used=context_used)


# ===========================================================================
# Run the app
# ===========================================================================

if __name__ == "__main__":
    # Binding to 0.0.0.0 lets the app be reached from outside the container.
    # In Docker the app is normally served by gunicorn (see entrypoint.sh);
    # this block is the convenience path for running it directly with Python.
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    port = int(os.environ.get("PORT", "5000"))
    app.run(debug=debug, host="0.0.0.0", port=port)
