# tests/test_m5_dashboard.py
import csv
import json
import os
import re
import tempfile
import unittest

from misrecon import cli
from misrecon.dashboard import build_dashboard
from misrecon.ingest import init_db
from m5_fixture import make_input


def embedded(html):
    m = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
    return m.group(1)


class TestDashboard(unittest.TestCase):
    def test_every_embedded_figure_equals_the_summary_and_exceptions_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            inp = make_input(os.path.join(tmp, "in"))
            out = os.path.join(tmp, "out")
            self.assertEqual(cli.main(["--input", inp, "--output", out]), 0)
            html = open(os.path.join(out, "dashboard.html"), encoding="utf-8").read()
            with open(os.path.join(out, "mis_summary.json")) as fh:
                mis = json.load(fh)
            with open(os.path.join(out, "exceptions.csv"), newline="") as fh:
                exc = list(csv.DictReader(fh))
        data = json.loads(embedded(html))
        self.assertEqual(data["mis"], mis)
        self.assertEqual(data["months"], sorted(mis))
        self.assertEqual([{k: e[k] for k in ("source", "record_id", "exception_type", "note")}
                          for e in data["exceptions"]], exc)
        for e in data["exceptions"]:
            self.assertRegex(e["month"], r"^2026-\d\d$")

    def test_page_is_self_contained_and_never_uses_innerhtml(self):
        html = build_dashboard(init_db(":memory:"), {"2026-07": {}}, [])
        self.assertNotIn("innerHTML", html)
        self.assertNotRegex(html, r"https?://")
        self.assertNotRegex(html, r"<(?:script|link|img)[^>]*\s(?:src|href)=")

    def test_embedded_json_is_escaped(self):
        conn = init_db(":memory:")
        note = "</script><img src=x onerror=alert(1)> & more"
        html = build_dashboard(conn, {"2026-07": {"revenue": 1.0}}, [("tally", "X-1", "unmatched", note)])
        text = embedded(html)
        self.assertNotIn("<", text)
        self.assertNotIn(">", text)
        self.assertEqual(json.loads(text)["exceptions"][0]["note"], note)
        self.assertEqual(html.count("</script>"), 2)


if __name__ == "__main__":
    unittest.main()
