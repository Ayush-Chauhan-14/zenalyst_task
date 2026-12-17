# tests/test_m2_followups.py
import unittest

from misrecon.ingest import init_db
from misrecon.parties import PartyResolver
from misrecon.refs import extract_references, parse_reference

INSERT_SQL = ("INSERT INTO sap_invoices (document_no, posting_date, doc_type, party_id, party_name, "
              "reference, net_amount, gst_amount, gross_amount, due_date) "
              "VALUES (?, '2026-07-01', 'Sales', ?, ?, '', 1, 0, 1, '2026-07-31')")


def resolver_for(names):
    conn = init_db(":memory:")
    for i, name in enumerate(names):
        conn.execute(INSERT_SQL, ("D%d" % i, "P%d" % i, name))
    conn.commit()
    return PartyResolver(conn), ["P%d" % i for i in range(len(names))]


class TestBracketedPvt(unittest.TestCase):
    NAMES = ["Vindhya Housing Pvt Ltd", "Orlenko Tiles Pvt Ltd", "Orlenko Tiles LLP",
             "Quentrix Paints Ltd"]

    def setUp(self):
        self.resolver, self.ids = resolver_for(self.NAMES)

    def test_bracketed_p_counts_as_pvt(self):
        """'(P)' and '( p )' in any case resolve to the 'Pvt' party, with the same confidence as 'Pvt'."""
        reference = self.resolver.resolve("Vindhya Housing Pvt Ltd", "tally")
        self.assertEqual(reference["party_id"], self.ids[0])
        for text in ["Vindhya Housing (P) Ltd", "VINDHYA HOUSING (p) LTD", "Vindhya Housing ( P ) Ltd",
                     "Vindhya Housing (P) Ltd."]:
            for source in ("tally", "bank"):
                payload = text if source == "tally" else "NEFT CR-KARB0700606-" + text
                with self.subTest(text=payload):
                    res = self.resolver.resolve(payload, source)
                    self.assertEqual(res["party_id"], self.ids[0])
                    self.assertIs(res["ambiguous"], False)
                    self.assertAlmostEqual(res["confidence"], reference["confidence"], places=9)

    def test_bracketed_p_does_not_pull_in_other_parties(self):
        """'(P) Ltd' on one name does not resolve a different head, and a changed name still changes the party."""
        res = self.resolver.resolve("Quentrix Paints (P) Ltd", "tally")
        self.assertEqual(res["party_id"], self.ids[3])
        res = self.resolver.resolve("Zandor Housing (P) Ltd", "tally")
        self.assertIsNone(res["party_id"])

    def test_suffix_still_separates_siblings(self):
        """'Orlenko Tiles (P) Ltd' goes to the Pvt Ltd party and 'Orlenko Tiles LLP' to the LLP party."""
        self.assertEqual(self.resolver.resolve("Orlenko Tiles (P) Ltd", "tally")["party_id"], self.ids[1])
        self.assertEqual(self.resolver.resolve("Orlenko Tiles LLP", "tally")["party_id"], self.ids[2])


class TestMonthYearTokens(unittest.TestCase):
    STEM = "NEFT DR-ICIC0002231-ORLENKO PROPERTIES RENT"

    def test_month_year_tokens_are_not_references(self):
        """JUL26, Aug-26, SEP2026, jun/26 and similar give no bank reference and no parsed reference."""
        for tok in ["JUL26", "jul26", "AUG-26", "Sep2026", "OCT/26", "NOV26", "DEC2026", "JAN26", "MAR26"]:
            with self.subTest(token=tok):
                self.assertEqual(extract_references("%s %s" % (self.STEM, tok), "bank"), [])
                self.assertIsNone(parse_reference(tok))

    def test_month_year_does_not_hide_or_replace_a_real_reference(self):
        """A real reference next to a month-year token is still found, and nothing else is returned."""
        for text in [self.STEM + " JUL26 VST-710", self.STEM + " VST-710 JUL26"]:
            with self.subTest(text=text):
                got = extract_references(text, "bank")
                self.assertEqual([r["key"] for r in got], ["VST710"])

    def test_similar_looking_real_references_are_kept(self):
        """A vendor code that is not a month (QZV710, MBN45) is still a bill reference."""
        for tok, key in [("QZV710", "QZV710"), ("MBN45", "MBN45"), ("MAYR12", "MAYR12")]:
            with self.subTest(token=tok):
                got = extract_references("%s %s" % (self.STEM, tok), "bank")
                self.assertEqual([r["key"] for r in got], [key])

    def test_month_year_token_does_not_stop_name_matching(self):
        """A bank NAME followed by JUL26 still resolves to its party."""
        resolver, ids = resolver_for(["Orlenko Properties Pvt Ltd", "Zandor Steel Ltd"])
        res = resolver.resolve("NEFT DR-ICIC0002231-ORLENKO PROPERTIES JUL26", "bank")
        self.assertEqual(res["party_id"], ids[0])


if __name__ == "__main__":
    unittest.main()
