"""Exceptions: one row per flagged Tally voucher or bank line, the most specific type only."""
from misrecon.reconcile import category

COLUMNS = ["source", "record_id", "exception_type", "note"]
NO_BANK = "No bank line yet: cheque or deposit not cleared in the data period"


def _unmatched_bank_note(cat, group):
    """Note for an unbooked bank line; `group` is (unbooked, total) lines of the same month, kind and amount."""
    if cat not in ("charges", "interest"):
        return "No entry in Tally"
    unbooked, total = group[0], group[1]
    if unbooked > 1:
        kind = "charges" if cat == "charges" else "interest credits"
        return "%d of %d identical %s of Rs %.2f each are not booked in Tally; cannot tell which" % (
            unbooked, total, kind, group[2])
    if cat == "charges":
        return "Bank charge not booked in Tally"
    return "FD interest credited by bank, not booked in Tally"


def build_exceptions(conn):
    """Rows (source, record_id, type, note). Precedence: duplicate, amount_mismatch, needs_review, unmatched."""
    rows = {}

    def put(source, rid, kind, note):
        rows.setdefault((source, rid), (source, rid, kind, note))

    for source, rid, other in conn.execute("SELECT source, record_id, duplicate_of FROM duplicates"):
        note = ("Same payment entered twice (see %s)" if source == "tally"
                else "Same bank line appears twice (see %s)") % other
        put(source, rid, "duplicate", note)
    for vno, note in conn.execute("SELECT voucher_no, note FROM amount_mismatches ORDER BY voucher_no"):
        put("tally", vno, "amount_mismatch", note)
    firm = set()
    for ls, li, rs, ri in conn.execute("SELECT left_source, left_id, right_source, right_id FROM links"):
        firm.add((ls, li))
        firm.add((rs, ri))
    for ls, li, rs, ri in conn.execute(
            "SELECT left_source, left_id, right_source, right_id FROM review_candidates"):
        for source, rid in ((ls, li), (rs, ri)):
            if source != "sap" and (source, rid) not in firm:
                put(source, rid, "needs_review", "Several equally likely matches; a person must choose")
    for vno, in conn.execute("SELECT voucher_no FROM tally_vouchers ORDER BY voucher_date, voucher_no"):
        has_bank = conn.execute("SELECT 1 FROM links WHERE left_source='tally' AND left_id=? "
                                "AND right_source='bank'", (vno,)).fetchone()
        if not has_bank:
            put("tally", vno, "unmatched", NO_BANK)
    dup_banks = {r[0] for r in conn.execute("SELECT record_id FROM duplicates WHERE source = 'bank'")}
    lines = []
    for tid, date, desc, debit, credit in conn.execute(
            "SELECT txn_id, txn_date, description, debit, credit FROM bank_transactions ORDER BY line_no"):
        amount = credit if credit else debit
        lines.append((tid, desc, category(desc or ""), (date[:7], category(desc or ""), "in" if credit else "out",
                                                         round(amount, 2)), amount))
    totals, unbooked = {}, {}
    for tid, desc, cat, key, amount in lines:
        if tid in dup_banks:
            continue
        totals[key] = totals.get(key, 0) + 1
        if ("bank", tid) not in firm and ("bank", tid) not in rows:
            unbooked[key] = unbooked.get(key, 0) + 1
    for tid, desc, cat, key, amount in lines:
        if ("bank", tid) not in firm:
            put("bank", tid, "unmatched",
                _unmatched_bank_note(cat, (unbooked.get(key, 1), totals.get(key, 1), round(amount, 2))))
    return sorted(rows.values())
