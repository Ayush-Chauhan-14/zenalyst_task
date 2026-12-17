# tests/test_data_pack.py
"""Checks on the provided data pack. The folder comes from the environment variable MIS_DATA_DIR;
the tests skip when it is unset or the folder does not exist."""
import csv
import json
import os
import tempfile
import unittest

from misrecon import cli

DATA = os.environ.get("MIS_DATA_DIR", "")
NEEDED = ["sap_invoices.csv", "tally_vouchers.csv", "bank_statement.csv", "opening_balances.json"]
FIGURES = {"revenue", "expenses", "net_cash_flow", "closing_bank_balance", "receivables_outstanding",
           "payables_outstanding", "top_5_vendors", "unreconciled_count", "unreconciled_amount"}


def pack_available():
    return bool(DATA) and os.path.isdir(DATA) and all(os.path.isfile(os.path.join(DATA, n)) for n in NEEDED)


def read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


@unittest.skipUnless(pack_available(), "MIS_DATA_DIR is unset or does not hold the data pack")
class TestDataPack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = os.path.join(cls.tmp.name, "out")
        assert cli.main(["--input", DATA, "--output", cls.out]) == 0

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_month_has_all_nine_figures(self):
        with open(os.path.join(self.out, "mis_summary.json")) as fh:
            mis = json.load(fh)
        self.assertGreaterEqual(len(mis), 3)
        for month, figures in mis.items():
            self.assertRegex(month, r"^\d{4}-\d{2}$")
            self.assertEqual(set(figures), FIGURES)
            self.assertLessEqual(len(figures["top_5_vendors"]), 5)

    def test_links_are_sap_to_tally_or_tally_to_bank_only_and_each_has_a_reason(self):
        rows = read(os.path.join(self.out, "matches.csv"))
        self.assertTrue(rows)
        for r in rows:
            self.assertIn((r["left_source"], r["right_source"]), {("sap", "tally"), ("tally", "bank")})
            self.assertIn(r["match_type"], {"exact", "fuzzy", "review"})
            self.assertTrue(r["reason"].strip())
            self.assertTrue(0.0 <= float(r["confidence"]) <= 1.0)

    def test_one_exception_per_record_with_a_known_type(self):
        rows = read(os.path.join(self.out, "exceptions.csv"))
        keys = [(r["source"], r["record_id"]) for r in rows]
        self.assertEqual(len(keys), len(set(keys)))
        for r in rows:
            self.assertIn(r["source"], {"tally", "bank"})
            self.assertIn(r["exception_type"], {"unmatched", "duplicate", "amount_mismatch", "needs_review"})
            self.assertTrue(r["note"].strip())

    def test_a_second_run_gives_identical_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            out2 = os.path.join(tmp, "again")
            self.assertEqual(cli.main(["--input", DATA, "--output", out2]), 0)
            for name in ("matches.csv", "exceptions.csv", "mis_summary.json", "dashboard.html"):
                with open(os.path.join(self.out, name), "rb") as a, open(os.path.join(out2, name), "rb") as b:
                    self.assertEqual(a.read(), b.read(), name)


if __name__ == "__main__":
    unittest.main()
