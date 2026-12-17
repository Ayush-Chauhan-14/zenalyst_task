# tests/test_m5_robust.py
import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest

from misrecon import cli
from m5_fixture import BANK, SAP, TALLY, make_input

DELIVERABLES = ["dashboard.html", "exceptions.csv", "matches.csv", "mis.sqlite", "mis_summary.json"]


def run_main(args):
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = cli.main(args)
    return code, err.getvalue()


class TestRunCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.inp = make_input(os.path.join(self.tmp.name, "any name here"))
        self.out = os.path.join(self.tmp.name, "not", "yet", "there")

    def test_four_months_and_all_deliverables(self):
        code, err = run_main(["--input", self.inp, "--output", self.out])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(sorted(os.listdir(self.out)), DELIVERABLES)
        with open(os.path.join(self.out, "mis_summary.json")) as fh:
            mis = json.load(fh)
        self.assertEqual(sorted(mis), ["2026-07", "2026-08", "2026-09", "2026-10"])
        for month in mis.values():
            self.assertEqual(len(month), 9)
        self.assertEqual(mis["2026-07"]["revenue"], 1000.0)
        self.assertEqual(mis["2026-10"]["expenses"], 800.0)
        with open(os.path.join(self.out, "matches.csv")) as fh:
            self.assertGreaterEqual(len(fh.read().splitlines()), 9)   # header + 4 sap links + 4 bank links

    def test_second_run_is_identical_and_extra_subfolders_are_ignored(self):
        run_main(["--input", self.inp, "--output", self.out])
        first = {n: open(os.path.join(self.out, n), "rb").read() for n in DELIVERABLES if n != "mis.sqlite"}
        run_main(["--input", self.inp, "--output", self.out])
        second = {n: open(os.path.join(self.out, n), "rb").read() for n in DELIVERABLES if n != "mis.sqlite"}
        self.assertEqual(first, second)

    def count_sap(self):
        conn = sqlite3.connect(os.path.join(self.out, "mis.sqlite"))
        try:
            return conn.execute("SELECT COUNT(*) FROM sap_invoices").fetchone()[0]
        finally:
            conn.close()

    def test_default_rebuilds_the_database_and_keep_db_adds_to_it(self):
        run_main(["--input", self.inp, "--output", self.out])
        smaller = make_input(os.path.join(self.tmp.name, "second"),
                             sap="\n".join(SAP.splitlines()[:2]) + "\n")
        run_main(["--input", smaller, "--output", self.out, "--keep-db"])
        self.assertEqual(self.count_sap(), 4)
        run_main(["--input", smaller, "--output", self.out])
        self.assertEqual(self.count_sap(), 1)

    def test_missing_file_gives_one_line_and_no_partial_output(self):
        os.remove(os.path.join(self.inp, "bank_statement.csv"))
        code, err = run_main(["--input", self.inp, "--output", self.out])
        self.assertEqual(code, 1)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertTrue(err.startswith("error:"))
        self.assertNotIn("Traceback", err)
        self.assertEqual(os.listdir(self.out), [])

    def test_bad_header_gives_one_line_and_leaves_earlier_outputs_alone(self):
        run_main(["--input", self.inp, "--output", self.out])
        before = open(os.path.join(self.out, "matches.csv"), "rb").read()
        make_input(self.inp, bank=BANK.replace("Txn ID", "Transaction"))
        code, err = run_main(["--input", self.inp, "--output", self.out])
        self.assertEqual(code, 1)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("Txn ID", err)
        self.assertEqual(open(os.path.join(self.out, "matches.csv"), "rb").read(), before)
        self.assertEqual(sorted(os.listdir(self.out)), DELIVERABLES)

    def test_missing_input_folder(self):
        code, err = run_main(["--input", os.path.join(self.tmp.name, "nope"), "--output", self.out])
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("error:"))

    def test_the_bash_launcher_has_no_carriage_returns(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "run"), "rb") as fh:
            self.assertNotIn(b"\r", fh.read())


if __name__ == "__main__":
    unittest.main()
