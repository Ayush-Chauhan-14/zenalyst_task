import csv
import json
import os
import shutil
import sqlite3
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
TABLES = ["sap_invoices", "tally_vouchers", "bank_transactions", "opening_balances"]
TALLY_OB = "tally_bank_ledger_opening_balance"
BANK_OB = "bank_statement_opening_balance"


def write_csv(path, header, rows):
    """csv.writer default line terminator is CRLF; the file is UTF-8 without BOM."""
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def clean(rows):
    return [list(r) for r in rows]


def pos(kind, csv_idx):
    """Position of a CSV column inside the stored tuple (SELECT * order)."""
    return kind["db_order"].index(csv_idx)


# ---------------------------------------------------------------- fixtures
# Each set: (csv rows in canonical header order, expected stored tuples in table column order).
SAP_SETS = [
    (
        [["15.05.2026", "INV-1001", "Sales", "C001", "Acme Traders Pvt Ltd", "PO-7781",
          "1,00,000.00", "18,000.00", "1,18,000.00", "29.06.2026"],
         ["03.06.2026", " INV-1002 ", "Purchase", "V044", "  Bharat Steel LLP ", "GRN-12",
          "-25,000.50", "-4,500.09", "-29,500.59", "03.07.2026"]],
        [("INV-1001", "2026-05-15", "Sales", "C001", "Acme Traders Pvt Ltd", "PO-7781",
          100000.0, 18000.0, 118000.0, "2026-06-29"),
         ("INV-1002", "2026-06-03", "Purchase", "V044", "Bharat Steel LLP", "GRN-12",
          -25000.5, -4500.09, -29500.59, "2026-07-03")],
    ),
    (
        [["01.01.2025", "S/2025/77", "Sales", "c-9", "globex  corp", "  R-9 ",
          "1,234,567.89", " 222,222.22 ", "1,456,790.11", "28.02.2025"]],
        [("S/2025/77", "2025-01-01", "Sales", "c-9", "globex  corp", "R-9",
          1234567.89, 222222.22, 1456790.11, "2025-02-28")],
    ),
    (
        [["31.12.2026", "X-0042", "Purchase", "V7", "Zeta & Sons", "REF-ZZ",
          "999.5", "0.00", "999.50", "29.02.2028"],
         ["29.02.2028", "X-0043", "Sales", "Q-1", "Quill Ltd", "Q1",
          "12", "2.16", "14.16", "30.03.2028"]],
        [("X-0042", "2026-12-31", "Purchase", "V7", "Zeta & Sons", "REF-ZZ",
          999.5, 0.0, 999.5, "2028-02-29"),
         ("X-0043", "2028-02-29", "Sales", "Q-1", "Quill Ltd", "Q1",
          12.0, 2.16, 14.16, "2028-03-30")],
    ),
]

TALLY_SETS = [
    (
        [["1-Jul-26", "Receipt", "RCT-0411", "Acme Traders Pvt Ltd",
          "  Recd from Acme Traders Pvt Ltd against Inv INV-1001, TDS deducted ", "", "1,17,000.00"],
         ["2026-07-04", "Payment", "PMT-1791", "Bharat Steel LLP",
          "Paid to Bharat Steel LLP against Bill GRN-12", "25,000.50", ""]],
        [("RCT-0411", "2026-07-01", "Receipt", "Acme Traders Pvt Ltd",
          "Recd from Acme Traders Pvt Ltd against Inv INV-1001, TDS deducted", 0.0, 117000.0),
         ("PMT-1791", "2026-07-04", "Payment", "Bharat Steel LLP",
          "Paid to Bharat Steel LLP against Bill GRN-12", 25000.5, 0.0)],
    ),
    (
        [["01-Dec-25", "Journal", "JV/09", "Globex Corp", "Reversal entry", "-5,000.00", "0.00"],
         ["15-Mar-30", "Receipt", "RCT-0007", "  Zeta Sons ", "Recd cheque 000123, TDS @10%", "", "1234.5"]],
        [("JV/09", "2025-12-01", "Journal", "Globex Corp", "Reversal entry", -5000.0, 0.0),
         ("RCT-0007", "2030-03-15", "Receipt", "Zeta Sons", "Recd cheque 000123, TDS @10%", 0.0, 1234.5)],
    ),
    (
        [["29-Feb-28", "Journal", "J-9", "Quill Ltd", "x  y", "0.00", "0.00"],
         ["2026-12-31", "Payment", "PMT-0001", "Mehta & Co", "Bulk payment, vendor Mehta", "7,50,000.00", ""],
         ["9-Jan-27", "Receipt", "RCT-0002", "mehta & co",
          "Recd from mehta & co against Inv INV-2207, TDS deducted", "", "1"]],
        [("J-9", "2028-02-29", "Journal", "Quill Ltd", "x  y", 0.0, 0.0),
         ("PMT-0001", "2026-12-31", "Payment", "Mehta & Co", "Bulk payment, vendor Mehta", 750000.0, 0.0),
         ("RCT-0002", "2027-01-09", "Receipt", "mehta & co",
          "Recd from mehta & co against Inv INV-2207, TDS deducted", 0.0, 1.0)],
    ),
]

BANK_SETS = [
    (
        [["01/07/2026", "02/07/2026", "NEFT Acme Traders", "UTR123", "", "1,18,000.00",
          "6,18,000.00", "B001"],
         ["03/07/2026", "03/07/2026", " CHQ 000123 Bharat ", "", "25,000.50", "",
          "5,92,999.50", "B002"]],
        [("B001", 1, "2026-07-01", "2026-07-02", "NEFT Acme Traders", "UTR123",
          0.0, 118000.0, 618000.0),
         ("B002", 2, "2026-07-03", "2026-07-03", "CHQ 000123 Bharat", "",
          25000.5, 0.0, 592999.5)],
    ),
    (
        [["03/04/2026", "04/04/2026", "Fee", "", "10.00", "", "99,990.00", "TX-9"],
         ["30/04/2026", "30/04/2026", "Interest", "INT-APR", "", "1,234.5", "1,01,224.50", "TX-10"],
         ["31/12/2026", "01/01/2027", "Sweep", " SW 77 ", "500.00", "0.00", "1,00,724.50", "TX-11"]],
        [("TX-9", 1, "2026-04-03", "2026-04-04", "Fee", "", 10.0, 0.0, 99990.0),
         ("TX-10", 2, "2026-04-30", "2026-04-30", "Interest", "INT-APR", 0.0, 1234.5, 101224.5),
         ("TX-11", 3, "2026-12-31", "2027-01-01", "Sweep", "SW 77", 500.0, 0.0, 100724.5)],
    ),
    (
        [["29/02/2028", "01/03/2028", "UPI Quill", "", "0.00", "75.25", "75.25", "z1"],
         ["01/03/2028", "01/03/2028", "ATM", "ATM-5", "75.25", "", "0.00", "z2"]],
        [("z1", 1, "2028-02-29", "2028-03-01", "UPI Quill", "", 0.0, 75.25, 75.25),
         ("z2", 2, "2028-03-01", "2028-03-01", "ATM", "ATM-5", 75.25, 0.0, 0.0)],
    ),
]

# Grouped (Indian/western/padded/negative) values in every amount column.
SAP_GROUPED = (
    [["15.05.2026", "G1", "Sales", "C9", "Grp One", "r", "12,34,567.80", "2,22,222.22",
      "14,56,790.02", "14.06.2026"],
     ["16.05.2026", "G2", "Purchase", "V9", "Grp Two", "r2", "7,654,321.10", "-1,23,456.00",
      " 9,876.50 ", "15.06.2026"]],
    [("G1", "2026-05-15", "Sales", "C9", "Grp One", "r", 1234567.8, 222222.22, 1456790.02, "2026-06-14"),
     ("G2", "2026-05-16", "Purchase", "V9", "Grp Two", "r2", 7654321.1, -123456.0, 9876.5, "2026-06-15")],
)
TALLY_GROUPED = (
    [["1-Aug-26", "Receipt", "RCT-G1", "P One", "n", "1,23,456.78", "9,87,654.32"],
     ["2-Aug-26", "Payment", "PMT-G2", "P Two", "n2", " 7,654,321.10 ", "-1,000"]],
    [("RCT-G1", "2026-08-01", "Receipt", "P One", "n", 123456.78, 987654.32),
     ("PMT-G2", "2026-08-02", "Payment", "P Two", "n2", 7654321.1, -1000.0)],
)
BANK_GROUPED = (
    [["01/02/2026", "01/02/2026", "d", "", "1,23,456.78", "", "12,34,567.00", "G1"],
     ["02/02/2026", "03/02/2026", "c", "R2", "", "9,87,654.32", "22,22,221.32", "G2"],
     ["03/02/2026", "03/02/2026", "both", "", "1,000.5", "2,00,000.25", "3,00,000.00", "G3"]],
    [("G1", 1, "2026-02-01", "2026-02-01", "d", "", 123456.78, 0.0, 1234567.0),
     ("G2", 2, "2026-02-02", "2026-02-03", "c", "R2", 0.0, 987654.32, 2222221.32),
     ("G3", 3, "2026-02-03", "2026-02-03", "both", "", 1000.5, 200000.25, 300000.0)],
)

# Rows where every optional cell is blank.
SAP_BLANK = (
    [["10.10.2026", "B-1", "", "", "", "", "1.00", "0.00", "1.00", "11.10.2026"]],
    [("B-1", "2026-10-10", "", "", "", "", 1.0, 0.0, 1.0, "2026-10-11")],
)
TALLY_BLANK = (
    [["5-Oct-26", "", "J-1", "", "", "", ""]],
    [("J-1", "2026-10-05", "", "", "", 0.0, 0.0)],
)
BANK_BLANK = (
    [["05/10/2026", "05/10/2026", "", "", "", "", "10.00", "BK1"]],
    [("BK1", 1, "2026-10-05", "2026-10-05", "", "", 0.0, 0.0, 10.0)],
)

# csv_idx / db_order: csv column index for each stored column (None = computed, bank line_no).
# mut: (csv idx, new csv cell, new stored value) for one-column-at-a-time mapping checks.
KINDS = {
    "sap": dict(
        fn="ingest_sap", file="sap_invoices.csv", table="sap_invoices",
        header=SAP_HEADER, sets=SAP_SETS, key_idx=1,
        db_order=[1, 0, 2, 3, 4, 5, 6, 7, 8, 9], skip=(),
        date_cols=[0, 9], required=[0, 1, 6, 7, 8, 9], amt_cols=[6, 7, 8],
        bad_cal="31.04.2026", wrong_fmt="03/04/2026",
        text_idx=4, amt_idx=6, text_cols=[4, 5], swap_csv=(6, 7),
        grouped=SAP_GROUPED, blank=SAP_BLANK,
        mut=[(0, "20.12.2030", "2030-12-20"), (9, "21.12.2030", "2030-12-21"),
             (2, "Purchase", "Purchase"), (3, "ZZ99", "ZZ99"),
             (4, "  New Name  ", "New Name"), (5, "NEWREF", "NEWREF"),
             (6, "6,543.21", 6543.21), (7, "1,111.11", 1111.11), (8, "7,654.32", 7654.32)],
        full_update=(
            ["20.09.2027", "INV-1001", "Purchase", "V555", " Delta Foods ", "PO-9999",
             "2,500.00", "450.00", "2,950.00", "20.10.2027"],
            ("INV-1001", "2027-09-20", "Purchase", "V555", "Delta Foods", "PO-9999",
             2500.0, 450.0, 2950.0, "2027-10-20")),
    ),
    "tally": dict(
        fn="ingest_tally", file="tally_vouchers.csv", table="tally_vouchers",
        header=TALLY_HEADER, sets=TALLY_SETS, key_idx=2,
        db_order=[2, 0, 1, 3, 4, 5, 6], skip=(),
        date_cols=[0], required=[0, 2], amt_cols=[5, 6],
        bad_cal="31-Apr-26", wrong_fmt="03.04.2026",
        text_idx=4, amt_idx=5, text_cols=[3, 4], swap_csv=(5, 6),
        grouped=TALLY_GROUPED, blank=TALLY_BLANK,
        mut=[(0, "20-Dec-30", "2030-12-20"), (1, "Journal", "Journal"),
             (3, "New Ledger", "New Ledger"), (4, "New narr, TDS", "New narr, TDS"),
             (5, "6,543.21", 6543.21), (6, "1,111.11", 1111.11)],
        full_update=(
            ["30-Nov-27", "Payment", "RCT-0411", "Delta Foods", "new narration, with comma",
             "333.30", "44.40"],
            ("RCT-0411", "2027-11-30", "Payment", "Delta Foods", "new narration, with comma",
             333.3, 44.4)),
    ),
    "bank": dict(
        fn="ingest_bank", file="bank_statement.csv", table="bank_transactions",
        header=BANK_HEADER, sets=BANK_SETS, key_idx=7,
        db_order=[7, None, 0, 1, 2, 3, 4, 5, 6], skip=(1,),
        date_cols=[0, 1], required=[0, 1, 6, 7], amt_cols=[4, 5, 6],
        bad_cal="31/04/2026", wrong_fmt="03.04.2026",
        text_idx=2, amt_idx=6, text_cols=[2, 3], swap_csv=(4, 5),
        grouped=BANK_GROUPED, blank=BANK_BLANK,
        mut=[(0, "20/12/2030", "2030-12-20"), (1, "21/12/2030", "2030-12-21"),
             (2, "New Desc", "New Desc"), (3, "NEWREF", "NEWREF"),
             (4, "6,543.21", 6543.21), (5, "1,111.11", 1111.11), (6, "7,654.32", 7654.32)],
        full_update=(
            ["28/02/2027", "01/03/2027", "Wire Out", "WIRE-9", "333.30", "44.40",
             "4,444.40", "B001"],
            ("B001", 1, "2027-02-28", "2027-03-01", "Wire Out", "WIRE-9", 333.3, 44.4, 4444.4)),
    ),
}

OB_SETS = [
    ({"as_of": "2026-07-01", TALLY_OB: 500000.00, BANK_OB: "5,00,000.00", "note": "Opening for July"},
     {TALLY_OB: (500000.0, "2026-07-01"), BANK_OB: (500000.0, "2026-07-01")}),
    ({"as_of": "2027-01-01", TALLY_OB: " 1,23,456.50 ", BANK_OB: -250000.75,
      "note": "n", "extra": 123},
     {TALLY_OB: (123456.5, "2027-01-01"), BANK_OB: (-250000.75, "2027-01-01")}),
    ({"as_of": "2028-02-29", TALLY_OB: "-0.50", BANK_OB: 12345678.9, "note": ""},
     {TALLY_OB: (-0.5, "2028-02-29"), BANK_OB: (12345678.9, "2028-02-29")}),
]

TRICKY_TEXT = [
    '  Müller, "Éclair" ₹ & Co\nsecond line  ',
    'Zoë "Q", Ltd ₹5,00,000\nx\ny',
    'Recd from Acme Traders Pvt Ltd against Inv INV-1001, TDS deducted',
    '  Recd from Globex Corp against Inv INV-3310, "part", TDS deducted ₹  ',
]


class Base(unittest.TestCase):
    _n = 0

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="m1_ingest_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.conn = None
        self.addCleanup(self.close)
        self.reset()

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def reset(self):
        self.close()
        self.conn = ingest.init_db(":memory:")

    def open_file_db(self, name):
        path = os.path.join(self.tmp, name)
        self.close()
        self.conn = ingest.init_db(path)
        return path

    def reopen(self, path):
        self.close()
        self.conn = ingest.init_db(path)

    @staticmethod
    def other_count(path, table):
        c = sqlite3.connect(path)
        try:
            return c.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]
        finally:
            c.close()

    def write(self, kind, rows, header=None):
        Base._n += 1
        path = os.path.join(self.tmp, "f%d.csv" % Base._n)
        write_csv(path, header if header is not None else kind["header"], rows)
        return path

    def run_ingest(self, kind, rows, header=None):
        return getattr(ingest, kind["fn"])(self.conn, self.write(kind, rows, header))

    def snap(self, kind):
        cur = self.conn.execute("SELECT * FROM %s" % kind["table"])
        return {r[0]: tuple(r) for r in cur.fetchall()}

    def counts(self):
        return {t: self.conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
                for t in TABLES}

    @staticmethod
    def exp(expected):
        return {t[0]: tuple(t) for t in expected}

    @staticmethod
    def strip(kind, d):
        return {k: tuple(v for i, v in enumerate(t) if i not in kind["skip"])
                for k, t in d.items()}

    def write_ob(self, data):
        Base._n += 1
        path = os.path.join(self.tmp, "ob%d.json" % Base._n)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        return path

    def write_raw(self, text):
        Base._n += 1
        path = os.path.join(self.tmp, "raw%d.json" % Base._n)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return path

    def ob_snap(self):
        cur = self.conn.execute("SELECT name, amount, as_of FROM opening_balances")
        return {r[0]: (r[1], r[2]) for r in cur.fetchall()}

    @staticmethod
    def variants(kind, row):
        """Invalid versions of one row: (label, row)."""
        out = []

        def add(label, idx, value):
            r = list(row)
            r[idx] = value
            out.append((label, r))

        for i in kind["date_cols"]:
            add("bad_cal_%d" % i, i, kind["bad_cal"])
            add("wrong_fmt_%d" % i, i, kind["wrong_fmt"])
            add("garbage_%d" % i, i, "not-a-date")
        for i in kind["required"]:
            add("blank_%d" % i, i, "")
        for i in kind["amt_cols"]:
            add("abc_%d" % i, i, "abc")
            add("dots_%d" % i, i, "1.2.3")
        add("ws_key", kind["key_idx"], "   ")
        add("tab_key", kind["key_idx"], "\t")
        return out

    @classmethod
    def rep_variants(cls, kind, row):
        pick = {"bad_cal_%d" % kind["date_cols"][0],
                "wrong_fmt_%d" % kind["date_cols"][-1],
                "abc_%d" % kind["amt_cols"][-1],
                "blank_%d" % kind["key_idx"]}
        return [(l, r) for l, r in cls.variants(kind, row) if l in pick]


# ---------------------------------------------------------------- mapping
class TestFieldMapping(Base):
    def test_every_field_mapped_and_converted(self):
        """Each ingest stores every row with all columns mapped, dates in ISO, amounts as REAL, text trimmed."""
        for name, kind in KINDS.items():
            for i, (rows, expected) in enumerate(kind["sets"]):
                with self.subTest(kind=name, fixture=i):
                    self.reset()
                    n = self.run_ingest(kind, rows)
                    self.assertEqual(n, len(rows))
                    self.assertEqual(self.snap(kind), self.exp(expected))

    def test_each_column_maps_to_its_own_stored_column(self):
        """Mutation: changing one CSV column at a time changes exactly the matching stored column."""
        for name, kind in KINDS.items():
            rows, expected = kind["sets"][0]
            for csv_idx, new_cell, new_value in kind["mut"]:
                with self.subTest(kind=name, column=kind["header"][csv_idx]):
                    self.reset()
                    mutated = clean(rows)
                    mutated[0][csv_idx] = new_cell
                    self.run_ingest(kind, mutated)
                    want = list(expected[0])
                    p = pos(kind, csv_idx)
                    self.assertNotEqual(want[p], new_value)
                    want[p] = new_value
                    stored = self.snap(kind)
                    self.assertEqual(stored[want[0]], tuple(want))
                    self.assertEqual(stored[expected[1][0]], tuple(expected[1]))

    def test_grouped_values_in_every_amount_column_are_stored(self):
        """Indian, western, padded and negative values in every amount column are stored exactly."""
        for name, kind in KINDS.items():
            rows, expected = kind["grouped"]
            with self.subTest(kind=name):
                self.reset()
                self.assertEqual(self.run_ingest(kind, rows), len(rows))
                self.assertEqual(self.snap(kind), self.exp(expected))

    def test_blank_optional_cells_stored_as_empty_text_or_zero(self):
        """Blank optional text cells are stored as '' (not NULL) and blank Debit/Credit as 0.0."""
        for name, kind in KINDS.items():
            rows, expected = kind["blank"]
            with self.subTest(kind=name):
                self.reset()
                self.run_ingest(kind, rows)
                self.assertEqual(self.snap(kind), self.exp(expected))
                row = self.conn.execute("SELECT * FROM %s" % kind["table"]).fetchone()
                self.assertNotIn(None, tuple(row))

    def test_text_inner_spacing_and_case_preserved_outer_trimmed(self):
        """Surrounding whitespace is trimmed from text, but case and inner spaces are kept."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                self.reset()
                rows, expected = kind["sets"][0]
                rows = clean(rows)
                rows[0][kind["text_idx"]] = "   aCmE   tRaDeRs   "
                self.run_ingest(kind, rows)
                stored = self.snap(kind)[expected[0][0]]
                self.assertEqual(stored[pos(kind, kind["text_idx"])], "aCmE   tRaDeRs")

    def test_keys_are_trimmed(self):
        """Whitespace around a key is trimmed before storing."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                self.reset()
                rows, expected = kind["sets"][0]
                rows = clean(rows)
                rows[0][kind["key_idx"]] = "  " + rows[0][kind["key_idx"]] + " "
                self.run_ingest(kind, rows)
                self.assertEqual(set(self.snap(kind)), {t[0] for t in expected})

    def test_bank_line_no_is_position_and_blank_debit_credit_are_zero(self):
        """Bank line_no is the 1-based file position; blank Debit/Credit are 0.0 and blank Ref is ''."""
        kind = KINDS["bank"]
        rows = [["05/08/2026", "05/08/2026", "A", "", "", "10.00", "10.00", "Q1"],
                ["06/08/2026", "07/08/2026", "B", "R-2", "3.00", "", "7.00", "Q2"],
                ["07/08/2026", "07/08/2026", "C", "", "", "", "7.00", "Q3"]]
        self.run_ingest(kind, rows)
        got = self.conn.execute(
            "SELECT txn_id, line_no, value_date, ref_no, debit, credit FROM bank_transactions "
            "ORDER BY line_no").fetchall()
        self.assertEqual([tuple(r) for r in got],
                         [("Q1", 1, "2026-08-05", "", 0.0, 10.0),
                          ("Q2", 2, "2026-08-07", "R-2", 3.0, 0.0),
                          ("Q3", 3, "2026-08-07", "", 0.0, 0.0)])

    def test_sap_gross_is_not_validated_against_net_plus_gst(self):
        """A SAP row whose Gross differs from Net + GST is stored as given."""
        kind = KINDS["sap"]
        self.run_ingest(kind, [["10.10.2026", "MIS-1", "Sales", "C1", "N", "r",
                                "100.00", "18.00", "999.00", "10.11.2026"]])
        self.assertEqual(self.snap(kind)["MIS-1"][6:9], (100.0, 18.0, 999.0))

    def test_crlf_utf8_no_bom_fixture_ingests(self):
        """Files written with CRLF line endings and no BOM ingest correctly."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                self.reset()
                rows, expected = kind["sets"][0]
                path = self.write(kind, rows)
                with open(path, "rb") as fh:
                    raw = fh.read()
                self.assertEqual(raw.count(b"\r\n"), len(rows) + 1)
                self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
                getattr(ingest, kind["fn"])(self.conn, path)
                self.assertEqual(self.snap(kind), self.exp(expected))


class TestColumnMapping(Base):
    def test_columns_matched_by_name_not_position(self):
        """Shuffling the CSV column order gives the same stored rows."""
        for name, kind in KINDS.items():
            n = len(kind["header"])
            orders = {"reversed": list(range(n))[::-1],
                      "rotated": list(range(3, n)) + list(range(3))}
            for i, (rows, expected) in enumerate(kind["sets"]):
                for label, order in orders.items():
                    with self.subTest(kind=name, fixture=i, order=label):
                        self.reset()
                        header = [kind["header"][j] for j in order]
                        shuffled = [[r[j] for j in order] for r in rows]
                        count = self.run_ingest(kind, shuffled, header=header)
                        self.assertEqual(count, len(rows))
                        self.assertEqual(self.snap(kind), self.exp(expected))

    def test_extra_unknown_columns_are_ignored(self):
        """Extra unknown columns, in the middle and at the end, do not change the stored rows."""
        for name, kind in KINDS.items():
            for i, (rows, expected) in enumerate(kind["sets"]):
                with self.subTest(kind=name, fixture=i):
                    self.reset()
                    header = list(kind["header"])
                    header.insert(1, "Unknown Col")
                    header.append("Remarks")
                    extended = []
                    for r in rows:
                        r = list(r)
                        r.insert(1, 'junk, "x"')
                        r.append("zzz")
                        extended.append(r)
                    self.run_ingest(kind, extended, header=header)
                    self.assertEqual(self.snap(kind), self.exp(expected))

    def test_swapping_two_header_names_swaps_the_stored_columns(self):
        """Mutation: swapping two header names (data unchanged) moves the values into the other stored columns."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                self.reset()
                rows, expected = kind["sets"][0]
                a, b = kind["swap_csv"]
                header = list(kind["header"])
                header[a], header[b] = header[b], header[a]
                self.run_ingest(kind, rows, header=header)
                pa, pb = pos(kind, a), pos(kind, b)
                swapped = []
                for t in expected:
                    t = list(t)
                    t[pa], t[pb] = t[pb], t[pa]
                    swapped.append(tuple(t))
                self.assertNotEqual(self.exp(swapped), self.exp(expected))
                self.assertEqual(self.snap(kind), self.exp(swapped))

    def test_header_names_are_stripped_of_surrounding_whitespace(self):
        """Headers padded with spaces still match their columns."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                self.reset()
                rows, expected = kind["sets"][1]
                header = ["  " + h + " " for h in kind["header"]]
                self.run_ingest(kind, rows, header=header)
                self.assertEqual(self.snap(kind), self.exp(expected))

    def test_header_names_are_case_sensitive_and_exact(self):
        """A header that differs in case or inner spacing counts as a missing column and raises ValueError."""
        for name, kind in KINDS.items():
            rows = kind["sets"][0][0]
            for idx, h in enumerate(kind["header"]):
                with self.subTest(kind=name, header=h):
                    self.reset()
                    header = list(kind["header"])
                    header[idx] = h.lower()
                    with self.assertRaises(ValueError):
                        self.run_ingest(kind, rows, header=header)
                    self.assertEqual(self.snap(kind), {})
        self.reset()
        header = list(SAP_HEADER)
        header[3] = "Customer / Vendor ID"
        with self.assertRaises(ValueError):
            self.run_ingest(KINDS["sap"], SAP_SETS[0][0], header=header)
        header = list(BANK_HEADER)
        header[3] = "Ref/Cheque No"
        with self.assertRaises(ValueError):
            self.run_ingest(KINDS["bank"], BANK_SETS[0][0], header=header)
        self.assertEqual(self.counts()["sap_invoices"] + self.counts()["bank_transactions"], 0)


class TestTextEncoding(Base):
    def test_quotes_commas_unicode_and_newlines_stored_exactly(self):
        """Free-text columns containing commas, quotes, rupee sign, accents, TDS narrations and embedded newlines are stored exactly, after trimming."""
        for name, kind in KINDS.items():
            for csv_idx in kind["text_cols"]:
                for text in TRICKY_TEXT:
                    with self.subTest(kind=name, column=kind["header"][csv_idx], text=text[:12]):
                        self.reset()
                        rows, expected = kind["sets"][0]
                        rows = clean(rows)
                        rows[0][csv_idx] = text
                        self.run_ingest(kind, rows)
                        stored = self.snap(kind)
                        self.assertEqual(stored[expected[0][0]][pos(kind, csv_idx)], text.strip())
                        self.assertEqual(len(stored), len(rows))
                        self.assertEqual(stored[expected[1][0]], tuple(expected[1]))


# ---------------------------------------------------------------- idempotency / upsert
class TestIdempotencyAndUpsert(Base):
    def test_ingest_twice_is_unchanged(self):
        """Ingesting the same file twice leaves every row and the row count unchanged."""
        for name, kind in KINDS.items():
            for i, (rows, expected) in enumerate(kind["sets"]):
                with self.subTest(kind=name, fixture=i):
                    self.reset()
                    self.run_ingest(kind, rows)
                    first = self.snap(kind)
                    n = self.run_ingest(kind, rows)
                    self.assertEqual(n, len(rows))
                    self.assertEqual(self.snap(kind), first)
                    self.assertEqual(first, self.exp(expected))
                    count = self.conn.execute(
                        "SELECT COUNT(*) FROM %s" % kind["table"]).fetchone()[0]
                    self.assertEqual(count, len(rows))

    def test_changed_row_is_updated_without_duplicates(self):
        """A second file changing the amount and text of an existing key updates that row only and adds no duplicate."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                self.reset()
                rows, expected = kind["sets"][0]
                self.run_ingest(kind, rows)
                v2 = clean(rows)
                v2[0][kind["amt_idx"]] = "9,99,999.99"
                v2[0][kind["text_idx"]] = "Renamed Party"
                self.run_ingest(kind, v2)
                stored = self.snap(kind)
                self.assertEqual(len(stored), len(rows))
                changed = list(expected[0])
                changed[pos(kind, kind["amt_idx"])] = 999999.99
                changed[pos(kind, kind["text_idx"])] = "Renamed Party"
                self.assertEqual(stored[changed[0]], tuple(changed))
                for t in expected[1:]:
                    self.assertEqual(stored[t[0]], tuple(t))

    def test_upsert_updates_every_non_key_field(self):
        """Changing every non-key field of one row in a second file stores all the new values and leaves other rows alone."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                self.reset()
                rows, expected = kind["sets"][0]
                self.run_ingest(kind, rows)
                new_row, new_expected = kind["full_update"]
                for i in range(1, len(expected[0])):
                    if i in kind["skip"]:
                        continue
                    self.assertNotEqual(expected[0][i], new_expected[i],
                                        "fixture error: field %d unchanged" % i)
                v2 = clean(rows)
                v2[0] = list(new_row)
                self.run_ingest(kind, v2)
                stored = self.snap(kind)
                self.assertEqual(len(stored), len(rows))
                self.assertEqual(stored[new_expected[0]], tuple(new_expected))
                for t in expected[1:]:
                    self.assertEqual(stored[t[0]], tuple(t))

    def test_new_keys_added_and_old_rows_kept(self):
        """A second file with new keys adds them and keeps the earlier rows untouched."""
        for name, kind in KINDS.items():
            for a, b in [(0, 1), (1, 2), (2, 0)]:
                with self.subTest(kind=name, a=a, b=b):
                    self.reset()
                    rows_a, exp_a = kind["sets"][a]
                    rows_b, exp_b = kind["sets"][b]
                    self.run_ingest(kind, rows_a)
                    self.run_ingest(kind, rows_b)
                    stored = self.snap(kind)
                    self.assertEqual(len(stored), len(exp_a) + len(exp_b))
                    self.assertEqual(self.strip(kind, stored),
                                     self.strip(kind, self.exp(list(exp_a) + list(exp_b))))

    def test_rows_absent_from_later_file_are_not_deleted(self):
        """Rows missing from a later file stay in the table."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                self.reset()
                rows, expected = kind["sets"][0]
                self.run_ingest(kind, rows)
                self.run_ingest(kind, rows[:1])
                self.assertEqual(self.strip(kind, self.snap(kind)),
                                 self.strip(kind, self.exp(expected)))

    def test_duplicate_key_in_one_file_last_wins(self):
        """When a key repeats within one file, only the last row is stored, and the return value counts every row read."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                self.reset()
                rows, expected = kind["sets"][0]
                dup = list(rows[0])
                dup[kind["amt_idx"]] = "777.70"
                dup[kind["text_idx"]] = "  Last Wins  "
                n = self.run_ingest(kind, clean(rows) + [dup])
                self.assertEqual(n, len(rows) + 1)
                stored = self.snap(kind)
                self.assertEqual(len(stored), len(rows))
                key0 = expected[0][0]
                self.assertEqual(stored[key0][pos(kind, kind["amt_idx"])], 777.7)
                self.assertEqual(stored[key0][pos(kind, kind["text_idx"])], "Last Wins")
                self.assertEqual(self.strip(kind, {expected[1][0]: stored[expected[1][0]]}),
                                 self.strip(kind, {expected[1][0]: tuple(expected[1])}))

    def test_tally_same_date_different_format_same_row(self):
        """Re-ingesting a voucher with the same date in another Tally format stores an identical row."""
        kind = KINDS["tally"]
        for formats, iso in [(("1-Jul-26", "01-Jul-26", "2026-07-01"), "2026-07-01"),
                             (("9-Sep-27", "09-Sep-27", "2027-09-09"), "2027-09-09")]:
            with self.subTest(iso=iso):
                self.reset()
                for fmt in formats:
                    self.run_ingest(kind, [[fmt, "Receipt", "RCT-D1", "P Co", "n", "10.00", ""]])
                    self.assertEqual(self.snap(kind),
                                     {"RCT-D1": ("RCT-D1", iso, "Receipt", "P Co", "n", 10.0, 0.0)})
        self.run_ingest(kind, [["10-Sep-27", "Receipt", "RCT-D1", "P Co", "n", "10.00", ""]])
        self.assertEqual(self.snap(kind)["RCT-D1"][1], "2027-09-10")

    def test_file_database_reopened_between_runs(self):
        """A file DB keeps its rows across init_db calls and re-ingest after reopening adds no duplicates."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                path = self.open_file_db("db_%s.sqlite" % name)
                rows_a, exp_a = kind["sets"][0]
                rows_b, exp_b = kind["sets"][1]
                self.run_ingest(kind, rows_a)
                self.reopen(path)
                self.assertEqual(self.snap(kind), self.exp(exp_a))
                self.run_ingest(kind, rows_a)
                self.assertEqual(self.snap(kind), self.exp(exp_a))
                self.reopen(path)
                self.run_ingest(kind, rows_b)
                self.assertEqual(self.strip(kind, self.snap(kind)),
                                 self.strip(kind, self.exp(list(exp_a) + list(exp_b))))
                self.close()

    def test_init_db_twice_on_same_file_is_safe(self):
        """Calling init_db twice on one file does not fail and does not wipe stored rows."""
        path = self.open_file_db("twice.sqlite")
        self.conn.execute("INSERT INTO opening_balances (name, amount, as_of) "
                          "VALUES ('probe', 12.5, '2026-01-01')")
        self.conn.commit()
        self.reopen(path)
        self.assertEqual(self.ob_snap(), {"probe": (12.5, "2026-01-01")})


# ---------------------------------------------------------------- errors
class TestErrors(Base):
    def test_bad_row_first_or_last_on_empty_and_populated_tables_changes_nothing(self):
        """Any invalid row, first or last, raises ValueError and leaves empty and populated tables exactly as before."""
        for name, kind in KINDS.items():
            rows_a = kind["sets"][0][0]
            rows_b = kind["sets"][1][0]
            good = clean(kind["sets"][2][0])
            for label, bad in self.variants(kind, rows_b[0]):
                for position in ("first", "last"):
                    for state in ("empty", "populated"):
                        with self.subTest(kind=name, variant=label, position=position, state=state):
                            self.reset()
                            if state == "populated":
                                self.run_ingest(kind, rows_a)
                            before = self.snap(kind)
                            data = [bad] + good if position == "first" else good + [bad]
                            with self.assertRaises(ValueError):
                                self.run_ingest(kind, data)
                            self.assertEqual(self.snap(kind), before)

    def test_update_before_a_bad_row_is_not_left_applied(self):
        """A valid update of an existing key followed by a bad row leaves the stored row at its old values."""
        for name, kind in KINDS.items():
            rows_a, exp_a = kind["sets"][0]
            rows_b = kind["sets"][1][0]
            for label, bad in self.rep_variants(kind, rows_b[0]):
                with self.subTest(kind=name, variant=label):
                    self.reset()
                    self.run_ingest(kind, rows_a)
                    changed = clean(rows_a)
                    changed[0][kind["amt_idx"]] = "5,55,555.55"
                    changed[0][kind["text_idx"]] = "Should Not Stick"
                    with self.assertRaises(ValueError):
                        self.run_ingest(kind, changed + [bad])
                    self.assertEqual(self.snap(kind), self.exp(exp_a))

    def test_bad_value_in_each_amount_column_is_rejected_on_its_own(self):
        """An invalid value in any single amount column (all three SAP, both Tally, all three bank) raises ValueError and stores nothing."""
        for name, kind in KINDS.items():
            for idx in kind["amt_cols"]:
                for bad_value in ("abc", "1.2.3", "1e5", "12abc"):
                    with self.subTest(kind=name, column=kind["header"][idx], value=bad_value):
                        self.reset()
                        bad_row = list(kind["sets"][1][0][0])
                        bad_row[idx] = bad_value
                        with self.assertRaises(ValueError):
                            self.run_ingest(kind, clean(kind["sets"][2][0]) + [bad_row])
                        self.assertEqual(self.snap(kind), {})

    def test_blank_required_cells_rejected_but_blank_optional_cells_accepted(self):
        """Blank required cells raise ValueError; the same row with only optional cells blank is stored."""
        for name, kind in KINDS.items():
            rows, expected = kind["blank"]
            for idx in kind["required"]:
                with self.subTest(kind=name, blank=kind["header"][idx]):
                    self.reset()
                    broken = clean(kind["sets"][0][0])
                    broken[1][idx] = ""
                    with self.assertRaises(ValueError):
                        self.run_ingest(kind, broken)
                    self.assertEqual(self.snap(kind), {})
            with self.subTest(kind=name, case="optional blanks"):
                self.reset()
                self.run_ingest(kind, rows)
                self.assertEqual(self.snap(kind), self.exp(expected))

    def test_missing_file_raises_and_changes_nothing(self):
        """A path that does not exist raises FileNotFoundError and leaves the table as it was."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                self.reset()
                rows, expected = kind["sets"][0]
                self.run_ingest(kind, rows)
                missing = os.path.join(self.tmp, "does_not_exist_%s.csv" % name)
                with self.assertRaises(FileNotFoundError):
                    getattr(ingest, kind["fn"])(self.conn, missing)
                self.assertEqual(self.snap(kind), self.exp(expected))

    def test_missing_required_column_raises(self):
        """Dropping any column from the header raises ValueError and stores nothing."""
        for name, kind in KINDS.items():
            rows = kind["sets"][0][0]
            for drop in range(len(kind["header"])):
                with self.subTest(kind=name, dropped=kind["header"][drop]):
                    self.reset()
                    header = [h for i, h in enumerate(kind["header"]) if i != drop]
                    trimmed = [[c for i, c in enumerate(r) if i != drop] for r in rows]
                    with self.assertRaises(ValueError):
                        self.run_ingest(kind, trimmed, header=header)
                    self.assertEqual(self.snap(kind), {})

    def test_header_only_file_returns_zero_and_changes_nothing(self):
        """A file with only a header returns 0 and leaves empty and populated tables unchanged."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                self.reset()
                self.assertEqual(self.run_ingest(kind, []), 0)
                self.assertEqual(self.snap(kind), {})
                rows, expected = kind["sets"][1]
                self.run_ingest(kind, rows)
                self.assertEqual(self.run_ingest(kind, []), 0)
                self.assertEqual(self.snap(kind), self.exp(expected))


class TestFailureLeavesNoState(Base):
    def test_csv_ingest_after_failure_succeeds_and_is_durable(self):
        """After a failed ingest, a valid ingest on the same connection succeeds, is visible to a second connection, and survives reopening."""
        for name, kind in KINDS.items():
            rows_a, exp_a = kind["sets"][0]
            rows_b = kind["sets"][1][0]
            for label, bad in self.rep_variants(kind, rows_b[0]):
                with self.subTest(kind=name, variant=label):
                    path = self.open_file_db("state_%s_%s.sqlite" % (name, label))
                    with self.assertRaises(ValueError):
                        self.run_ingest(kind, clean(rows_a) + [bad])
                    self.assertEqual(self.other_count(path, kind["table"]), 0)
                    n = self.run_ingest(kind, rows_a)
                    self.assertEqual(n, len(rows_a))
                    self.assertEqual(self.other_count(path, kind["table"]), len(rows_a))
                    self.reopen(path)
                    self.assertEqual(self.snap(kind), self.exp(exp_a))
                    self.close()

    def test_opening_balances_after_failure_succeeds_and_is_durable(self):
        """After a failed opening-balance ingest, a valid one succeeds on the same connection and persists after reopening."""
        for i, (data, expected) in enumerate(OB_SETS):
            with self.subTest(fixture=i):
                path = self.open_file_db("state_ob_%d.sqlite" % i)
                bad = dict(data)
                bad[BANK_OB] = "abc"
                with self.assertRaises(ValueError):
                    ingest.ingest_opening_balances(self.conn, self.write_ob(bad))
                self.assertEqual(self.other_count(path, "opening_balances"), 0)
                n = ingest.ingest_opening_balances(self.conn, self.write_ob(data))
                self.assertEqual(n, 2)
                self.assertEqual(self.other_count(path, "opening_balances"), 2)
                self.reopen(path)
                self.assertEqual(self.ob_snap(), expected)
                self.close()


# ---------------------------------------------------------------- opening balances
class TestOpeningBalances(Base):
    def assertOBFails(self, payload, exc=ValueError):
        """payload is a dict (dumped as JSON) or a str (written raw)."""
        def write():
            return self.write_raw(payload) if isinstance(payload, str) else self.write_ob(payload)
        self.reset()
        with self.assertRaises(exc):
            ingest.ingest_opening_balances(self.conn, write())
        self.assertEqual(self.ob_snap(), {})
        ingest.ingest_opening_balances(self.conn, self.write_ob(OB_SETS[0][0]))
        with self.assertRaises(exc):
            ingest.ingest_opening_balances(self.conn, write())
        self.assertEqual(self.ob_snap(), OB_SETS[0][1])

    def test_exactly_two_rows_stored_with_parsed_amount_and_as_of(self):
        """A valid file stores exactly two rows with parsed amounts and the as_of date on both, ignores note/unknown keys, and returns 2."""
        for i, (data, expected) in enumerate(OB_SETS):
            with self.subTest(fixture=i):
                self.reset()
                n = ingest.ingest_opening_balances(self.conn, self.write_ob(data))
                self.assertEqual(n, 2)
                self.assertEqual(self.ob_snap(), expected)
                self.assertEqual(self.counts()["opening_balances"], 2)

    def test_idempotent_twice(self):
        """Ingesting the same opening balances twice leaves the table unchanged and returns 2 each time."""
        for i, (data, expected) in enumerate(OB_SETS):
            with self.subTest(fixture=i):
                self.reset()
                path = self.write_ob(data)
                ingest.ingest_opening_balances(self.conn, path)
                self.assertEqual(ingest.ingest_opening_balances(self.conn, path), 2)
                self.assertEqual(self.ob_snap(), expected)

    def test_durable_after_reopen(self):
        """Opening balances in a file DB are still there after closing and reopening via init_db."""
        for i, (data, expected) in enumerate(OB_SETS):
            with self.subTest(fixture=i):
                path = self.open_file_db("ob_dur_%d.sqlite" % i)
                ingest.ingest_opening_balances(self.conn, self.write_ob(data))
                self.assertEqual(self.other_count(path, "opening_balances"), 2)
                self.reopen(path)
                self.assertEqual(self.ob_snap(), expected)
                self.close()

    def test_changed_balance_updates_only_that_row(self):
        """Mutation: changing one balance updates that row; the other row is unchanged."""
        ingest.ingest_opening_balances(self.conn, self.write_ob(OB_SETS[0][0]))
        changed = dict(OB_SETS[0][0])
        changed[BANK_OB] = "6,00,000.25"
        ingest.ingest_opening_balances(self.conn, self.write_ob(changed))
        self.assertEqual(self.ob_snap(), {TALLY_OB: (500000.0, "2026-07-01"),
                                          BANK_OB: (600000.25, "2026-07-01")})
        changed[TALLY_OB] = -1.5
        ingest.ingest_opening_balances(self.conn, self.write_ob(changed))
        self.assertEqual(self.ob_snap(), {TALLY_OB: (-1.5, "2026-07-01"),
                                          BANK_OB: (600000.25, "2026-07-01")})

    def test_changed_as_of_updates_both_rows(self):
        """Mutation: changing as_of and re-ingesting updates the as_of of both rows."""
        ingest.ingest_opening_balances(self.conn, self.write_ob(OB_SETS[0][0]))
        changed = dict(OB_SETS[0][0])
        changed["as_of"] = "2026-08-01"
        ingest.ingest_opening_balances(self.conn, self.write_ob(changed))
        self.assertEqual(self.ob_snap(), {TALLY_OB: (500000.0, "2026-08-01"),
                                          BANK_OB: (500000.0, "2026-08-01")})

    def test_missing_keys_raise(self):
        """A missing as_of or a missing balance key raises ValueError and changes nothing."""
        base = OB_SETS[1][0]
        for missing in ("as_of", TALLY_OB, BANK_OB):
            with self.subTest(missing=missing):
                self.assertOBFails({k: v for k, v in base.items() if k != missing})

    def test_as_of_must_be_a_valid_iso_date_string(self):
        """as_of that is not a string, or not a valid YYYY-MM-DD calendar date, raises ValueError."""
        for bad in [20260701, None, True, ["2026-07-01"], {"d": 1}, "2026-02-30", "26-01-2026",
                    "", "2026-13-01", "2027-02-29", "2026/07/01", "01-07-2026", "garbage"]:
            with self.subTest(as_of=bad):
                data = dict(OB_SETS[0][0])
                data["as_of"] = bad
                self.assertOBFails(data)

    def test_invalid_balance_values_raise_for_either_key(self):
        """A balance that is null, true, false, a list, an object or an invalid amount string raises ValueError, whichever key holds it."""
        for key in (TALLY_OB, BANK_OB):
            for bad in [None, True, False, [1], [], {"a": 1}, {}, "abc", "1.2.3", "", "   "]:
                with self.subTest(key=key, value=bad):
                    data = dict(OB_SETS[0][0])
                    data[key] = bad
                    self.assertOBFails(data)

    def test_non_object_root_raises(self):
        """A JSON root that is a list, number, string, null or boolean raises ValueError."""
        for root in ["[]", "[1, 2]", "5", "3.5", '"text"', "null", "true"]:
            with self.subTest(root=root):
                self.assertOBFails(root)

    def test_malformed_or_empty_json_raises(self):
        """Malformed JSON and an empty file raise ValueError and change nothing."""
        for text in ['{"as_of": "2026-07-01"', "not json at all", "", "   "]:
            with self.subTest(text=text):
                self.assertOBFails(text)

    def test_missing_file_raises(self):
        """A missing JSON path raises FileNotFoundError."""
        with self.assertRaises(FileNotFoundError):
            ingest.ingest_opening_balances(self.conn, os.path.join(self.tmp, "nope.json"))
        self.assertEqual(self.ob_snap(), {})


# ---------------------------------------------------------------- isolation
class TestTableIsolation(Base):
    def test_each_ingest_touches_only_its_own_table(self):
        """After one ingest function runs, the other three tables stay empty."""
        for name, kind in KINDS.items():
            with self.subTest(kind=name):
                self.reset()
                rows, _ = kind["sets"][0]
                self.run_ingest(kind, rows)
                expected = {t: 0 for t in TABLES}
                expected[kind["table"]] = len(rows)
                self.assertEqual(self.counts(), expected)
        self.reset()
        ingest.ingest_opening_balances(self.conn, self.write_ob(OB_SETS[0][0]))
        self.assertEqual(self.counts(), {"sap_invoices": 0, "tally_vouchers": 0,
                                         "bank_transactions": 0, "opening_balances": 2})

    def test_same_key_string_lives_separately_in_all_three_source_tables(self):
        """The key 'A1' can exist in the SAP, Tally and bank tables as three independent rows."""
        sap, tally, bank = KINDS["sap"], KINDS["tally"], KINDS["bank"]
        sap_row = ["01.01.2026", "A1", "Sales", "C1", "Sap Party", "r1", "1.00", "0.00", "1.00", "31.01.2026"]
        tally_row = ["1-Jan-26", "Receipt", "A1", "Tally Party", "n1", "", "2.00"]
        bank_row = ["01/01/2026", "02/01/2026", "Bank desc", "rf", "3.00", "", "4.00", "A1"]
        self.run_ingest(sap, [sap_row])
        self.run_ingest(tally, [tally_row])
        self.run_ingest(bank, [bank_row])
        self.assertEqual(self.snap(sap), {"A1": ("A1", "2026-01-01", "Sales", "C1", "Sap Party", "r1",
                                                  1.0, 0.0, 1.0, "2026-01-31")})
        self.assertEqual(self.snap(tally), {"A1": ("A1", "2026-01-01", "Receipt", "Tally Party", "n1", 0.0, 2.0)})
        self.assertEqual(self.snap(bank), {"A1": ("A1", 1, "2026-01-01", "2026-01-02", "Bank desc", "rf",
                                                   3.0, 0.0, 4.0)})
        sap_row[6] = "9.00"
        self.run_ingest(sap, [sap_row])
        self.assertEqual(self.snap(sap)["A1"][6], 9.0)
        self.assertEqual(self.snap(tally)["A1"][6], 2.0)
        self.assertEqual(self.snap(bank)["A1"][6], 3.0)
        self.assertEqual(self.counts(), {"sap_invoices": 1, "tally_vouchers": 1,
                                         "bank_transactions": 1, "opening_balances": 0})


# ---------------------------------------------------------------- ingest_all
class TestIngestAll(Base):
    def build_folder(self, i):
        folder = tempfile.mkdtemp(dir=self.tmp)
        for name in ("sap", "tally", "bank"):
            kind = KINDS[name]
            write_csv(os.path.join(folder, kind["file"]), kind["header"], kind["sets"][i][0])
        with open(os.path.join(folder, "opening_balances.json"), "w", encoding="utf-8") as fh:
            json.dump(OB_SETS[i][0], fh)
        return folder

    def all_snaps(self):
        return ({n: self.snap(k) for n, k in KINDS.items()}, self.ob_snap())

    def test_ingest_all_loads_everything_and_returns_counts(self):
        """ingest_all reads the four files and returns the per-source counts."""
        for i in range(3):
            with self.subTest(fixture=i):
                self.reset()
                result = ingest.ingest_all(self.conn, self.build_folder(i))
                self.assertEqual(result, {
                    "sap": len(SAP_SETS[i][0]), "tally": len(TALLY_SETS[i][0]),
                    "bank": len(BANK_SETS[i][0]), "opening_balances": 2})
                snaps, obs = self.all_snaps()
                self.assertEqual(snaps["sap"], self.exp(SAP_SETS[i][1]))
                self.assertEqual(snaps["tally"], self.exp(TALLY_SETS[i][1]))
                self.assertEqual(snaps["bank"], self.exp(BANK_SETS[i][1]))
                self.assertEqual(obs, OB_SETS[i][1])

    def test_ingest_all_twice_is_idempotent(self):
        """Running ingest_all twice returns the same counts and leaves every table identical."""
        for i in range(3):
            with self.subTest(fixture=i):
                self.reset()
                folder = self.build_folder(i)
                r1 = ingest.ingest_all(self.conn, folder)
                s1 = self.all_snaps()
                c1 = self.counts()
                r2 = ingest.ingest_all(self.conn, folder)
                self.assertEqual(r1, r2)
                self.assertEqual(self.all_snaps(), s1)
                self.assertEqual(self.counts(), c1)

    def test_ingest_all_durable_after_reopen(self):
        """Rows loaded by ingest_all into a file DB are all still there after closing and reopening via init_db."""
        for i in range(3):
            with self.subTest(fixture=i):
                path = self.open_file_db("all_dur_%d.sqlite" % i)
                folder = self.build_folder(i)
                ingest.ingest_all(self.conn, folder)
                self.assertEqual(self.other_count(path, "sap_invoices"), len(SAP_SETS[i][0]))
                self.assertEqual(self.other_count(path, "opening_balances"), 2)
                self.reopen(path)
                snaps, obs = self.all_snaps()
                self.assertEqual(snaps["sap"], self.exp(SAP_SETS[i][1]))
                self.assertEqual(snaps["tally"], self.exp(TALLY_SETS[i][1]))
                self.assertEqual(snaps["bank"], self.exp(BANK_SETS[i][1]))
                self.assertEqual(obs, OB_SETS[i][1])
                ingest.ingest_all(self.conn, folder)
                self.reopen(path)
                self.assertEqual(self.all_snaps(), (snaps, obs))
                self.close()

    def test_ingest_all_picks_up_changes_in_one_file_only(self):
        """Mutation: editing one SAP row in the folder and re-running changes only that row."""
        folder = self.build_folder(0)
        ingest.ingest_all(self.conn, folder)
        before = self.all_snaps()
        rows = clean(SAP_SETS[0][0])
        rows[0][6] = "50.00"
        write_csv(os.path.join(folder, "sap_invoices.csv"), SAP_HEADER, rows)
        ingest.ingest_all(self.conn, folder)
        after = self.all_snaps()
        self.assertEqual(after[0]["sap"]["INV-1001"][6], 50.0)
        self.assertEqual(after[0]["sap"]["INV-1002"], before[0]["sap"]["INV-1002"])
        self.assertEqual(after[0]["tally"], before[0]["tally"])
        self.assertEqual(after[0]["bank"], before[0]["bank"])
        self.assertEqual(after[1], before[1])

    def test_missing_file_in_folder_raises(self):
        """A folder lacking any one of the four files raises FileNotFoundError."""
        for victim in ["sap_invoices.csv", "tally_vouchers.csv", "bank_statement.csv",
                       "opening_balances.json"]:
            with self.subTest(missing=victim):
                self.reset()
                folder = self.build_folder(1)
                os.remove(os.path.join(folder, victim))
                with self.assertRaises(FileNotFoundError):
                    ingest.ingest_all(self.conn, folder)


# ================================================================ decided behaviours (round 2)
# Optional columns (csv idx) per source, used by the whitespace-only checks.
WS_COLS = {
    "sap": dict(opt_text=[2, 3, 4, 5], opt_amt=[]),
    "tally": dict(opt_text=[1, 3, 4], opt_amt=[5, 6]),
    "bank": dict(opt_text=[2, 3], opt_amt=[4, 5]),
}
WS_VALUES = (" ", "     ", "\t", " \t ")
PAD_FORMATS = [" %s", "%s ", "  %s\t", "\t%s  "]
# (bad-row fixture set, good-rows fixture set, populated fixture set): keys are disjoint across sets.
TRIPLES = [(1, 2, 0), (2, 0, 1), (0, 1, 2)]
TALLY_DATE_CASES = [("1-Jul-26", "2026-07-01"), ("01-Jul-26", "2026-07-01"),
                    ("2026-07-04", "2026-07-04"), ("9-Nov-25", "2025-11-09"),
                    ("05-Feb-28", "2028-02-05"), ("2027-12-31", "2027-12-31"),
                    ("31-Jan-30", "2030-01-31")]


# ---------------------------------------------------------------- 1. whitespace-only cells
class TestWhitespaceOnlyCells(Base):
    def test_whitespace_only_required_cells_are_rejected(self):
        """A whitespace-only value (space, spaces, tab) in any required column raises ValueError and leaves empty and populated tables exactly as before, whether the bad row is first or last."""
        for name, kind in KINDS.items():
            for idx in kind["required"]:
                for b, g, p in TRIPLES:
                    for ws in WS_VALUES:
                        for position in ("first", "last"):
                            for state in ("empty", "populated"):
                                with self.subTest(kind=name, column=kind["header"][idx], fixture=b,
                                                  ws=repr(ws), position=position, state=state):
                                    self.reset()
                                    if state == "populated":
                                        self.run_ingest(kind, kind["sets"][p][0])
                                    before = self.snap(kind)
                                    counts_before = self.counts()
                                    bad = list(kind["sets"][b][0][0])
                                    bad[idx] = ws
                                    good = clean(kind["sets"][g][0])
                                    data = [bad] + good if position == "first" else good + [bad]
                                    with self.assertRaises(ValueError):
                                        self.run_ingest(kind, data)
                                    self.assertEqual(self.snap(kind), before)
                                    self.assertEqual(self.counts(), counts_before)

    def test_same_rows_with_a_real_value_in_that_cell_are_accepted(self):
        """Negative twin: the unmodified rows (real value in the cell) ingest fine, so the rejection above is caused by the whitespace."""
        for name, kind in KINDS.items():
            for b, g, p in TRIPLES:
                with self.subTest(kind=name, fixture=b):
                    self.reset()
                    rows, expected = kind["sets"][b]
                    self.assertEqual(self.run_ingest(kind, rows), len(rows))
                    self.assertEqual(self.snap(kind), self.exp(expected))

    def test_whitespace_only_optional_cells_are_stored_as_empty_or_zero(self):
        """A whitespace-only optional text cell is stored as '' and a whitespace-only Debit/Credit as 0.0 (never NULL), on every fixture, one cell at a time."""
        for name, kind in KINDS.items():
            cols = WS_COLS[name]
            for b in range(3):
                rows, expected = kind["sets"][b]
                for idx in cols["opt_text"] + cols["opt_amt"]:
                    for ws in WS_VALUES:
                        with self.subTest(kind=name, fixture=b, column=kind["header"][idx], ws=repr(ws)):
                            self.reset()
                            mutated = clean(rows)
                            mutated[0][idx] = ws
                            self.run_ingest(kind, mutated)
                            want = list(expected[0])
                            want[pos(kind, idx)] = 0.0 if idx in cols["opt_amt"] else ""
                            stored = self.snap(kind)
                            self.assertEqual(stored[want[0]], tuple(want))
                            self.assertNotIn(None, stored[want[0]])
                            for t in expected[1:]:
                                self.assertEqual(stored[t[0]], tuple(t))

    def test_whitespace_only_in_all_optional_cells_at_once(self):
        """Every optional cell whitespace-only in the same row is stored as ''/0.0 while the required cells keep their values."""
        for name, kind in KINDS.items():
            cols = WS_COLS[name]
            for b in range(3):
                with self.subTest(kind=name, fixture=b):
                    self.reset()
                    rows, expected = kind["sets"][b]
                    mutated = clean(rows)
                    want = list(expected[0])
                    for n, idx in enumerate(cols["opt_text"] + cols["opt_amt"]):
                        mutated[0][idx] = WS_VALUES[n % len(WS_VALUES)]
                        want[pos(kind, idx)] = 0.0 if idx in cols["opt_amt"] else ""
                    self.run_ingest(kind, mutated)
                    stored = self.snap(kind)
                    self.assertEqual(stored[want[0]], tuple(want))
                    self.assertNotIn(None, stored[want[0]])

    def test_optional_cells_with_real_text_are_not_blanked(self):
        """Mutation: the same optional cells with real text keep that text, so only whitespace-only values become ''."""
        for name, kind in KINDS.items():
            cols = WS_COLS[name]
            for idx in cols["opt_text"]:
                with self.subTest(kind=name, column=kind["header"][idx]):
                    self.reset()
                    rows, expected = kind["sets"][0]
                    mutated = clean(rows)
                    mutated[0][idx] = "  keep me  "
                    self.run_ingest(kind, mutated)
                    self.assertEqual(self.snap(kind)[expected[0][0]][pos(kind, idx)], "keep me")


# ---------------------------------------------------------------- 2. strict as_of
class TestOpeningBalancesAsOfStrict(Base):
    def assertOBFails(self, data):
        self.reset()
        with self.assertRaises(ValueError):
            ingest.ingest_opening_balances(self.conn, self.write_ob(data))
        self.assertEqual(self.ob_snap(), {})
        ingest.ingest_opening_balances(self.conn, self.write_ob(OB_SETS[0][0]))
        with self.assertRaises(ValueError):
            ingest.ingest_opening_balances(self.conn, self.write_ob(data))
        self.assertEqual(self.ob_snap(), OB_SETS[0][1])

    def test_non_zero_padded_as_of_is_rejected_atomically(self):
        """as_of values 2026-7-1, 2026-07-1 and 2026-7-01 raise ValueError and leave empty and populated tables unchanged."""
        for bad in ["2026-7-1", "2026-07-1", "2026-7-01", "2027-3-9", "2028-12-5"]:
            for i in range(3):
                with self.subTest(as_of=bad, fixture=i):
                    data = dict(OB_SETS[i][0])
                    data["as_of"] = bad
                    self.assertOBFails(data)

    def test_zero_padded_as_of_is_accepted_and_stored_on_both_rows(self):
        """Valid zero-padded dates (including 2028-02-29 and 2027-12-31) are accepted and stored as given on both rows."""
        for good in ["2028-02-29", "2027-12-31", "2026-07-01", "2026-01-09", "2029-10-10"]:
            for i in range(3):
                with self.subTest(as_of=good, fixture=i):
                    self.reset()
                    data = dict(OB_SETS[i][0])
                    data["as_of"] = good
                    n = ingest.ingest_opening_balances(self.conn, self.write_ob(data))
                    self.assertEqual(n, 2)
                    expected = {k: (v[0], good) for k, v in OB_SETS[i][1].items()}
                    self.assertEqual(self.ob_snap(), expected)

    def test_unpadded_variant_fails_where_padded_variant_succeeds(self):
        """Mutation: the same file passes with 2026-07-01 and fails with 2026-7-01, and the stored as_of is the padded one."""
        self.reset()
        data = dict(OB_SETS[0][0])
        data["as_of"] = "2026-07-01"
        ingest.ingest_opening_balances(self.conn, self.write_ob(data))
        before = self.ob_snap()
        data["as_of"] = "2026-7-01"
        with self.assertRaises(ValueError):
            ingest.ingest_opening_balances(self.conn, self.write_ob(data))
        self.assertEqual(self.ob_snap(), before)
        self.assertEqual(before[BANK_OB][1], "2026-07-01")

    def test_valid_ingest_after_rejected_as_of_succeeds_and_is_durable(self):
        """After a rejected as_of, a valid ingest on the same connection succeeds, is visible to a second connection and survives reopening."""
        for bad in ["2026-7-1", "2026-07-1", "2026-7-01"]:
            for i in range(3):
                with self.subTest(as_of=bad, fixture=i):
                    path = self.open_file_db("asof_%d_%s.sqlite" % (i, bad))
                    broken = dict(OB_SETS[i][0])
                    broken["as_of"] = bad
                    with self.assertRaises(ValueError):
                        ingest.ingest_opening_balances(self.conn, self.write_ob(broken))
                    self.assertEqual(self.other_count(path, "opening_balances"), 0)
                    n = ingest.ingest_opening_balances(self.conn, self.write_ob(OB_SETS[i][0]))
                    self.assertEqual(n, 2)
                    self.assertEqual(self.other_count(path, "opening_balances"), 2)
                    self.reopen(path)
                    self.assertEqual(self.ob_snap(), OB_SETS[i][1])
                    self.close()


# ---------------------------------------------------------------- 3. ingest_all is all-or-nothing
COMBOS = [(0, 1), (1, 2), (2, 0)]  # (populated/base set, extra set whose rows are new keys)


class TestIngestAllAtomic(Base):
    def full_state(self):
        out = {}
        for t in TABLES:
            cur = self.conn.execute("SELECT * FROM %s" % t)
            out[t] = {r[0]: tuple(r) for r in cur.fetchall()}
        return out

    def build(self, base, extra=None, ob_index=None, damage=None):
        """Folder from fixture set `base`; with `extra`, the first row of each source is updated and the
        extra set's rows are appended (new keys). `damage` breaks one of the four files."""
        folder = tempfile.mkdtemp(dir=self.tmp)
        ob_index = base if ob_index is None else ob_index
        expected = {}
        for name, kind in KINDS.items():
            rows = clean(kind["sets"][base][0])
            exp = [tuple(t) for t in kind["sets"][base][1]]
            if extra is not None:
                rows[0][kind["amt_idx"]] = "4,321.50"
                changed = list(exp[0])
                changed[pos(kind, kind["amt_idx"])] = 4321.5
                exp[0] = tuple(changed)
                rows += clean(kind["sets"][extra][0])
                exp += [tuple(t) for t in kind["sets"][extra][1]]
            expected[kind["table"]] = {t[0]: t for t in exp}
            if damage and damage[0] == name and damage[1] in ("first", "last"):
                bad = dict(self.rep_variants(kind, rows[0]))[damage[2]]
                rows = [bad] + rows if damage[1] == "first" else rows + [bad]
            if damage and damage[0] == name and damage[1] == "missing":
                continue
            write_csv(os.path.join(folder, kind["file"]), kind["header"], rows)
        expected["opening_balances"] = {k: (k, v[0], v[1]) for k, v in OB_SETS[ob_index][1].items()}
        ob_path = os.path.join(folder, "opening_balances.json")
        if damage and damage[0] == "ob":
            if damage[1] == "payload":
                with open(ob_path, "w", encoding="utf-8") as fh:
                    if isinstance(damage[2], str):
                        fh.write(damage[2])
                    else:
                        json.dump(damage[2], fh)
        else:
            with open(ob_path, "w", encoding="utf-8") as fh:
                json.dump(OB_SETS[ob_index][0], fh)
        return folder, expected

    def damages(self):
        out = []
        for name, kind in KINDS.items():
            labels = [l for l, _ in self.rep_variants(kind, kind["sets"][0][0][0])]
            for label in labels:
                out.append((name, "last", label))
            out.append((name, "first", labels[0]))
            out.append((name, "missing"))
        base = OB_SETS[0][0]
        bad_balance = dict(base)
        bad_balance[BANK_OB] = "abc"
        bad_calendar = dict(base)
        bad_calendar["as_of"] = "2026-02-30"
        bad_padding = dict(base)
        bad_padding["as_of"] = "2026-7-1"
        no_tally_key = {k: v for k, v in base.items() if k != TALLY_OB}
        for payload in (bad_balance, bad_calendar, bad_padding, no_tally_key,
                        '{"as_of": "2026-07-01"', "[]", ""):
            out.append(("ob", "payload", payload))
        out.append(("ob", "missing"))
        return out

    def sample_damages(self):
        """One damage per file plus one missing file per file."""
        out = []
        for name, kind in KINDS.items():
            label = self.rep_variants(kind, kind["sets"][0][0][0])[0][0]
            out.append((name, "last", label))
            out.append((name, "missing"))
        bad = dict(OB_SETS[0][0])
        bad[BANK_OB] = "abc"
        out.append(("ob", "payload", bad))
        out.append(("ob", "missing"))
        return out

    @staticmethod
    def exc_for(damage):
        return FileNotFoundError if damage[1] == "missing" else ValueError

    def test_any_invalid_or_missing_file_leaves_database_untouched(self):
        """If any one of the four files is invalid or missing, ingest_all raises and every table is exactly as before, on an empty database and on a populated one that the new valid files would have updated and extended."""
        for p, q in COMBOS:
            for state in ("empty", "populated"):
                for damage in self.damages():
                    with self.subTest(base=p, extra=q, state=state, damage=str(damage)[:60]):
                        self.reset()
                        if state == "populated":
                            first, _ = self.build(p)
                            ingest.ingest_all(self.conn, first)
                        before = self.full_state()
                        folder, would_be = self.build(p, q, q, damage)
                        with self.assertRaises(self.exc_for(damage)):
                            ingest.ingest_all(self.conn, folder)
                        self.assertEqual(self.full_state(), before)
                        if state == "populated":
                            self.assertNotEqual(would_be, before)

    def test_valid_new_folder_after_failure_applies_updates_and_additions(self):
        """Mutation: after a failed ingest_all on a populated DB, the same folder repaired is applied in full, with updated rows, new rows and new opening balances."""
        for p, q in COMBOS:
            for damage in self.sample_damages():
                with self.subTest(base=p, extra=q, damage=str(damage)[:60]):
                    self.reset()
                    first, _ = self.build(p)
                    ingest.ingest_all(self.conn, first)
                    before = self.full_state()
                    broken, _ = self.build(p, q, q, damage)
                    with self.assertRaises(self.exc_for(damage)):
                        ingest.ingest_all(self.conn, broken)
                    self.assertEqual(self.full_state(), before)
                    repaired, expected = self.build(p, q, q)
                    result = ingest.ingest_all(self.conn, repaired)
                    self.assertEqual(result, {
                        "sap": len(expected["sap_invoices"]),
                        "tally": len(expected["tally_vouchers"]),
                        "bank": len(expected["bank_transactions"]),
                        "opening_balances": 2})
                    state = self.full_state()
                    for kind in KINDS.values():
                        self.assertEqual(self.strip(kind, state[kind["table"]]),
                                         self.strip(kind, expected[kind["table"]]))
                    self.assertEqual(state["opening_balances"], expected["opening_balances"])
                    self.assertNotEqual(state, before)

    def test_valid_ingest_all_after_failure_succeeds_and_is_durable(self):
        """After a failed ingest_all on a file DB, a valid ingest_all on the same connection succeeds, is visible to a second connection, and survives reopening."""
        for i in range(3):
            for n, damage in enumerate(self.sample_damages()):
                with self.subTest(fixture=i, damage=str(damage)[:60]):
                    path = self.open_file_db("allfail_%d_%d.sqlite" % (i, n))
                    broken, _ = self.build(i, None, i, damage)
                    with self.assertRaises(self.exc_for(damage)):
                        ingest.ingest_all(self.conn, broken)
                    for t in TABLES:
                        self.assertEqual(self.other_count(path, t), 0)
                    good, expected = self.build(i)
                    result = ingest.ingest_all(self.conn, good)
                    self.assertEqual(result, {"sap": len(SAP_SETS[i][0]), "tally": len(TALLY_SETS[i][0]),
                                              "bank": len(BANK_SETS[i][0]), "opening_balances": 2})
                    for t in TABLES:
                        self.assertEqual(self.other_count(path, t), len(expected[t]))
                    self.reopen(path)
                    self.assertEqual(self.full_state(), expected)
                    self.close()

    def test_failure_leaves_no_open_transaction(self):
        """Right after a failed ingest_all a second connection can write to the file DB and commit, on empty and populated databases."""
        for state in ("empty", "populated"):
            for n, damage in enumerate(self.sample_damages()):
                with self.subTest(state=state, damage=str(damage)[:60]):
                    path = self.open_file_db("notxn_%s_%d.sqlite" % (state, n))
                    if state == "populated":
                        first, _ = self.build(0)
                        ingest.ingest_all(self.conn, first)
                    broken, _ = self.build(0, 1, 1, damage)
                    with self.assertRaises(self.exc_for(damage)):
                        ingest.ingest_all(self.conn, broken)
                    other = sqlite3.connect(path, timeout=0.5)
                    try:
                        other.execute("INSERT INTO opening_balances (name, amount, as_of) "
                                      "VALUES ('probe', 1.0, '2026-01-01')")
                        other.commit()
                    finally:
                        other.close()
                    self.assertEqual(self.ob_snap()["probe"], (1.0, "2026-01-01"))
                    self.close()

    def test_two_different_valid_folders_still_load_normally(self):
        """Negative twin: valid folders (different fixtures) load completely, so the rollbacks above are caused by the damage and not by ingest_all refusing to load."""
        for i in range(3):
            with self.subTest(fixture=i):
                self.reset()
                folder, expected = self.build(i)
                ingest.ingest_all(self.conn, folder)
                self.assertEqual(self.full_state(), expected)


# ---------------------------------------------------------------- 4. padded date cells
class TestPaddedDates(Base):
    def test_padded_date_cell_is_stored_same_as_unpadded(self):
        """Leading and/or trailing spaces or tabs around a date cell are trimmed: the stored rows equal those from the unpadded file, in every date column of every source, on three fixtures."""
        for name, kind in KINDS.items():
            for b, (rows, expected) in enumerate(kind["sets"]):
                for idx in kind["date_cols"]:
                    for fmt in PAD_FORMATS:
                        with self.subTest(kind=name, fixture=b, column=kind["header"][idx], pad=repr(fmt)):
                            self.reset()
                            padded = clean(rows)
                            for r in padded:
                                r[idx] = fmt % r[idx]
                            self.assertEqual(self.run_ingest(kind, padded), len(rows))
                            self.assertEqual(self.snap(kind), self.exp(expected))

    def test_all_date_columns_padded_at_once(self):
        """Padding every date column of a row together still stores the unpadded values."""
        for name, kind in KINDS.items():
            for b, (rows, expected) in enumerate(kind["sets"]):
                for fmt in PAD_FORMATS:
                    with self.subTest(kind=name, fixture=b, pad=repr(fmt)):
                        self.reset()
                        padded = clean(rows)
                        for r in padded:
                            for idx in kind["date_cols"]:
                                r[idx] = fmt % r[idx]
                        self.run_ingest(kind, padded)
                        self.assertEqual(self.snap(kind), self.exp(expected))

    def test_padded_tally_date_in_each_of_its_three_formats(self):
        """A padded Tally Date in d-Mon-yy, dd-Mon-yy or ISO form is stored as the same ISO date as the unpadded cell."""
        kind = KINDS["tally"]
        for cell, iso in TALLY_DATE_CASES:
            for fmt in PAD_FORMATS:
                with self.subTest(cell=cell, pad=repr(fmt)):
                    self.reset()
                    row = [cell, "Journal", "J-PAD", "Pad Party", "n", "1.00", ""]
                    self.run_ingest(kind, [row])
                    unpadded = self.snap(kind)
                    self.assertEqual(unpadded["J-PAD"][1], iso)
                    row = list(row)
                    row[0] = fmt % cell
                    self.run_ingest(kind, [row])
                    self.assertEqual(self.snap(kind), unpadded)
                    self.assertEqual(self.counts()["tally_vouchers"], 1)

    def test_changing_a_padded_date_changes_the_stored_row(self):
        """Mutation: replacing a padded date with a different valid (padded) date changes exactly that stored date."""
        for name, kind in KINDS.items():
            rows, expected = kind["sets"][0]
            for csv_idx, new_cell, new_value in kind["mut"]:
                if csv_idx not in kind["date_cols"]:
                    continue
                for fmt in PAD_FORMATS:
                    with self.subTest(kind=name, column=kind["header"][csv_idx], pad=repr(fmt)):
                        self.reset()
                        mutated = clean(rows)
                        mutated[0][csv_idx] = fmt % new_cell
                        self.run_ingest(kind, mutated)
                        want = list(expected[0])
                        p = pos(kind, csv_idx)
                        self.assertNotEqual(want[p], new_value)
                        want[p] = new_value
                        stored = self.snap(kind)
                        self.assertEqual(stored[want[0]], tuple(want))
                        self.assertEqual(stored[expected[1][0]], tuple(expected[1]))

    def test_padded_reingest_over_unpadded_rows_changes_nothing(self):
        """Ingesting a padded copy of an already stored file leaves every row and count unchanged."""
        for name, kind in KINDS.items():
            for b, (rows, expected) in enumerate(kind["sets"]):
                with self.subTest(kind=name, fixture=b):
                    self.reset()
                    self.run_ingest(kind, rows)
                    before = self.snap(kind)
                    padded = clean(rows)
                    for r in padded:
                        for idx in kind["date_cols"]:
                            r[idx] = "  %s\t" % r[idx]
                    self.run_ingest(kind, padded)
                    self.assertEqual(self.snap(kind), before)
                    self.assertEqual(before, self.exp(expected))

    def test_padded_invalid_date_is_still_rejected(self):
        """A padded date that is invalid (bad calendar date, wrong source format, garbage) raises ValueError and leaves empty and populated tables unchanged."""
        for name, kind in KINDS.items():
            good = clean(kind["sets"][2][0])
            for idx in kind["date_cols"]:
                for label, value in (("calendar", kind["bad_cal"]), ("format", kind["wrong_fmt"]),
                                     ("garbage", "not-a-date")):
                    for fmt in PAD_FORMATS:
                        for state in ("empty", "populated"):
                            with self.subTest(kind=name, column=kind["header"][idx], kind_of_bad=label,
                                              pad=repr(fmt), state=state):
                                self.reset()
                                if state == "populated":
                                    self.run_ingest(kind, kind["sets"][0][0])
                                before = self.snap(kind)
                                bad = list(kind["sets"][1][0][0])
                                bad[idx] = fmt % value
                                with self.assertRaises(ValueError):
                                    self.run_ingest(kind, good + [bad])
                                self.assertEqual(self.snap(kind), before)

    def test_padding_dates_does_not_change_other_validation(self):
        """A row with padded dates is still rejected when another required cell is blank or an amount is invalid, and accepted when its key and amounts are also padded."""
        for name, kind in KINDS.items():
            for b in range(3):
                rows, expected = kind["sets"][b]
                with self.subTest(kind=name, fixture=b, case="padded everything is fine"):
                    self.reset()
                    padded = clean(rows)
                    for r in padded:
                        for idx in kind["date_cols"] + kind["amt_cols"] + [kind["key_idx"]]:
                            r[idx] = "  %s\t" % r[idx]
                    self.run_ingest(kind, padded)
                    self.assertEqual(self.snap(kind), self.exp(expected))
                for label, bad_row in self.rep_variants(kind, rows[0]):
                    with self.subTest(kind=name, fixture=b, case="padded date plus " + label):
                        self.reset()
                        broken = list(bad_row)
                        for idx in kind["date_cols"]:
                            if broken[idx] == rows[0][idx]:
                                broken[idx] = "  %s\t" % broken[idx]
                        with self.assertRaises(ValueError):
                            self.run_ingest(kind, [broken])
                        self.assertEqual(self.snap(kind), {})


if __name__ == "__main__":
    unittest.main()
