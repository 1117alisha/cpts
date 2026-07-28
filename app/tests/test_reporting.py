"""
Tests for the natural-language reporting (grounded RAG) feature. The LLM call is
mocked, so no key or cost. The key property tested is grounding: the model only
ever receives real, computed figures, and the feature is off by default.
"""

import ai
import reporting
from helpers import (
    login, create_request, approve_request, add_quotation, recommend, create_po,
)


# --- context retrieval (deterministic, no LLM) ----------------------------

def test_build_context_includes_real_sections():
    ctx = reporting.build_context()
    assert "Material requests" in ctx
    assert "Purchase orders" in ctx
    assert "Pending approvals" in ctx
    # A seeded supplier should appear with its performance figure.
    assert "Al Ittihad Cement" in ctx
    assert "performance=" in ctx


def test_context_reflects_an_issued_po(client):
    # Build one issued PO (framework supplier auto-issues) and confirm the
    # computed issued value in the snapshot reflects real data, not the model.
    import db
    issued_total = lambda: float(db.query(
        "SELECT COALESCE(SUM(ql.LineTotal),0) AS t FROM PurchaseOrder po "
        "JOIN QuotationLine ql ON ql.QuotationID = po.QuotationID "
        "WHERE po.Status='Issued'", fetch_one=True)["t"])

    before = issued_total()
    login(client, "site.engineer@cpts.ae")
    req = create_request(client, 3000)
    approve_request(client, "pm@cpts.ae", req)
    login(client, "procurement@cpts.ae")
    q = add_quotation(client, req, "Al Ittihad Cement", 250)
    recommend(client, req, q)
    create_po(client, req)
    after = issued_total()

    assert after - before == 2500.0    # 10 units x 250, computed by SQL
    ctx = reporting.build_context()
    assert "Total issued PO value:" in ctx
    assert f"{after:,.2f}" in ctx       # snapshot shows the real running total


# --- answering (LLM mocked) -----------------------------------------------

def test_answer_disabled_by_default(client):
    import pytest
    with pytest.raises(ai.AIError):
        reporting.answer("anything")


def test_answer_feeds_real_context_to_model(client, monkeypatch):
    captured = {}

    def fake_llm(system, user):
        captured["system"] = system
        captured["user"] = user
        return "Mocked grounded answer."

    monkeypatch.setattr(ai, "is_enabled", lambda: True)
    monkeypatch.setattr(ai, "_llm_complete", fake_llm)

    text, ctx = reporting.answer("which suppliers have the best performance?")
    assert text == "Mocked grounded answer."
    # The model was handed the real snapshot (a seeded supplier appears in the prompt).
    assert "Al Ittihad Cement" in captured["user"]
    # And instructed not to invent numbers.
    assert "do not" in captured["system"].lower() and "invent" in captured["system"].lower()


def test_answer_requires_a_question(client, monkeypatch):
    import pytest
    monkeypatch.setattr(ai, "is_enabled", lambda: True)
    with pytest.raises(ai.AIError):
        reporting.answer("   ")


# --- route wiring ---------------------------------------------------------

def test_ask_route_redirects_when_disabled(client):
    login(client, "pm@cpts.ae")
    resp = client.get("/reports/ask", follow_redirects=False)
    assert resp.status_code == 302   # feature off -> bounced to dashboard


def test_ask_route_shows_form_when_enabled(client, monkeypatch):
    monkeypatch.setattr(ai, "is_enabled", lambda: True)
    login(client, "pm@cpts.ae")
    resp = client.get("/reports/ask")
    assert resp.status_code == 200
    assert b"Ask the Data" in resp.data


def test_ask_route_answers_when_enabled(client, monkeypatch):
    monkeypatch.setattr(ai, "is_enabled", lambda: True)
    monkeypatch.setattr(ai, "_llm_complete", lambda s, u: "There are suppliers.")
    login(client, "gm@cpts.ae")
    resp = client.post("/reports/ask", data={"question": "how many suppliers?"})
    assert resp.status_code == 200
    assert b"There are suppliers." in resp.data


def test_ask_route_blocks_site_engineer(client, monkeypatch):
    monkeypatch.setattr(ai, "is_enabled", lambda: True)
    login(client, "site.engineer@cpts.ae")
    resp = client.get("/reports/ask", follow_redirects=False)
    assert resp.status_code == 302
    assert "/dashboard" in resp.headers["Location"]
