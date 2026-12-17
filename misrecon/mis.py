"""Monthly MIS figures, computed from the ingested tables and the reconciliation links."""
import calendar

COVER_TOL = 1.0


def month_end(month):
    year, mon = int(month[:4]), int(month[5:7])
    return "%04d-%02d-%02d" % (year, mon, calendar.monthrange(year, mon)[1])


def _outstanding(conn, doc_type, end):
    """Gross of invoices posted by month end that are not covered by vouchers dated by month end."""
    alloc = dict(conn.execute(
        "SELECT l.left_id, SUM(l.allocated_amount) FROM links l JOIN tally_vouchers t "
        "ON t.voucher_no = l.right_id WHERE l.left_source = 'sap' AND l.right_source = 'tally' "
        "AND t.voucher_date <= ? GROUP BY l.left_id", (end,)))
    due = dict(conn.execute("SELECT document_no, cash_due FROM invoice_cash"))
    total = 0.0
    for doc, gross in conn.execute(
            "SELECT document_no, gross_amount FROM sap_invoices WHERE doc_type = ? AND posting_date <= ?",
            (doc_type, end)):
        need = due.get(doc)
        if need is None or alloc.get(doc, 0.0) < need - COVER_TOL:
            total += gross
    return round(total, 2)


def _top_vendors(conn, month):
    rows = conn.execute(
        "SELECT MIN(party_name), SUM(net_amount) FROM sap_invoices WHERE doc_type = 'Purchase' "
        "AND substr(posting_date, 1, 7) = ? GROUP BY party_id", (month,)).fetchall()
    rows.sort(key=lambda r: (-round(r[1], 2), r[0]))
    return [{"vendor": name, "net_amount": round(net, 2)} for name, net in rows[:5]]


def unfamiliar_types(conn):
    """SAP document types other than Sales and Purchase (ignored by the figures)."""
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT doc_type FROM sap_invoices WHERE doc_type NOT IN ('Sales', 'Purchase')")]


def compute_mis(conn):
    """All nine figures for every month that has a bank line or a voucher."""
    months = sorted({r[0] for r in conn.execute(
        "SELECT substr(txn_date, 1, 7) FROM bank_transactions "
        "UNION SELECT substr(voucher_date, 1, 7) FROM tally_vouchers")})
    out = {}
    for month in months:
        end = month_end(month)

        def one(sql):
            return conn.execute(sql, (month,)).fetchone()[0] or 0.0

        revenue = one("SELECT SUM(net_amount) FROM sap_invoices WHERE doc_type = 'Sales' "
                      "AND substr(posting_date, 1, 7) = ?")
        expenses = one("SELECT SUM(net_amount) FROM sap_invoices WHERE doc_type = 'Purchase' "
                       "AND substr(posting_date, 1, 7) = ?")
        net = one("SELECT SUM(credit) - SUM(debit) FROM bank_transactions WHERE substr(txn_date, 1, 7) = ?")
        row = conn.execute("SELECT balance FROM bank_transactions WHERE substr(txn_date, 1, 7) = ? "
                           "ORDER BY line_no DESC LIMIT 1", (month,)).fetchone()
        linked = {r[0] for r in conn.execute(
            "SELECT l.right_id FROM links l JOIN tally_vouchers t ON t.voucher_no = l.left_id "
            "WHERE l.left_source = 'tally' AND l.right_source = 'bank' AND t.voucher_date <= ?", (end,))}
        lines = [(tid, d, c) for tid, d, c in conn.execute(
            "SELECT txn_id, debit, credit FROM bank_transactions WHERE substr(txn_date, 1, 7) = ?", (month,))]
        free = [abs(c - d) if c and d else (c or d) for tid, d, c in lines if tid not in linked]
        out[month] = {"revenue": round(revenue, 2), "expenses": round(expenses, 2),
                      "net_cash_flow": round(net, 2),
                      "closing_bank_balance": round(row[0], 2) if row else 0.0,
                      "receivables_outstanding": _outstanding(conn, "Sales", end),
                      "payables_outstanding": _outstanding(conn, "Purchase", end),
                      "top_5_vendors": _top_vendors(conn, month),
                      "unreconciled_count": len(free), "unreconciled_amount": round(sum(free), 2)}
    return out
