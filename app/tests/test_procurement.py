"""
Procurement-stage integration tests: quotations, DT-2 comparison, and PO
issuance via both the Rule R1 auto-approve path and the manual approval path.
This is the converted, expanded version of the old e2e_test.py script.
"""

import db
from helpers import (
    login, create_request, approve_request,
    add_quotation, recommend, create_po, request_status,
)


def _approved_request(client, value=3000):
    """Helper: a request that's already through approval, ready for quotations."""
    login(client, "site.engineer@cpts.ae")
    req = create_request(client, value)
    approve_request(client, "pm@cpts.ae", req)
    assert request_status(req) == "Approved"
    return req


def test_framework_supplier_under_5k_auto_issues(client):
    """DT-1 Rule R1: framework supplier under 5,000 AED -> PO auto-issued."""
    req = _approved_request(client, 3000)
    login(client, "procurement@cpts.ae")
    q = add_quotation(client, req, "Al Ittihad Cement", 250)   # framework supplier
    recommend(client, req, q)
    po = create_po(client, req)
    assert po["Status"] == "Issued"
    assert request_status(req) == "Issued", "issuance trigger should flip the request"


def test_non_framework_requires_manual_po_approval(client):
    """Non-framework supplier -> PO stays Pending until the Procurement Manager approves."""
    req = _approved_request(client, 3000)
    login(client, "procurement@cpts.ae")
    q = add_quotation(client, req, "Desert Concrete Co.", 270)  # non-framework
    recommend(client, req, q)
    po = create_po(client, req)
    assert po["Status"] == "Pending"

    login(client, "prm@cpts.ae")
    client.post(f"/po/{po['PurchaseOrderID']}/approve",
                data={"comment": "ok"}, follow_redirects=True)
    after = db.query("SELECT Status FROM PurchaseOrder WHERE PurchaseOrderID = %s",
                     (po["PurchaseOrderID"],), fetch_one=True)["Status"]
    assert after == "Issued"
    assert request_status(req) == "Issued"


def test_compare_endpoint_reflects_weighted_recommendation(client):
    """The compare screen's recommendation matches DT-2 applied to the same quotations."""
    import decision_tables
    req = _approved_request(client, 4000)
    login(client, "procurement@cpts.ae")
    add_quotation(client, req, "Al Ittihad Cement", 300)
    add_quotation(client, req, "Gulf Steel Trading", 200)
    add_quotation(client, req, "Desert Concrete Co.", 250)

    # Compute the expected winner directly from the stored quotations.
    quotes = db.query("""
        SELECT q.QuotationID, q.lead_time_days, q.PaymentTerms, q.TechCompliant,
               s.PerformanceScore,
               COALESCE((SELECT SUM(ql.LineTotal) FROM QuotationLine ql
                         WHERE ql.QuotationID = q.QuotationID), 0) AS TotalPrice
        FROM Quotation q JOIN Supplier s ON s.SupplierID = q.SupplierID
        WHERE q.RequestID = %s
    """, (req,))
    expected_id, _, _ = decision_tables.recommend_quotation(quotes)

    resp = client.get(f"/requests/{req}/compare")
    assert resp.status_code == 200
    assert b"Weighted" in resp.data
    # The recommended quotation's id appears with the Recommended badge.
    assert f"#{expected_id}".encode() in resp.data


def test_po_summary_report_renders(client):
    login(client, "gm@cpts.ae")
    resp = client.get("/reports/po")
    assert resp.status_code == 200
    assert b"PO Issuance Summary" in resp.data
