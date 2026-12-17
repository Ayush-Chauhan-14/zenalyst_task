# tests/test_m5_journal.py
import unittest

from misrecon.exceptions import build_exceptions
from misrecon.ingest import init_db
from misrecon.reconcile import reconcile

TALLY = "INSERT INTO tally_vouchers VALUES (?, ?, ?, ?, ?, ?, ?)"
BANK = "INSERT INTO bank_transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)"


def charge_world(amounts, journal_amount, desc="RTGS CHGS INCL GST %d", kind="charges"):
    """Bank charge lines on consecutive days and one month-end journal."""
    conn = init_db(":memory:")
    for i, amt in enumerate(amounts):
        day = "2026-07-%02d" % (i + 1)
        conn.execute(BANK, ("T2607%02d%03d" % (i + 1, i), i + 1, day, day, desc % (1000 + i), "", amt, 0.0))
    ledger, narr = ("Bank Charges", "Bank charges for Jul 2026") if kind == "charges" else (
        "Interest on FD", "FD sweep interest for Jul 2026")
    conn.execute(TALLY, ("JNL-1", "2026-07-31", "Journal", ledger, narr, 0.0, journal_amount))
    conn.commit()
    return conn


def linked(conn):
    return sorted(r[0] for r in conn.execute("SELECT right_id FROM links WHERE left_id = 'JNL-1'"))


class TestJournalGuard(unittest.TestCase):
    def test_identical_lines_minus_one_link_all_but_the_last(self):
        conn = charge_world([29.5] * 10, 29.5 * 9)
        reconcile(conn)
        ids = [r[0] for r in conn.execute("SELECT txn_id FROM bank_transactions ORDER BY line_no")]
        self.assertEqual(linked(conn), sorted(ids[:-1]))
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM review_candidates").fetchone()[0], 0)
        exc = [e for e in build_exceptions(conn) if e[0] == "bank"]
        self.assertEqual(exc, [("bank", ids[-1], "unmatched", "Bank charge not booked in Tally")])

    def test_unique_amount_is_picked_exactly_and_identical_group_follows_the_rule(self):
        # 37.70 is not a multiple or sum of 10.00, so only {10.00, 37.70} explains the gap
        amounts = [10.0] * 6 + [37.7]
        conn = charge_world(amounts, 50.0)
        reconcile(conn)
        ids = [r[0] for r in conn.execute("SELECT txn_id FROM bank_transactions ORDER BY line_no")]
        self.assertEqual(linked(conn), sorted(ids[:5]))
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM review_candidates").fetchone()[0], 0)
        notes = {e[1]: e[3] for e in build_exceptions(conn) if e[0] == "bank"}
        self.assertEqual(sorted(notes), sorted([ids[5], ids[6]]))
        self.assertEqual(notes[ids[6]], "Bank charge not booked in Tally")

    def test_several_unbooked_identical_lines_get_the_count_note(self):
        conn = charge_world([10.0] * 6, 40.0)
        reconcile(conn)
        notes = [e[3] for e in build_exceptions(conn) if e[0] == "bank"]
        self.assertEqual(len(notes), 2)
        self.assertEqual(set(notes), {"2 of 6 identical charges of Rs 10.00 each are not booked in Tally; cannot tell which"})

    def test_interest_lines_use_the_interest_wording(self):
        conn = init_db(":memory:")
        for i in range(4):
            day = "2026-07-%02d" % (i + 1)
            conn.execute(BANK, ("TI%02d" % i, i + 1, day, day, "SWEEP FD INT CR JUL26 %d" % i, "", 0.0, 100.0))
        conn.execute(TALLY, ("JNL-1", "2026-07-31", "Journal", "Interest on FD", "FD sweep interest for Jul 2026", 200.0, 0.0))
        conn.commit()
        reconcile(conn)
        notes = {e[3] for e in build_exceptions(conn) if e[0] == "bank"}
        self.assertEqual(notes, {"2 of 4 identical interest credits of Rs 100.00 each are not booked in Tally; cannot tell which"})

    def test_two_different_sets_of_the_same_size_review_only_the_candidates(self):
        # the gap 10.00 is {3, 7} or {4, 6}; the five 1.00 lines are linked under every explanation
        conn = charge_world([1.0] * 5 + [3.0, 7.0, 4.0, 6.0], 15.0)
        reconcile(conn)
        by_amount = dict(((r[0]), r[1]) for r in conn.execute("SELECT txn_id, debit FROM bank_transactions"))
        self.assertEqual(sorted(by_amount[i] for i in linked(conn)), [1.0] * 5)
        reviewed = {r[0] for r in conn.execute("SELECT right_id FROM review_candidates")}
        self.assertEqual(sorted(by_amount[i] for i in reviewed), [3.0, 4.0, 6.0, 7.0])
        kinds = {e[0:3] for e in build_exceptions(conn) if e[0] == "bank"}
        self.assertEqual({k[2] for k in kinds}, {"needs_review"})

    def test_a_duplicated_bank_line_is_left_out_before_the_journal_pass(self):
        conn = charge_world([29.5] * 3, 88.5)
        # an identical copy of the first line (same date, description, reference, amount)
        conn.execute(BANK, ("T2607ZZZ", 99, "2026-07-01", "2026-07-01", "RTGS CHGS INCL GST 1000", "", 29.5, 0.0))
        conn.commit()
        reconcile(conn)
        self.assertEqual(conn.execute("SELECT record_id FROM duplicates WHERE source='bank'").fetchall(),
                         [("T2607ZZZ",)])
        self.assertNotIn("T2607ZZZ", linked(conn))
        self.assertEqual(len(linked(conn)), 3)
        dup = [e for e in build_exceptions(conn) if e[1] == "T2607ZZZ"]
        self.assertEqual(dup[0][2], "duplicate")


if __name__ == "__main__":
    unittest.main()
