"""
Tests for the report exports (.xlsx) and the printable PO document.
"""

from helpers import (
    login, create_request, approve_request, add_quotation, recommend, create_po,
)

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def test_my_requests_export_is_xlsx(client):
    login(client, "site.engineer@cpts.ae")
    create_request(client, 1000)
    resp = client.get("/requests/mine/export.xlsx")
    assert resp.status_code == 200
    assert resp.mimetype == XLSX_MIME
    assert resp.data[:2] == b"PK"          # xlsx is a zip container
    assert "attachment" in resp.headers.get("Content-Disposition", "")


def test_pending_export_is_xlsx(client):
    login(client, "pm@cpts.ae")
    resp = client.get("/reports/pending/export.xlsx")
    assert resp.status_code == 200
    assert resp.mimetype == XLSX_MIME


def test_po_summary_export_is_xlsx(client):
    login(client, "gm@cpts.ae")
    resp = client.get("/reports/po/export.xlsx")
    assert resp.status_code == 200
    assert resp.mimetype == XLSX_MIME


def test_export_requires_login(client):
    resp = client.get("/reports/po/export.xlsx", follow_redirects=False)
    assert resp.status_code == 302


def test_printable_po_renders(client):
    # Build a real issued PO first (framework supplier auto-issues).
    login(client, "site.engineer@cpts.ae")
    req = create_request(client, 3000)
    approve_request(client, "pm@cpts.ae", req)
    login(client, "procurement@cpts.ae")
    q = add_quotation(client, req, "Al Ittihad Cement", 250)
    recommend(client, req, q)
    po = create_po(client, req)

    login(client, "gm@cpts.ae")
    resp = client.get(f"/po/{po['PurchaseOrderID']}/print")
    assert resp.status_code == 200
    assert b"Purchase Order" in resp.data
    assert b"Order Details" in resp.data
    assert b"Al Ittihad Cement" in resp.data
