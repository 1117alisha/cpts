"""
Decision Table 1 — approval routing for Material Requests.

From Phase 2 §5.2.2.6:
- R1: < 5K AED + framework supplier  -> Procurement auto-approve  (PO stage only)
- R2: < 5K AED                        -> PM
- R3: 5K - 50K AED                    -> PM + PrM
- R4: 50K - 250K AED                  -> PM + PrM + CM
- R5: > 250K AED                      -> PM + PrM + CM + GM

At request stage we only know the EstimatedValue, not the supplier, so R1 is
PO-stage only. The function below applies the request-stage logic (R2-R5).
"""


def required_approvers_request_stage(estimated_value):
    """
    Given a request's EstimatedValue, return the list of approval roles
    that must approve before the request can move to the quotation stage.

    Returns role codes that match the ApprovalLog.ApprovalRole ENUM
    ('PM', 'PrM', 'CM', 'GM', 'Procurement').
    """
    value = float(estimated_value)

    if value < 5000:
        return ["PM"]                         # R2
    elif value < 50000:
        return ["PM", "PrM"]                  # R3
    elif value < 250000:
        return ["PM", "PrM", "CM"]            # R4
    else:
        return ["PM", "PrM", "CM", "GM"]      # R5


# Map approval role codes to the user role names that can act on them.
# A Procurement Manager acts on PrM approvals; a General Manager acts on GM, etc.
APPROVAL_ROLE_TO_USER_ROLE = {
    "PM":  "Project Manager",
    "PrM": "Procurement Manager",
    "CM":  "Commercial Manager",
    "GM":  "General Manager",
    "Procurement": "Procurement Officer",
}


def can_user_act_on_approval(user_role_name, approval_role_code):
    """Return True if a user with the given role can approve at this approval level."""
    return APPROVAL_ROLE_TO_USER_ROLE.get(approval_role_code) == user_role_name


def next_pending_approval_role(estimated_value, existing_approvals):
    """
    Given the request value and the list of already-completed approval role codes,
    return the role code that should act next, or None if all required approvals
    are complete.

    existing_approvals: list of role codes that have already 'Approved' the request.
    """
    required = required_approvers_request_stage(estimated_value)
    for role in required:
        if role not in existing_approvals:
            return role
    return None


# ===========================================================================
# PO-STAGE ROUTING — Decision Table 1, Rule R1
#
# At PO stage the supplier is known, so Rule R1 can apply:
#   R1: < 5K AED AND framework-agreement supplier -> Procurement auto-approves
#       (the PO is issued without a management sign-off)
# Otherwise the PO needs a Procurement Manager sign-off before issuance.
# (The value-based management chain has already authorised the request at
#  request stage; the PO stage is the procurement commitment authorisation.)
# ===========================================================================

def po_approval_plan(estimated_value, is_framework_supplier):
    """
    Return a (mode, approval_role_code) tuple describing how a PO should be
    authorised:
      - ("auto", "Procurement") for Rule R1 (auto-approve & issue immediately)
      - ("manual", "PrM")       for everything else (Procurement Manager signs off)
    """
    value = float(estimated_value)
    if value < 5000 and is_framework_supplier:
        return ("auto", "Procurement")   # R1
    return ("manual", "PrM")


# ===========================================================================
# DECISION TABLE 2 — weighted quotation comparison / recommendation
#
# Technical compliance is a hard gate: a non-compliant quotation is excluded
# before scoring. Among compliant quotations a weighted score is computed from
# four factors (weights from the Phase 2 policy):
#     price 50%, delivery 20%, performance 15%, payment terms 15%.
#
# Normalisation (each factor -> 0..100):
#   * price    : best (cheapest) total / this total * 100  (cheapest = 100)
#   * delivery : best (shortest) lead  / this lead  * 100  (fastest  = 100)
#   * payment  : mapped by buyer-favourability (longer credit is better)
#   * performance : the supplier's stored PerformanceScore (already 0..100)
#
# The highest weighted score is recommended. The Procurement Officer may
# override with a documented reason (handled in the route / Comparison table).
# ===========================================================================

DT2_WEIGHTS = {"price": 0.50, "delivery": 0.20, "performance": 0.15, "payment": 0.15}

PAYMENT_TERM_SCORES = {
    "Advance": 40,
    "On Delivery": 55,
    "Net 30": 70,
    "Net 60": 85,
    "Net 90": 100,
}


def score_quotations(quotations):
    """
    Compute DT-2 scores for a list of quotation dicts. Each must provide:
        QuotationID, TotalPrice, lead_time_days, PaymentTerms,
        TechCompliant, PerformanceScore
    Returns the same dicts annotated with:
        eligible (bool), exclusion_reason, price_score, delivery_score,
        performance_score, payment_score, weighted_score
    (scores are None for excluded quotations).
    """
    compliant = [q for q in quotations if q.get("TechCompliant")]
    prices = [float(q["TotalPrice"]) for q in compliant if float(q["TotalPrice"]) > 0]
    leads = [int(q["lead_time_days"]) for q in compliant if int(q["lead_time_days"]) > 0]
    best_price = min(prices) if prices else None
    best_lead = min(leads) if leads else None

    for q in quotations:
        if not q.get("TechCompliant"):
            q.update(eligible=False, exclusion_reason="Fails technical compliance",
                     price_score=None, delivery_score=None, performance_score=None,
                     payment_score=None, weighted_score=None)
            continue

        price = float(q["TotalPrice"])
        lead = int(q["lead_time_days"])
        q["price_score"] = round(best_price / price * 100, 1) if (best_price and price > 0) else 0.0
        q["delivery_score"] = round(best_lead / lead * 100, 1) if (best_lead and lead > 0) else 0.0
        q["performance_score"] = float(q.get("PerformanceScore") or 0)
        q["payment_score"] = float(PAYMENT_TERM_SCORES.get(q.get("PaymentTerms"), 50))
        q["weighted_score"] = round(
            DT2_WEIGHTS["price"] * q["price_score"]
            + DT2_WEIGHTS["delivery"] * q["delivery_score"]
            + DT2_WEIGHTS["performance"] * q["performance_score"]
            + DT2_WEIGHTS["payment"] * q["payment_score"], 1)
        q["eligible"] = True
        q["exclusion_reason"] = None

    return quotations


def recommend_quotation(quotations):
    """
    Apply DT-2 and return (recommended_quotation_id, reason, scored_quotations).
    Recommends the highest weighted score among technically compliant quotations,
    or (None, reason, scored) if none are eligible.
    """
    scored = score_quotations(quotations)
    eligible = [q for q in scored if q["eligible"]]
    if not eligible:
        return None, "No technically compliant quotation is available.", scored

    best = max(eligible, key=lambda q: q["weighted_score"])
    reason = (f"Highest weighted score ({best['weighted_score']}) among technically "
              "compliant quotations.")
    return best["QuotationID"], reason, scored
