"""
Natural-language reporting (a grounded RAG feature).

How it stays truthful
---------------------
The app does NOT ask the model to compute anything. It first runs a set of
deterministic SQL queries that produce an already-computed factual snapshot of
the current procurement state (counts, totals, per-supplier and per-project
figures, aging). That snapshot is the retrieved context. The model's only job is
to read the question and answer *from that context*, quoting the figures exactly
and saying "I don't have that information" when the answer isn't present.

So the numbers always come from the database, never from the model — the same
principle used elsewhere: the LLM assists, the deterministic system is the source
of truth. Reuses ai.py for the pluggable backend (anthropic / ollama / none).
"""

import db
import ai


def build_context():
    """Run deterministic queries and return a compact factual snapshot as text."""
    parts = []

    # Requests by status
    rows = db.query("SELECT Status, COUNT(*) AS n FROM MaterialRequest GROUP BY Status")
    if rows:
        parts.append("Material requests by status: " +
                     ", ".join(f"{r['Status']}={r['n']}" for r in rows) + ".")
    else:
        parts.append("Material requests: none yet.")

    # Purchase orders by status + issued value
    po_rows = db.query("SELECT Status, COUNT(*) AS n FROM PurchaseOrder GROUP BY Status")
    issued = db.query("""
        SELECT COALESCE(SUM(ql.LineTotal), 0) AS total
        FROM PurchaseOrder po JOIN QuotationLine ql ON ql.QuotationID = po.QuotationID
        WHERE po.Status = 'Issued'
    """, fetch_one=True)
    if po_rows:
        parts.append("Purchase orders by status: " +
                     ", ".join(f"{r['Status']}={r['n']}" for r in po_rows) + ".")
        parts.append(f"Total issued PO value: {float(issued['total']):,.2f} AED.")
    else:
        parts.append("Purchase orders: none yet.")

    # Pending approvals + oldest aging
    pend = db.query("""
        SELECT COUNT(*) AS n,
               COALESCE(MAX(TIMESTAMPDIFF(HOUR,
                   COALESCE((SELECT MAX(DecisionDate) FROM ApprovalLog
                             WHERE RequestID = mr.RequestID), mr.RequestDate), NOW())), 0) AS oldest_hours
        FROM MaterialRequest mr WHERE mr.Status = 'Pending'
    """, fetch_one=True)
    parts.append(f"Pending approvals: {pend['n']} (oldest waiting {pend['oldest_hours']} hours).")

    # Suppliers: performance, framework, avg quoted lead time, PO activity
    suppliers = db.query("""
        SELECT s.SupplierName, s.ApprovalStatus, s.FrameworkAgreement, s.PerformanceScore,
               (SELECT ROUND(AVG(q.lead_time_days), 1) FROM Quotation q
                WHERE q.SupplierID = s.SupplierID) AS avg_lead_days,
               (SELECT COUNT(*) FROM PurchaseOrder po JOIN Quotation q ON q.QuotationID = po.QuotationID
                WHERE q.SupplierID = s.SupplierID) AS po_count,
               (SELECT COALESCE(SUM(ql.LineTotal), 0) FROM PurchaseOrder po
                JOIN Quotation q ON q.QuotationID = po.QuotationID
                JOIN QuotationLine ql ON ql.QuotationID = po.QuotationID
                WHERE q.SupplierID = s.SupplierID) AS po_value
        FROM Supplier s ORDER BY s.SupplierName
    """)
    if suppliers:
        parts.append("Suppliers (name; status; framework; performance 0-100; "
                     "avg quoted lead days; PO count; PO value AED):")
        for s in suppliers:
            fw = "yes" if s["FrameworkAgreement"] else "no"
            lead = s["avg_lead_days"] if s["avg_lead_days"] is not None else "n/a"
            parts.append(f"  - {s['SupplierName']}; {s['ApprovalStatus']}; framework={fw}; "
                         f"performance={s['PerformanceScore']}; avg_lead={lead}; "
                         f"po_count={s['po_count']}; po_value={float(s['po_value']):,.2f}")

    # Per-project issued spend
    projects = db.query("""
        SELECT p.ProjectName, p.Status,
               (SELECT COALESCE(SUM(ql.LineTotal), 0)
                FROM PurchaseOrder po
                JOIN MaterialRequest mr ON mr.RequestID = po.RequestID
                JOIN CostCode cc ON cc.CostCodeID = mr.CostCodeID
                JOIN QuotationLine ql ON ql.QuotationID = po.QuotationID
                WHERE cc.ProjectID = p.ProjectID AND po.Status = 'Issued') AS issued_spend
        FROM Project p ORDER BY p.ProjectName
    """)
    if projects:
        parts.append("Projects (name; status; issued spend AED):")
        for p in projects:
            parts.append(f"  - {p['ProjectName']}; {p['Status']}; "
                         f"issued_spend={float(p['issued_spend']):,.2f}")

    return "\n".join(parts)


SYSTEM_PROMPT = (
    "You are a reporting assistant for a construction procurement system. "
    "Answer the user's question using ONLY the DATA snapshot provided below. "
    "The DATA already contains computed figures — quote them exactly and do not "
    "invent, estimate, or recompute any numbers. If the answer is not present in "
    "the DATA, reply that you don't have that information. Be concise and specific."
)


def _build_user_prompt(question, context):
    return f"DATA:\n{context}\n\nQUESTION: {question}"


def answer(question, context=None):
    """
    Answer a natural-language question grounded in the current data snapshot.
    Returns (answer_text, context_used). Raises ai.AIError if AI is disabled or
    the backend fails.
    """
    if not (question or "").strip():
        raise ai.AIError("Please enter a question.")
    if not ai.is_enabled():
        raise ai.AIError("AI reporting is not configured.")
    if context is None:
        context = build_context()
    text = ai._llm_complete(SYSTEM_PROMPT, _build_user_prompt(question, context))
    return (text or "").strip(), context
