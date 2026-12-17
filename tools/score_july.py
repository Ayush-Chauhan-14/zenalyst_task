#!/usr/bin/env python3
"""Score an output folder against the July answer key.

usage: python tools/score_july.py --output <folder> --key <folder> --input <folder> [--month 2026-07]
       python tools/score_july.py --selftest

Only this scorer may read the answer key. The input folder is used only to look up record dates."""
import argparse
import csv
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from misrecon.ingest import parse_bank_date, parse_sap_date, parse_tally_date  # noqa: E402

MAX_SHOWN = 25
MIS_FIGURES = ["revenue", "expenses", "net_cash_flow", "closing_bank_balance",
               "receivables_outstanding", "payables_outstanding", "top_5_vendors",
               "unreconciled_count", "unreconciled_amount"]


# ------------------------------------------------------------------ reading
def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def load_dates(input_dir):
    """Map (source, record id) -> ISO date for every input record."""
    dates = {}
    for fname, source, id_col, date_col, parse in (
            ("sap_invoices.csv", "sap", "Document No", "Posting Date", parse_sap_date),
            ("tally_vouchers.csv", "tally", "Voucher No", "Date", parse_tally_date),
            ("bank_statement.csv", "bank", "Txn ID", "Txn Date", parse_bank_date)):
        for row in read_csv(os.path.join(input_dir, fname)):
            dates[(source, row[id_col].strip())] = parse(row[date_col].strip())
    return dates


# ------------------------------------------------------------------ scope
def in_month(dates, month, source, rid):
    """True / False by date; None when the record is not in the input (treated as in scope)."""
    d = dates.get((source, rid))
    return None if d is None else d.startswith(month)


def link_in_scope(dates, month, row):
    """July scope: sap-tally by the voucher's date; tally-bank by the voucher's or the bank line's date."""
    ends = [(row["left_source"], row["left_id"]), (row["right_source"], row["right_id"])]
    flags = {s: in_month(dates, month, s, i) for s, i in ends}
    kinds = {s for s, _ in ends}
    if kinds == {"sap", "tally"}:
        picked = [flags["tally"]]
    elif kinds == {"tally", "bank"}:
        picked = [flags["tally"], flags["bank"]]
    else:
        picked = list(flags.values())
    return any(f is None or f for f in picked)


def link_pairs(rows, dates, month):
    """Unordered (left, right) pairs of in-scope, non-review links."""
    out = set()
    for r in rows:
        if r["match_type"].strip() == "review" or not link_in_scope(dates, month, r):
            continue
        out.add(frozenset([(r["left_source"], r["left_id"]), (r["right_source"], r["right_id"])]))
    return out


def exception_keys(rows, dates, month):
    out = set()
    for r in rows:
        flag = in_month(dates, month, r["source"], r["record_id"])
        if flag is None or flag:
            out.add((r["source"], r["record_id"], r["exception_type"]))
    return out


# ------------------------------------------------------------------ metrics
def f1_metrics(got, want):
    """Precision, recall, F1 of two sets, plus the false positives and misses."""
    hit = len(got & want)
    precision = hit / len(got) if got else (1.0 if not want else 0.0)
    recall = hit / len(want) if want else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1,
            "extra": sorted(got - want, key=repr), "missing": sorted(want - got, key=repr)}


def score_mis(got_all, want_all, month):
    """Per figure: (name, ok, got, want) for the month in the key."""
    got, want = got_all.get(month, {}), want_all.get(month, {})
    out = []
    for name in MIS_FIGURES:
        if name not in want:
            continue
        g, w = got.get(name), want[name]
        if name == "top_5_vendors":
            ok = isinstance(g, list) and [v.get("vendor") for v in g] == [v["vendor"] for v in w]
        else:
            ok = isinstance(g, (int, float)) and not isinstance(g, bool) and abs(g - w) <= 1.0
        out.append((name, ok, g, w))
    return out


def fmt_item(item):
    if isinstance(item, frozenset):
        return " <-> ".join("%s:%s" % p for p in sorted(item))
    return " | ".join(str(x) for x in item)


def report(link_res, exc_res, mis_res):
    lines = []
    for title, res in (("LINKS", link_res), ("EXCEPTIONS", exc_res)):
        lines.append("%s: precision %.4f  recall %.4f  F1 %.4f  (extra %d, missing %d)" % (
            title, res["precision"], res["recall"], res["f1"], len(res["extra"]), len(res["missing"])))
        for label in ("extra", "missing"):
            for item in res[label][:MAX_SHOWN]:
                lines.append("  %s: %s" % (label, fmt_item(item)))
            if len(res[label]) > MAX_SHOWN:
                lines.append("  ... %d more %s" % (len(res[label]) - MAX_SHOWN, label))
    right = sum(1 for _, ok, _, _ in mis_res if ok)
    lines.append("MIS: %d of %d figures within 1 rupee (top_5_vendors needs same names and order)"
                 % (right, len(mis_res)))
    shown = 0
    for name, ok, g, w in mis_res:
        if not ok and shown < MAX_SHOWN:
            lines.append("  mismatch %s: got %s, want %s" % (name, g, w))
            shown += 1
    return "\n".join(lines), (right / len(mis_res) if mis_res else 1.0)


def score(output_dir, key_dir, input_dir, month):
    dates = load_dates(input_dir)
    link_res = f1_metrics(link_pairs(read_csv(os.path.join(output_dir, "matches.csv")), dates, month),
                          link_pairs(read_csv(os.path.join(key_dir, "matches.csv")), dates, month))
    exc_res = f1_metrics(exception_keys(read_csv(os.path.join(output_dir, "exceptions.csv")), dates, month),
                         exception_keys(read_csv(os.path.join(key_dir, "exceptions.csv")), dates, month))
    with open(os.path.join(output_dir, "mis_summary.json"), encoding="utf-8") as fh:
        got = json.load(fh)
    with open(os.path.join(key_dir, "mis_summary.json"), encoding="utf-8") as fh:
        want = json.load(fh)
    return link_res, exc_res, score_mis(got, want, month)


# ------------------------------------------------------------------ self-tests (made-up data)
def _link(l, r, mtype="exact"):
    return {"left_source": l[0], "left_id": l[1], "right_source": r[0], "right_id": r[1],
            "match_type": mtype}


class SelfTests(unittest.TestCase):
    DATES = {("sap", "S1"): "2026-06-10", ("sap", "S2"): "2026-07-02", ("tally", "T1"): "2026-07-03",
             ("tally", "T2"): "2026-07-04", ("tally", "T3"): "2026-08-01", ("bank", "B1"): "2026-07-04",
             ("bank", "B2"): "2026-07-05", ("bank", "B3"): "2026-08-02"}
    KEY = [_link(("sap", "S1"), ("tally", "T1")), _link(("sap", "S2"), ("tally", "T2")),
           _link(("tally", "T1"), ("bank", "B1")), _link(("tally", "T2"), ("bank", "B2"))]

    def pairs(self, rows):
        return link_pairs(rows, self.DATES, "2026-07")

    def test_perfect_output_scores_one(self):
        flipped = [_link((r["right_source"], r["right_id"]), (r["left_source"], r["left_id"]))
                   for r in self.KEY]
        res = f1_metrics(self.pairs(flipped), self.pairs(self.KEY))
        self.assertEqual((res["precision"], res["recall"], res["f1"]), (1.0, 1.0, 1.0))
        exc = {("bank", "B1", "unmatched")}
        self.assertEqual(f1_metrics(exc, exc)["f1"], 1.0)
        mis = {"2026-07": {"revenue": 10.0, "top_5_vendors": [{"vendor": "A", "net_amount": 1}]}}
        got = {"2026-07": {"revenue": 10.5, "top_5_vendors": [{"vendor": "A", "net_amount": 2}]}}
        self.assertTrue(all(ok for _, ok, _, _ in score_mis(got, mis, "2026-07")))

    def test_a_wrong_link_lowers_precision(self):
        wrong = self.KEY + [_link(("sap", "S2"), ("tally", "T1"))]
        res = f1_metrics(self.pairs(wrong), self.pairs(self.KEY))
        self.assertAlmostEqual(res["precision"], 4 / 5)
        self.assertEqual(res["recall"], 1.0)
        self.assertLess(res["f1"], 1.0)
        self.assertEqual(len(res["extra"]), 1)

    def test_review_links_are_excluded(self):
        with_review = self.KEY + [_link(("sap", "S2"), ("tally", "T1"), "review")]
        self.assertEqual(self.pairs(with_review), self.pairs(self.KEY))
        only_review = [dict(r, match_type="review") for r in self.KEY]
        self.assertEqual(self.pairs(only_review), set())

    def test_scope_is_july_by_voucher_or_bank_date(self):
        out_of_scope = [_link(("sap", "S1"), ("tally", "T3")), _link(("tally", "T3"), ("bank", "B3"))]
        self.assertEqual(self.pairs(out_of_scope), set())
        self.assertEqual(len(self.pairs([_link(("tally", "T3"), ("bank", "B1"))])), 1)

    def test_mis_tolerance_and_vendor_order(self):
        want = {"2026-07": {"revenue": 100.0, "top_5_vendors": [{"vendor": "A"}, {"vendor": "B"}]}}
        got = {"2026-07": {"revenue": 101.5, "top_5_vendors": [{"vendor": "B"}, {"vendor": "A"}]}}
        self.assertEqual([ok for _, ok, _, _ in score_mis(got, want, "2026-07")], [False, False])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Score an output folder against the July answer key")
    parser.add_argument("--output", help="folder with matches.csv, exceptions.csv, mis_summary.json")
    parser.add_argument("--key", help="answer key folder")
    parser.add_argument("--input", help="input folder (record dates only)")
    parser.add_argument("--month", default="2026-07")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.selftest:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(SelfTests)
        return 0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1
    if not (args.output and args.key and args.input):
        parser.error("--output, --key and --input are required")
    link_res, exc_res, mis_res = score(args.output, args.key, args.input, args.month)
    text, _ = report(link_res, exc_res, mis_res)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
