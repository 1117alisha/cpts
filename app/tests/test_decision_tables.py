"""
Unit tests for the decision-table logic. Pure functions, no database — these
run fast and pin down the rules that the whole approval/procurement flow depends
on. If a threshold or recommendation rule ever changes, these break first.
"""

from datetime import date, timedelta

import pytest

from decision_tables import (
    required_approvers_request_stage,
    po_approval_plan,
    recommend_quotation,
)

FUTURE = date.today() + timedelta(days=10)
PAST = date.today() - timedelta(days=1)


# --- DT-1 request-stage value bands ---------------------------------------

@pytest.mark.parametrize("value,expected", [
    (0,        ["PM"]),
    (4999,     ["PM"]),
    (5000,     ["PM", "PrM"]),          # boundary: 5,000 needs PrM too
    (49999,    ["PM", "PrM"]),
    (50000,    ["PM", "PrM", "CM"]),    # boundary: 50,000 adds CM
    (249999,   ["PM", "PrM", "CM"]),
    (250000,   ["PM", "PrM", "CM", "GM"]),  # boundary: 250,000 adds GM
    (1000000,  ["PM", "PrM", "CM", "GM"]),
])
def test_request_stage_routing(value, expected):
    assert required_approvers_request_stage(value) == expected


# --- DT-1 Rule R1 at PO stage ---------------------------------------------

def test_po_plan_framework_under_5k_auto_approves():
    mode, role = po_approval_plan(3000, is_framework_supplier=True)
    assert (mode, role) == ("auto", "Procurement")


def test_po_plan_non_framework_under_5k_is_manual():
    mode, role = po_approval_plan(3000, is_framework_supplier=False)
    assert mode == "manual"


def test_po_plan_framework_over_5k_is_manual():
    # R1 only applies below 5,000 even for a framework supplier.
    mode, role = po_approval_plan(8000, is_framework_supplier=True)
    assert mode == "manual"


# --- DT-2 weighted quotation recommendation -------------------------------

def _q(qid, price, lead=10, payment="Net 30", perf=75, compliant=True):
    return {"QuotationID": qid, "TotalPrice": price, "lead_time_days": lead,
            "PaymentTerms": payment, "PerformanceScore": perf, "TechCompliant": compliant}


def test_recommend_returns_id_reason_and_scores():
    rid, reason, scored = recommend_quotation([_q(1, 1000)])
    assert rid == 1
    assert reason
    assert scored[0]["weighted_score"] is not None


def test_compliance_is_a_hard_gate():
    # The cheapest is non-compliant -> it's excluded, the compliant one wins.
    quotes = [_q(1, 700, compliant=False), _q(2, 1000)]
    rid, _, scored = recommend_quotation(quotes)
    assert rid == 2
    excluded = next(q for q in scored if q["QuotationID"] == 1)
    assert excluded["eligible"] is False
    assert excluded["weighted_score"] is None


def test_cheapest_wins_when_other_factors_equal():
    quotes = [_q(1, 1000), _q(2, 800), _q(3, 1200)]   # same lead/payment/perf
    rid, _, _ = recommend_quotation(quotes)
    assert rid == 2


def test_performance_can_outweigh_a_small_price_gap():
    # Same lead/payment; #2 is slightly pricier but far better performing.
    quotes = [_q(1, 1000, perf=40), _q(2, 1050, perf=100)]
    rid, _, scored = recommend_quotation(quotes)
    assert rid == 2


def test_better_payment_terms_break_otherwise_equal_quotes():
    quotes = [_q(1, 1000, payment="Advance"), _q(2, 1000, payment="Net 90")]
    rid, _, _ = recommend_quotation(quotes)
    assert rid == 2


def test_recommend_nothing_when_all_non_compliant():
    rid, reason, _ = recommend_quotation([_q(1, 100, compliant=False)])
    assert rid is None
    assert reason
