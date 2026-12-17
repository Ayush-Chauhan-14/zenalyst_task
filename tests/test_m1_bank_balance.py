import csv
import json
import os
import shutil
import tempfile
import unittest

from misrecon import ingest

SAP_HEADER = ["Posting Date", "Document No", "Document Type", "Customer/Vendor ID",
              "Customer/Vendor Name", "Reference", "Net Amount", "GST Amount",
              "Gross Amount", "Due Date"]
TALLY_HEADER = ["Date", "Voucher Type", "Voucher No", "Party Ledger", "Narration",
                "Debit", "Credit"]
BANK_HEADER = ["Txn Date", "Value Date", "Description", "Ref / Cheque No", "Debit",
               "Credit", "Balance", "Txn ID"]
TALLY_OB = "tally_bank_ledger_opening_balance"
BANK_OB = "bank_statement_opening_balance"
WILD_TALLY = 777777.77  # deliberately unrelated to every statement below


def fmt(v):
    return "" if v is None else "%.2f" % v


def write_bank(path, lines):
    """lines: (txn_id, dd/mm/yyyy, description, debit|None, credit|None, balance)."""
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(BANK_HEADER)
        for tid, date, desc, d, c, b in lines:
            w.writerow([date, date, desc, "", fmt(d), fmt(c), fmt(b), tid])


def write_header_only(path, header):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerow(header)


def with_balance(lines, idx, new_balance):
    out = [list(x) for x in lines]
    out[idx][5] = new_balance
    return [tuple(x) for x in out]


# Fixture 1: mixed debits and credits, opening 100000.00
F1_OPEN = 100000.00
F1 = [
    ("T1", "01/07/2026", "Salary in", None, 5000.00, 105000.00),
    ("T2", "02/07/2026", "Rent", 2000.50, None, 102999.50),
    ("T3", "03/07/2026", "Fee", 1000.00, None, 101999.50),
    ("T4", "04/07/2026", "Refund", None, 250.25, 102249.75),
]
# Fixture 2: debits only, opening 250000.00
F2_OPEN = 250000.00
F2 = [
    ("D1", "05/08/2026", "Vendor A", 10000.00, None, 240000.00),
    ("D2", "06/08/2026", "Vendor B", 5000.75, None, 234999.25),
    ("D3", "07/08/2026", "Vendor C", 100.00, None, 234899.25),
]
# Fixture 3: credits only, opening 1000.00
F3_OPEN = 1000.00
F3 = [
    ("C1", "10/09/2026", "Cust A", None, 500.00, 1500.00),
    ("C2", "11/09/2026", "Cust B", None, 1234.50, 2734.50),
    ("C3", "12/09/2026", "Cust C", None, 0.25, 2734.75),
]
# Fixture 4: file order differs from txn_id order, opening 1000.00
F4_OPEN = 1000.00
F4 = [
    ("Z3", "01/10/2026", "In", None, 100.00, 1100.00),
    ("M2", "02/10/2026", "Out", 50.00, None, 1050.00),
    ("A1", "03/10/2026", "In", None, 25.50, 1075.50),
]
# Fixture 5: overdraft, opening 500.00, balances go negative and come back
F5_OPEN = 500.00
F5 = [
    ("O1", "01/12/2026", "Big payment", 800.00, None, -300.00),
    ("O2", "02/12/2026", "Small payment", 200.50, None, -500.50),
    ("O3", "03/12/2026", "Deposit", None, 1000.00, 499.50),
    ("O4", "04/12/2026", "Payment", 1000.00, None, -500.50),
]


class BalanceBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="m1_bal_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.conn = ingest.init_db(":memory:")
        self.addCleanup(self.conn.close)
        self.n = 0

    def load(self, lines, bank=None, tally=WILD_TALLY):
        """Ingest a statement; if bank is given, also ingest an opening-balances file."""
        self.n += 1
        path = os.path.join(self.tmp, "bank%d.csv" % self.n)
        write_bank(path, lines)
        ingest.ingest_bank(self.conn, path)
        if bank is not None:
            self.set_opening(bank, tally)

    def set_opening(self, bank, tally=WILD_TALLY, as_of="2026-07-01"):
        self.n += 1
        path = os.path.join(self.tmp, "ob%d.json" % self.n)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"as_of": as_of, TALLY_OB: tally, BANK_OB: bank, "note": "test"}, fh)
        ingest.ingest_opening_balances(self.conn, path)

    def insert_ob_row(self, name, amount):
        self.conn.execute("INSERT OR REPLACE INTO opening_balances (name, amount, as_of) "
                          "VALUES (?, ?, '2026-07-01')", (name, amount))
        self.conn.commit()

    def bank_count(self):
        return self.conn.execute("SELECT COUNT(*) FROM bank_transactions").fetchone()[0]

    def assertFlags(self, result, expected):
        self.assertIsInstance(result, list)
        self.assertEqual([r["txn_id"] for r in result], [e[0] for e in expected])
        for r, (tid, exp, act) in zip(result, expected):
            self.assertEqual(set(r.keys()), {"txn_id", "expected_balance", "actual_balance"})
            self.assertAlmostEqual(r["expected_balance"], exp, places=2, msg=tid)
            self.assertAlmostEqual(r["actual_balance"], act, places=2, msg=tid)


class TestConsistentStatements(BalanceBase):
    def test_consistent_statements_return_empty_list(self):
        """Debit-only, credit-only, mixed and overdraft statements that follow from the opening balance return []."""
        for lines, opening in [(F1, F1_OPEN), (F2, F2_OPEN), (F3, F3_OPEN),
                               (F4, F4_OPEN), (F5, F5_OPEN)]:
            with self.subTest(first=lines[0][0]):
                self.setUp()
                self.load(lines, opening)
                self.assertEqual(ingest.check_bank_balances(self.conn), [])

    def test_empty_bank_table_returns_empty_list(self):
        """With no bank rows the result is [] whether or not an opening balance exists."""
        self.assertEqual(ingest.check_bank_balances(self.conn), [])
        self.set_opening(123.45)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])

    def test_checked_in_line_order_not_txn_id_order(self):
        """Lines are examined in file (line_no) order; a consistent file with descending ids is clean and an edit flags in line order."""
        self.load(F4, F4_OPEN)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])
        self.load(with_balance(F4, 1, 1060.00), F4_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("M2", 1050.00, 1060.00), ("A1", 1085.50, 1075.50)])

    def test_float_noise_is_not_flagged(self):
        """Sums like 0.10 + 0.20 that differ from the stored value only by float error are not flagged."""
        lines = [
            ("N1", "01/11/2026", "a", None, 0.20, 0.30),
            ("N2", "02/11/2026", "b", None, 0.10, 0.40),
            ("N3", "03/11/2026", "c", None, 0.10, 0.50),
            ("N4", "04/11/2026", "d", None, 0.10, 0.60),
            ("N5", "05/11/2026", "e", None, 0.10, 0.70),
            ("N6", "06/11/2026", "f", 0.10, None, 0.60),
            ("N7", "07/11/2026", "g", 0.10, None, 0.50),
        ]
        self.load(lines, 0.10)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])


class TestAlteredBalances(BalanceBase):
    def test_alter_first_line(self):
        """Altering the first balance flags that line and the next, with exact expected/actual values."""
        self.load(with_balance(F1, 0, 105100.00), F1_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("T1", 105000.00, 105100.00), ("T2", 103099.50, 102999.50)])

    def test_alter_middle_line(self):
        """Altering a middle balance flags that line and the following one only."""
        self.load(with_balance(F1, 2, 101000.00), F1_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("T3", 101999.50, 101000.00), ("T4", 101250.25, 102249.75)])

    def test_alter_last_line(self):
        """Altering the last balance flags only the last line."""
        self.load(with_balance(F1, 3, 99999.99), F1_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("T4", 102249.75, 99999.99)])

    def test_non_adjacent_alterations_are_all_reported(self):
        """Altering lines 0 and 3 of F1 flags T1, T2 and T4 with correct values, so a check that stops at the first error fails."""
        lines = with_balance(with_balance(F1, 0, 105100.00), 3, 99999.99)
        self.load(lines, F1_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("T1", 105000.00, 105100.00),
                          ("T2", 103099.50, 102999.50),
                          ("T4", 102249.75, 99999.99)])

    def test_alterations_in_other_fixtures(self):
        """Alterations in the debit-only and credit-only fixtures are reported with exact values."""
        self.load(with_balance(F2, 0, 241000.00), F2_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("D1", 240000.00, 241000.00), ("D2", 235999.25, 234999.25)])
        self.setUp()
        self.load(with_balance(with_balance(F3, 0, 1400.00), 2, 2735.75), F3_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("C1", 1500.00, 1400.00), ("C2", 2634.50, 2734.50),
                          ("C3", 2734.75, 2735.75)])

    def test_flagged_ids_move_with_the_alteration(self):
        """Mutation: moving the altered line moves the flagged txn_id accordingly."""
        seen = []
        for idx in range(len(F1)):
            self.setUp()
            self.load(with_balance(F1, idx, F1[idx][5] + 777.00), F1_OPEN)
            seen.append([r["txn_id"] for r in ingest.check_bank_balances(self.conn)])
        self.assertEqual(seen, [["T1", "T2"], ["T2", "T3"], ["T3", "T4"], ["T4"]])

    def test_debit_only_statement(self):
        """Debit-only statements are checked correctly for a middle and a last alteration."""
        self.load(with_balance(F2, 1, 235000.00), F2_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("D2", 234999.25, 235000.00), ("D3", 234900.00, 234899.25)])
        self.setUp()
        self.load(with_balance(F2, 2, 234899.00), F2_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("D3", 234899.25, 234899.00)])

    def test_credit_only_statement(self):
        """Credit-only statements are checked correctly for first and last alterations."""
        self.load(with_balance(F3, 0, 1400.00), F3_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("C1", 1500.00, 1400.00), ("C2", 2634.50, 2734.50)])
        self.setUp()
        self.load(with_balance(F3, 2, 2735.75), F3_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("C3", 2734.75, 2735.75)])

    def test_one_paisa_difference_is_flagged(self):
        """A difference of 0.01 is at or above the 0.005 threshold and is flagged."""
        self.load(with_balance(F3, 2, 2734.76), F3_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("C3", 2734.75, 2734.76)])


class TestSingleLineStatement(BalanceBase):
    def test_single_line_consistent(self):
        """A one-line statement that matches the opening balance returns []."""
        for opening, line in [
            (5000.00, ("S1", "01/01/2027", "Debit", 1200.00, None, 3800.00)),
            (0.00, ("S2", "02/01/2027", "Credit", None, 10.00, 10.00)),
        ]:
            with self.subTest(txn=line[0]):
                self.setUp()
                self.load([line], opening)
                self.assertEqual(ingest.check_bank_balances(self.conn), [])

    def test_single_line_wrong_against_opening(self):
        """A one-line statement whose balance disagrees with the opening balance is flagged with exact values."""
        self.load([("S1", "01/01/2027", "Debit", 1200.00, None, 3900.00)], 5000.00)
        self.assertFlags(ingest.check_bank_balances(self.conn), [("S1", 3800.00, 3900.00)])
        self.setUp()
        self.load([("S2", "02/01/2027", "Credit", None, 10.00, 10.00)], 1.00)
        self.assertFlags(ingest.check_bank_balances(self.conn), [("S2", 11.00, 10.00)])

    def test_single_line_without_bank_opening_row_is_not_checked(self):
        """With no bank_statement_opening_balance row a one-line statement is never flagged, however wrong its balance."""
        line = ("S1", "01/01/2027", "Debit", 1200.00, None, 123456.00)
        self.load([line])
        self.assertEqual(ingest.check_bank_balances(self.conn), [])
        self.setUp()
        self.load([line])
        self.insert_ob_row(TALLY_OB, 5000.00)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])


class TestOverdraft(BalanceBase):
    def test_alter_a_negative_balance(self):
        """Altering a negative balance flags that line and the next with signed values."""
        self.load(with_balance(F5, 1, -400.50), F5_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("O2", -500.50, -400.50), ("O3", 599.50, 499.50)])

    def test_sign_error_on_first_negative_line(self):
        """Storing +300.00 where -300.00 is expected is flagged on that line and the following one."""
        self.load(with_balance(F5, 0, 300.00), F5_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("O1", -300.00, 300.00), ("O2", 99.50, -500.50)])

    def test_alter_last_negative_line(self):
        """Altering the final negative balance flags only that line."""
        self.load(with_balance(F5, 3, -500.00), F5_OPEN)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("O4", -500.50, -500.00)])


class TestOpeningBalanceInteraction(BalanceBase):
    def test_first_line_checked_against_bank_statement_opening(self):
        """A first line inconsistent with bank_statement_opening_balance is flagged using that value."""
        self.load(F1, 90000.00)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("T1", 95000.00, 105000.00)])

    def test_tally_ledger_opening_has_no_effect(self):
        """The tally_bank_ledger_opening_balance row never affects the check, for consistent and inconsistent statements."""
        self.load(F1, F1_OPEN, tally=5.00)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])
        self.set_opening(F1_OPEN, tally=-123456.78)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])
        self.set_opening(90000.00, tally=100000.00)
        self.assertFlags(ingest.check_bank_balances(self.conn), [("T1", 95000.00, 105000.00)])
        self.set_opening(90000.00, tally=105000.00 - 5000.00 + 0.0)
        self.assertFlags(ingest.check_bank_balances(self.conn), [("T1", 95000.00, 105000.00)])
        self.set_opening(90000.00, tally=1.00)
        self.assertFlags(ingest.check_bank_balances(self.conn), [("T1", 95000.00, 105000.00)])

    def test_changing_opening_and_reingesting_changes_result(self):
        """Mutation: re-ingesting a different bank opening balance toggles the flag on the first line."""
        self.load(F1, F1_OPEN)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])
        self.set_opening(100000.01)
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("T1", 105000.01, 105000.00)])
        self.set_opening(100000.00)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])

    def test_no_bank_opening_row_skips_first_line_only(self):
        """Without a bank_statement_opening_balance row the first line is unchecked but later lines still are."""
        self.load(with_balance(F1, 0, 777.00))
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("T2", 777.00 - 2000.50, 102999.50)])
        self.setUp()
        self.load(F1)
        self.insert_ob_row(TALLY_OB, 5.0)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])
        self.setUp()
        self.load(F2)
        self.insert_ob_row(TALLY_OB, 5.0)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])

    def test_opening_balance_from_grouped_string(self):
        """An opening balance given as an Indian-grouped string is used numerically."""
        self.load(F2)
        self.set_opening("2,50,000.00")
        self.assertEqual(ingest.check_bank_balances(self.conn), [])
        self.set_opening("2,50,001.00")
        self.assertFlags(ingest.check_bank_balances(self.conn),
                         [("D1", 240001.00, 240000.00)])


class TestEndToEndIngestAll(BalanceBase):
    def _folder(self, lines):
        folder = tempfile.mkdtemp(dir=self.tmp)
        write_header_only(os.path.join(folder, "sap_invoices.csv"), SAP_HEADER)
        write_header_only(os.path.join(folder, "tally_vouchers.csv"), TALLY_HEADER)
        write_bank(os.path.join(folder, "bank_statement.csv"), lines)
        return folder

    def _put_opening(self, folder, bank, tally=WILD_TALLY):
        with open(os.path.join(folder, "opening_balances.json"), "w", encoding="utf-8") as fh:
            json.dump({"as_of": "2026-07-01", TALLY_OB: tally, BANK_OB: bank, "note": "x"}, fh)

    def test_check_uses_json_bank_opening_value_and_follows_changes(self):
        """Through ingest_all, the check uses the JSON bank_statement_opening_balance and changes when the JSON is edited and ingest_all is re-run."""
        folder = self._folder(F1)
        self._put_opening(folder, 100000.00)
        result = ingest.ingest_all(self.conn, folder)
        self.assertEqual(result, {"sap": 0, "tally": 0, "bank": 4, "opening_balances": 2})
        self.assertEqual(ingest.check_bank_balances(self.conn), [])

        self._put_opening(folder, 90000.00)
        ingest.ingest_all(self.conn, folder)
        self.assertFlags(ingest.check_bank_balances(self.conn), [("T1", 95000.00, 105000.00)])

        self._put_opening(folder, "1,00,000.00")
        ingest.ingest_all(self.conn, folder)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])

        self._put_opening(folder, 100000.50)
        ingest.ingest_all(self.conn, folder)
        self.assertFlags(ingest.check_bank_balances(self.conn), [("T1", 105000.50, 105000.00)])

        self._put_opening(folder, 100000.50, tally=100000.00)
        ingest.ingest_all(self.conn, folder)
        self.assertFlags(ingest.check_bank_balances(self.conn), [("T1", 105000.50, 105000.00)])
        self.assertEqual(self.bank_count(), 4)

    def test_end_to_end_with_overdraft_fixture(self):
        """A different folder (F5 overdraft) is checked against its own JSON bank opening value."""
        folder = self._folder(F5)
        self._put_opening(folder, 500.00)
        ingest.ingest_all(self.conn, folder)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])
        self._put_opening(folder, 400.00)
        ingest.ingest_all(self.conn, folder)
        self.assertFlags(ingest.check_bank_balances(self.conn), [("O1", -400.00, -300.00)])


class TestAfterReingest(BalanceBase):
    def test_check_reflects_updated_data(self):
        """The check follows re-ingested data: broken, then fixed, then broken elsewhere."""
        self.load(with_balance(F1, 2, 101000.00), F1_OPEN)
        self.assertEqual([r["txn_id"] for r in ingest.check_bank_balances(self.conn)], ["T3", "T4"])
        self.load(F1)
        self.assertEqual(ingest.check_bank_balances(self.conn), [])
        self.load(with_balance(F1, 3, 1.00))
        self.assertFlags(ingest.check_bank_balances(self.conn), [("T4", 102249.75, 1.00)])

    def test_repeated_reingest_does_not_duplicate_flags(self):
        """Re-ingesting the same altered file keeps the row count and the flags unchanged, and re-ingesting a differently altered file changes the flags."""
        lines = with_balance(F3, 1, 2000.00)
        self.load(lines, F3_OPEN)
        first = ingest.check_bank_balances(self.conn)
        self.assertFlags(first, [("C2", 2734.50, 2000.00), ("C3", 2000.25, 2734.75)])
        self.assertEqual(self.bank_count(), len(F3))

        self.load(lines)
        second = ingest.check_bank_balances(self.conn)
        self.assertEqual(self.bank_count(), len(F3))
        self.assertEqual(first, second)

        self.load(with_balance(F3, 0, 1400.00))
        third = ingest.check_bank_balances(self.conn)
        self.assertEqual(self.bank_count(), len(F3))
        self.assertFlags(third, [("C1", 1500.00, 1400.00), ("C2", 2634.50, 2734.50)])
        self.assertNotEqual(second, third)

        self.load(F3)
        self.assertEqual(self.bank_count(), len(F3))
        self.assertEqual(ingest.check_bank_balances(self.conn), [])


if __name__ == "__main__":
    unittest.main()
