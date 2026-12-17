"""Schema creation and idempotent ingest of SAP, Tally, bank and opening-balance files."""
import csv
import datetime
import json
import math
import os
import re
import sqlite3
from decimal import Decimal, ROUND_HALF_UP

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS sap_invoices (
      document_no TEXT PRIMARY KEY, posting_date TEXT, doc_type TEXT, party_id TEXT,
      party_name TEXT, reference TEXT, net_amount REAL, gst_amount REAL,
      gross_amount REAL, due_date TEXT)""",
    """CREATE TABLE IF NOT EXISTS tally_vouchers (
      voucher_no TEXT PRIMARY KEY, voucher_date TEXT, voucher_type TEXT,
      party_ledger TEXT, narration TEXT, debit REAL, credit REAL)""",
    """CREATE TABLE IF NOT EXISTS bank_transactions (
      txn_id TEXT PRIMARY KEY, line_no INTEGER, txn_date TEXT, value_date TEXT,
      description TEXT, ref_no TEXT, debit REAL, credit REAL, balance REAL)""",
    """CREATE TABLE IF NOT EXISTS opening_balances (
      name TEXT PRIMARY KEY, amount REAL, as_of TEXT)""",
    # secondary indexes (look-ups and reporting; the matcher itself indexes in memory)
    "CREATE INDEX IF NOT EXISTS ix_sap_party_date ON sap_invoices(party_id, posting_date)",
    "CREATE INDEX IF NOT EXISTS ix_sap_reference ON sap_invoices(reference)",
    "CREATE INDEX IF NOT EXISTS ix_tally_date ON tally_vouchers(voucher_date)",
    "CREATE INDEX IF NOT EXISTS ix_tally_party ON tally_vouchers(party_ledger)",
    "CREATE INDEX IF NOT EXISTS ix_bank_date ON bank_transactions(txn_date)",
    "CREATE INDEX IF NOT EXISTS ix_bank_amounts ON bank_transactions(debit, credit)",
]

TALLY_OB = "tally_bank_ledger_opening_balance"
BANK_OB = "bank_statement_opening_balance"

_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}

_TALLY_MON = re.compile(r"([0-9]{1,2})-([A-Za-z]{3})-([0-9]{2})")
_ISO = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})")
_SAP = re.compile(r"([0-9]{2})\.([0-9]{2})\.([0-9]{4})")
_BANK = re.compile(r"([0-9]{2})/([0-9]{2})/([0-9]{4})")
_AMOUNT = re.compile(
    r"-?(?:[0-9]+"                         # no grouping
    r"|[0-9]{1,3}(?:,[0-9]{3})+"           # western grouping
    r"|[0-9]{1,2}(?:,[0-9]{2})*,[0-9]{3})"  # Indian grouping
    r"(?:\.[0-9]+)?")


def _make_iso(y, m, d, text):
    """Build an ISO date string, raising ValueError for impossible dates."""
    try:
        return datetime.date(y, m, d).isoformat()
    except ValueError:
        raise ValueError("invalid date: %r" % (text,))


def _match(rx, s):
    if not isinstance(s, str):
        raise ValueError("date must be a string: %r" % (s,))
    return rx.fullmatch(s)


def parse_tally_date(s):
    """Parse d-Mon-yy, dd-Mon-yy or YYYY-MM-DD into ISO."""
    m = _match(_TALLY_MON, s)
    if m:
        mon = _MONTHS.get(m.group(2).lower())
        if mon is None:
            raise ValueError("invalid month: %r" % (s,))
        return _make_iso(2000 + int(m.group(3)), mon, int(m.group(1)), s)
    m = _match(_ISO, s)
    if m:
        return _make_iso(int(m.group(1)), int(m.group(2)), int(m.group(3)), s)
    raise ValueError("invalid Tally date: %r" % (s,))


def parse_sap_date(s):
    """Parse dd.mm.yyyy into ISO."""
    m = _match(_SAP, s)
    if not m:
        raise ValueError("invalid SAP date: %r" % (s,))
    return _make_iso(int(m.group(3)), int(m.group(2)), int(m.group(1)), s)


def parse_bank_date(s):
    """Parse dd/mm/yyyy into ISO."""
    m = _match(_BANK, s)
    if not m:
        raise ValueError("invalid bank date: %r" % (s,))
    return _make_iso(int(m.group(3)), int(m.group(2)), int(m.group(1)), s)


def parse_amount(s):
    """Parse an amount with Indian/western/no grouping into a float rounded to 2 decimals."""
    if not isinstance(s, str):
        raise ValueError("amount must be a string: %r" % (s,))
    t = s.strip()
    if not _AMOUNT.fullmatch(t):
        raise ValueError("invalid amount: %r" % (s,))
    value = Decimal(t.replace(",", "")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return float(value) + 0.0  # + 0.0 turns -0.0 into 0.0


# ------------------------------------------------------------------ database
def init_db(path):
    """Open (or create) the SQLite database and ensure all tables exist."""
    conn = sqlite3.connect(path)
    for ddl in SCHEMA:
        conn.execute(ddl)
    conn.commit()
    return conn


# ------------------------------------------------------------------ CSV reading
# Each spec: (csv header, key, kind) where kind is one of
# text / req_text / opt_amt / req_amt / sap_date / tally_date / bank_date.
_SAP_SPEC = [
    ("Posting Date", "posting_date", "sap_date"),
    ("Document No", "document_no", "req_text"),
    ("Document Type", "doc_type", "text"),
    ("Customer/Vendor ID", "party_id", "text"),
    ("Customer/Vendor Name", "party_name", "text"),
    ("Reference", "reference", "text"),
    ("Net Amount", "net_amount", "req_amt"),
    ("GST Amount", "gst_amount", "req_amt"),
    ("Gross Amount", "gross_amount", "req_amt"),
    ("Due Date", "due_date", "sap_date"),
]
_TALLY_SPEC = [
    ("Date", "voucher_date", "tally_date"),
    ("Voucher Type", "voucher_type", "text"),
    ("Voucher No", "voucher_no", "req_text"),
    ("Party Ledger", "party_ledger", "text"),
    ("Narration", "narration", "text"),
    ("Debit", "debit", "opt_amt"),
    ("Credit", "credit", "opt_amt"),
]
_BANK_SPEC = [
    ("Txn Date", "txn_date", "bank_date"),
    ("Value Date", "value_date", "bank_date"),
    ("Description", "description", "text"),
    ("Ref / Cheque No", "ref_no", "text"),
    ("Debit", "debit", "opt_amt"),
    ("Credit", "credit", "opt_amt"),
    ("Balance", "balance", "req_amt"),
    ("Txn ID", "txn_id", "req_text"),
]

_DATE_PARSERS = {"sap_date": parse_sap_date, "tally_date": parse_tally_date,
                 "bank_date": parse_bank_date}

_SAP_COLS = ["document_no", "posting_date", "doc_type", "party_id", "party_name",
             "reference", "net_amount", "gst_amount", "gross_amount", "due_date"]
_TALLY_COLS = ["voucher_no", "voucher_date", "voucher_type", "party_ledger", "narration",
               "debit", "credit"]
_BANK_COLS = ["txn_id", "line_no", "txn_date", "value_date", "description", "ref_no",
              "debit", "credit", "balance"]


def _convert(cell, kind, label):
    """Convert one trimmed cell according to its kind."""
    if kind == "text":
        return cell
    if kind == "opt_amt":
        return parse_amount(cell) if cell else 0.0
    if not cell:
        raise ValueError("required column %r is blank" % label)
    if kind == "req_text":
        return cell
    if kind == "req_amt":
        return parse_amount(cell)
    return _DATE_PARSERS[kind](cell)


def _read_csv(path, spec, cols):
    """Read and validate a CSV file; return a list of value tuples in `cols` order."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        try:
            header = next(reader)
        except StopIteration:
            raise ValueError("%s: empty file, no header" % path)
        index = {}
        for i, h in enumerate(header):
            index.setdefault(h.strip(), i)
        missing = [h for h, _, _ in spec if h not in index]
        if missing:
            raise ValueError("%s: missing columns %s" % (path, missing))
        out = []
        for row in reader:
            if not row:  # blank line
                continue
            rec = {}
            for label, key, kind in spec:
                i = index[label]
                cell = row[i].strip() if i < len(row) else ""
                rec[key] = _convert(cell, kind, label)
            rec["line_no"] = len(out) + 1
            out.append(tuple(rec[c] for c in cols))
    return out


def _load_sap(path):
    return _read_csv(path, _SAP_SPEC, _SAP_COLS)


def _load_tally(path):
    return _read_csv(path, _TALLY_SPEC, _TALLY_COLS)


def _load_bank(path):
    return _read_csv(path, _BANK_SPEC, _BANK_COLS)


def _load_opening(path):
    """Read and validate opening_balances.json; return rows (name, amount, as_of)."""
    with open(path, encoding="utf-8-sig") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("opening balances root must be a JSON object")
    for key in ("as_of", TALLY_OB, BANK_OB):
        if key not in data:
            raise ValueError("missing key %r" % key)
    as_of = data["as_of"]
    m = _match(_ISO, as_of)
    if not m:
        raise ValueError("as_of must be YYYY-MM-DD: %r" % (as_of,))
    _make_iso(int(m.group(1)), int(m.group(2)), int(m.group(3)), as_of)
    rows = []
    for key in (TALLY_OB, BANK_OB):
        v = data[key]
        if isinstance(v, bool):
            raise ValueError("%s must be a number or amount string" % key)
        if isinstance(v, (int, float)):
            if not math.isfinite(v):
                raise ValueError("%s must be finite" % key)
            v = Decimal(repr(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            amount = float(v) + 0.0
        elif isinstance(v, str):
            amount = parse_amount(v)
        else:
            raise ValueError("%s must be a number or amount string" % key)
        rows.append((key, amount, as_of))
    return rows


# ------------------------------------------------------------------ writing
_UPSERTS = {
    "sap": "INSERT OR REPLACE INTO sap_invoices (%s) VALUES (%s)" % (
        ",".join(_SAP_COLS), ",".join("?" * len(_SAP_COLS))),
    "tally": "INSERT OR REPLACE INTO tally_vouchers (%s) VALUES (%s)" % (
        ",".join(_TALLY_COLS), ",".join("?" * len(_TALLY_COLS))),
    "bank": "INSERT OR REPLACE INTO bank_transactions (%s) VALUES (%s)" % (
        ",".join(_BANK_COLS), ",".join("?" * len(_BANK_COLS))),
    "ob": "INSERT OR REPLACE INTO opening_balances (name, amount, as_of) VALUES (?, ?, ?)",
}


def _write(conn, batches):
    """Upsert all (kind, rows) batches in one transaction; roll back everything on error."""
    try:
        for kind, rows in batches:
            conn.executemany(_UPSERTS[kind], rows)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def ingest_sap(conn, csv_path):
    """Upsert SAP invoices by Document No; return the number of data rows read."""
    rows = _load_sap(csv_path)
    _write(conn, [("sap", rows)])
    return len(rows)


def ingest_tally(conn, csv_path):
    """Upsert Tally vouchers by Voucher No; return the number of data rows read."""
    rows = _load_tally(csv_path)
    _write(conn, [("tally", rows)])
    return len(rows)


def ingest_bank(conn, csv_path):
    """Upsert bank transactions by Txn ID; return the number of data rows read."""
    rows = _load_bank(csv_path)
    _write(conn, [("bank", rows)])
    return len(rows)


def ingest_opening_balances(conn, json_path):
    """Upsert the two opening balance rows; return 2."""
    rows = _load_opening(json_path)
    _write(conn, [("ob", rows)])
    return len(rows)


def ingest_all(conn, folder):
    """Ingest all four input files from a folder, all-or-nothing."""
    sap = _load_sap(os.path.join(folder, "sap_invoices.csv"))
    tally = _load_tally(os.path.join(folder, "tally_vouchers.csv"))
    bank = _load_bank(os.path.join(folder, "bank_statement.csv"))
    ob = _load_opening(os.path.join(folder, "opening_balances.json"))
    _write(conn, [("sap", sap), ("tally", tally), ("bank", bank), ("ob", ob)])
    return {"sap": len(sap), "tally": len(tally), "bank": len(bank),
            "opening_balances": len(ob)}


# ------------------------------------------------------------------ bank balance check
def check_bank_balances(conn):
    """Return lines whose stored balance differs from previous balance + credit - debit."""
    row = conn.execute("SELECT amount FROM opening_balances WHERE name = ?", (BANK_OB,)).fetchone()
    prev = row[0] if row else None
    flagged = []
    cur = conn.execute("SELECT txn_id, debit, credit, balance FROM bank_transactions "
                       "ORDER BY line_no")
    for txn_id, debit, credit, balance in cur.fetchall():
        if prev is not None:
            expected = prev + credit - debit
            if abs(expected - balance) >= 0.005:
                flagged.append({"txn_id": txn_id, "expected_balance": round(expected, 2),
                                "actual_balance": balance})
        prev = balance
    return flagged
