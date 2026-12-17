# tests/test_m3_reconcile.py
import os
import tempfile
import unittest

from misrecon.ingest import init_db
from misrecon.reconcile import expected_cash, reconcile, write_matches

SAP = ("INSERT INTO sap_invoices VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, '2026-12-31')")
TALLY = "INSERT INTO tally_vouchers VALUES (?, ?, ?, ?, ?, ?, ?)"
BANK = "INSERT INTO bank_transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)"


def world(sap=(), tally=(), bank=()):
    conn = init_db(":memory:")
    conn.executemany(SAP, sap)
    conn.executemany(TALLY, tally)
    for i, row in enumerate(bank):
        conn.execute(BANK, (row[0], i + 1) + tuple(row[1:]))
    conn.commit()
    return conn


def links(conn):
    return {(a, b, c, d): t for a, b, c, d, t in conn.execute(
        "SELECT left_source, left_id, right_source, right_id, match_type FROM links")}


def invoice(doc, date, party, name, ref, net, gst=0.0, typ="Sales"):
    return (doc, date, typ, party, name, ref, net, round(net + gst, 2))


class TestExpectedCash(unittest.TestCase):
    def test_tds_is_rounded_to_the_rupee(self):
        self.assertEqual(expected_cash(1639736.26, 1389607.00, 2.0), 1611944.26)
        self.assertEqual(expected_cash(244242.36, 190814.34, 0.1), 244051.36)
        self.assertEqual(expected_cash(1000.0, 1000.0, 0.0), 1000.0)


class TestReconcile(unittest.TestCase):
    def setUp(self):
        self.sap = [invoice("D1", "2026-07-01", "C1", "Acme Traders Pvt Ltd", "INV-2111", 1000.0, 180.0),
                    invoice("D2", "2026-07-01", "V1", "Bolt Supplies Ltd", "BLT/5/26-27", 2000.0, 360.0, "Purchase")]
        self.tally = [("RCT-1", "2026-07-03", "Receipt", "Acme Traders", "Recd from Acme Traders against Inv 2111, TDS deducted",
                       1160.0, 0.0),
                      ("PMT-1", "2026-07-04", "Payment", "Bolt Supplies", "Being payment to Bolt Supplies against bill no BLT/5/26-27",
                       0.0, 2358.0)]
        self.bank = [("B1", "2026-07-03", "2026-07-03", "RTGS CR-KARB0626117-ACME TRADERS PVT INV-2111", "R1", 0.0, 1160.0),
                     ("B2", "2026-07-05", "2026-07-05", "NEFT DR-HDFC0966203-BOLT SUPPLIES", "R2", 2358.0, 0.0)]

    def test_reference_and_bank_links_with_tds(self):
        conn = world(self.sap, self.tally, self.bank)
        reconcile(conn)
        got = links(conn)
        self.assertIn(("sap", "D1", "tally", "RCT-1"), got)
        self.assertIn(("sap", "D2", "tally", "PMT-1"), got)
        self.assertIn(("tally", "RCT-1", "bank", "B1"), got)
        self.assertIn(("tally", "PMT-1", "bank", "B2"), got)
        self.assertFalse([k for k in got if "sap" in (k[0], k[2]) and "bank" in (k[0], k[2])])
        alloc = dict(((a, b), x) for a, b, x in conn.execute(
            "SELECT left_id, right_id, allocated_amount FROM links WHERE left_source='sap'"))
        self.assertEqual(alloc[("D2", "PMT-1")], 2358.0)

    def test_running_twice_gives_identical_results(self):
        conn = world(self.sap, self.tally, self.bank)
        reconcile(conn)
        with tempfile.TemporaryDirectory() as tmp:
            first = os.path.join(tmp, "a.csv")
            second = os.path.join(tmp, "b.csv")
            write_matches(conn, first)
            reconcile(conn)
            write_matches(conn, second)
            self.assertEqual(open(first).read(), open(second).read())
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM links").fetchone()[0], len(links(conn)))

    def test_links_of_one_payment_share_a_match_id(self):
        conn = world(self.sap, self.tally, self.bank)
        reconcile(conn)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "m.csv")
            write_matches(conn, path)
            rows = [line.split(",")[:5] for line in open(path).read().splitlines()[1:]]
        by_id = {}
        for r in rows:
            by_id.setdefault(r[0], set()).update([r[2], r[4]])
        self.assertIn({"D1", "RCT-1", "B1"}, by_id.values())

    def test_duplicate_voucher_gets_no_links(self):
        tally = self.tally + [("RCT-2", "2026-07-04", "Receipt", "Acme Traders",
                               self.tally[0][4], 1160.0, 0.0)]
        conn = world(self.sap, tally, self.bank)
        reconcile(conn)
        self.assertEqual(conn.execute("SELECT record_id FROM duplicates").fetchall(), [("RCT-2",)])
        self.assertFalse([k for k in links(conn) if "RCT-2" in (k[1], k[3])])

    def test_equally_likely_bank_lines_make_a_review_not_a_link(self):
        bank = self.bank + [("B3", "2026-07-03", "2026-07-03", "RTGS CR-KARB0626117-ACME TRADERS PVT", "R3", 0.0, 1160.0)]
        conn = world(self.sap, self.tally, bank)
        reconcile(conn)
        self.assertFalse([k for k in links(conn) if k[1] == "RCT-1" and k[3].startswith("B")])
        cands = conn.execute("SELECT right_id FROM review_candidates WHERE left_id='RCT-1'").fetchall()
        self.assertEqual(sorted(c[0] for c in cands), ["B1", "B3"])

    def test_receipt_outside_the_window_is_not_linked(self):
        bank = [self.bank[0][:1] + ("2026-07-09", "2026-07-09") + self.bank[0][3:], self.bank[1]]
        conn = world(self.sap, self.tally, bank)
        reconcile(conn)
        self.assertNotIn(("tally", "RCT-1", "bank", "B1"), links(conn))

    def test_monthly_journal_links_each_charge_line(self):
        bank = [("C%d" % i, "2026-07-%02d" % (i + 1), "2026-07-%02d" % (i + 1), "RTGS CHGS INCL GST 1%d" % i, "", 29.5, 0.0)
                for i in range(3)] + [("C9", "2026-07-20", "2026-07-20", "ECS RTN CHGS INCL GST 20JUL26", "", 590.0, 0.0)]
        tally = [("JNL-1", "2026-07-31", "Journal", "Bank Charges", "Bank charges for Jul 2026", 0.0, 88.5)]
        conn = world((), tally, bank)
        reconcile(conn)
        got = links(conn)
        self.assertEqual(sorted(k[3] for k in got if k[1] == "JNL-1"), ["C0", "C1", "C2"])

    def test_opposite_side_same_amount_is_reported_not_linked(self):
        tally = [("RCT-9", "2026-07-03", "Receipt", "Acme Traders", "Being payment to Acme Traders", 500.0, 0.0)]
        bank = [("B9", "2026-07-03", "2026-07-03", "NEFT DR-KARB0626117-ACME TRADERS PVT", "R", 500.0, 0.0)]
        conn = world(self.sap, tally, bank)
        reconcile(conn)
        self.assertEqual(links(conn), {})
        self.assertEqual(conn.execute("SELECT voucher_no, txn_id FROM opposite_pairs").fetchall(), [("RCT-9", "B9")])


if __name__ == "__main__":
    unittest.main()
