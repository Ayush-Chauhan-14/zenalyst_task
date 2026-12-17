# tests/test_m2_refs.py
import random
import unittest

from misrecon.refs import extract_references, parse_reference

KEYS = {"raw", "kind", "prefix", "number", "period", "key", "base_key"}
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
CONSONANTS = "BCDFGHJKLMNPQRSTVWXZ"   # no vowels: invented vendor codes never spell a real word
BANNED_PREFIXES = {"TDS", "GST", "CGST", "SGST", "IGST", "TCS", "HSN", "CHQ", "LLP", "LTD", "PVT",
                   "CIN", "UTR", "EMI", "RMC", "CSF", "RWA", "NFT", "RTGS", "TRRN", "ITNS"}
PERIOD_TEXTS = ["26-27", "06-27", "62-27", "25-26", "24-25", "27-28"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

INVOICE_FORMS = ["INV-{n}", "Inv {n}", "inv{n}", "Invoice {n}", "INV/{n}", "INV.{n}", "INV_{n}",
                 "invoice-{n}", "INVOICE/{n}", "Invoice no {n}", "INV NO {n}", "iNv {n}", "Inv. {n}"]
BILL_FORMS_PERIOD = ["{P}/{N}/{R}", "{P}-{N}-{R}", "{p}/{N}/{R}", "{P} {N} {R}", "{P}_{N}_{R}",
                     "{P}.{N}.{R}", "{P}{N}/{R}", "{t}/{N}/{R}"]
BILL_FORMS_PLAIN = ["{P}-{N}", "{P} {N}", "{P}/{N}", "{p}-{N}", "{P}{N}", "{P}_{N}", "{P}.{N}", "{t} {N}"]


def strip_raw(d):
    return {k: v for k, v in d.items() if k != "raw"}


def expect_invoice(number):
    return {"kind": "invoice", "prefix": "", "number": number, "period": None,
            "key": number, "base_key": number}


def expect_bill(prefix, number, period=None):
    p = prefix.upper()
    return {"kind": "bill", "prefix": p, "number": number, "period": period,
            "key": p + number + (period or ""), "base_key": p + number}


def period_digits(text):
    return text.replace("-", "")


def gen_prefixes(rng, count):
    """Invented vendor prefixes of 2 to 5 letters; never the generic INV/INVOICE and never a cue-like word."""
    out = []
    while len(out) < count:
        length = 2 + len(out) % 4
        p = "".join(rng.choice(CONSONANTS) for _ in range(length))
        if p in BANNED_PREFIXES or p in out:
            continue
        out.append(p)
    return out


def gen_numbers(rng, count):
    """Numbers of 1 to 5 digits; some have leading zeros (zeros must be kept)."""
    out = []
    while len(out) < count:
        n = "".join(rng.choice("0123456789") for _ in range(1 + len(out) % 5))
        if len(n) >= 3 and len(out) % 4 == 3:
            n = "0" + n[1:]
        if n == "0":
            n = "9"
        out.append(n)
    return out


def gen_triples(seed, count):
    rng = random.Random(seed)
    prefixes = gen_prefixes(rng, count)
    numbers = gen_numbers(rng, count)
    return [(prefixes[i], numbers[i], PERIOD_TEXTS[i % len(PERIOD_TEXTS)]) for i in range(count)]


def bump_digit(number):
    """Same length, last digit changed."""
    return number[:-1] + str((int(number[-1]) + 1) % 10)


def bump_prefix(prefix):
    """Same length, first letter changed to a different consonant (still an invented vendor code)."""
    i = CONSONANTS.index(prefix[0])
    for step in range(1, len(CONSONANTS)):
        out = CONSONANTS[(i + step) % len(CONSONANTS)] + prefix[1:]
        if out not in BANNED_PREFIXES:
            return out


def all_forms_period(P, N, R):
    return [f.format(P=P, p=P.lower(), t=P.title(), N=N, R=R) for f in BILL_FORMS_PERIOD]


def all_forms_plain(P, N):
    return [f.format(P=P, p=P.lower(), t=P.title(), N=N) for f in BILL_FORMS_PLAIN]


# --------------------------------------------------------------------------- parse_reference
class TestParseInvoice(unittest.TestCase):
    def test_invoice_written_many_ways(self):
        """Every INV/Inv/Invoice spelling and separator gives kind invoice with the digits as written and the generic prefix dropped."""
        numbers = gen_numbers(random.Random(11), 40)
        for n in numbers:
            for form in INVOICE_FORMS:
                token = form.format(n=n)
                with self.subTest(token=token):
                    ref = parse_reference(token)
                    self.assertIsInstance(ref, dict)
                    self.assertEqual(set(ref), KEYS)
                    self.assertEqual(ref["raw"], token)
                    self.assertEqual(strip_raw(ref), expect_invoice(n))

    def test_spec_examples(self):
        """The spelled-out examples INV-2111, Inv 2111, inv2111, Invoice 2111, INV/2111 all give key 2111."""
        for token in ["INV-2111", "Inv 2111", "inv2111", "Invoice 2111", "INV/2111"]:
            with self.subTest(token=token):
                self.assertEqual(strip_raw(parse_reference(token)), expect_invoice("2111"))

    def test_leading_zeros_are_kept(self):
        """The digits are kept as written: no stripping of zeros."""
        for n in ["0045", "007", "00012", "01", "0900"]:
            with self.subTest(number=n):
                ref = parse_reference("INV-" + n)
                self.assertEqual(ref["number"], n)
                self.assertEqual(ref["key"], n)
                self.assertEqual(ref["base_key"], n)
        self.assertNotEqual(parse_reference("INV-0045")["key"], parse_reference("INV-45")["key"])

    def test_same_invoice_in_different_forms_gives_equal_dicts_except_raw(self):
        """The same invoice number written in every form gives equal dicts apart from raw."""
        for n in gen_numbers(random.Random(12), 20):
            with self.subTest(number=n):
                dicts = [parse_reference(f.format(n=n)) for f in INVOICE_FORMS]
                for d in dicts[1:]:
                    self.assertEqual(strip_raw(d), strip_raw(dicts[0]))
                self.assertEqual(len({d["raw"] for d in dicts}), len(INVOICE_FORMS))

    def test_different_invoice_number_gives_different_key(self):
        """Changing the number changes number, key and base_key to the changed value."""
        for n in gen_numbers(random.Random(13), 40):
            with self.subTest(number=n):
                other = bump_digit(n)
                a, b = parse_reference("INV-" + n), parse_reference("INV-" + other)
                self.assertNotEqual(a["key"], b["key"])
                self.assertEqual(b["key"], other)
                self.assertEqual(b["number"], other)
                self.assertEqual(b["base_key"], other)


class TestParseBill(unittest.TestCase):
    def test_bill_with_period_written_many_ways(self):
        """Prefix, number and period are split correctly for every separator and case; the period keeps only its digits."""
        for P, N, R in gen_triples(21, 60):
            for token in all_forms_period(P, N, R):
                with self.subTest(token=token):
                    ref = parse_reference(token)
                    self.assertIsInstance(ref, dict)
                    self.assertEqual(set(ref), KEYS)
                    self.assertEqual(ref["raw"], token)
                    self.assertEqual(strip_raw(ref), expect_bill(P, N, period_digits(R)))

    def test_bill_without_period_written_many_ways(self):
        """A bill token with no period part has period None and key equal to base_key."""
        for P, N, _ in gen_triples(22, 60):
            for token in all_forms_plain(P, N):
                with self.subTest(token=token):
                    ref = parse_reference(token)
                    self.assertEqual(ref["raw"], token)
                    self.assertEqual(strip_raw(ref), expect_bill(P, N, None))
                    self.assertIsNone(ref["period"])
                    self.assertEqual(ref["key"], ref["base_key"])

    def test_spec_examples(self):
        """SBC/887/26-27, sbc-887 and SBC 887 give the documented dicts."""
        self.assertEqual(strip_raw(parse_reference("SBC/887/26-27")),
                         {"kind": "bill", "prefix": "SBC", "number": "887", "period": "2627",
                          "key": "SBC8872627", "base_key": "SBC887"})
        for token in ["sbc-887", "SBC 887"]:
            self.assertEqual(strip_raw(parse_reference(token)),
                             {"kind": "bill", "prefix": "SBC", "number": "887", "period": None,
                              "key": "SBC887", "base_key": "SBC887"})
        self.assertEqual(parse_reference("VST/710/26-27")["key"], "VST7102627")

    def test_same_bill_in_different_forms_gives_equal_dicts_except_raw(self):
        """The same bill written with different separators and case gives equal dicts apart from raw."""
        for P, N, R in gen_triples(23, 40):
            with self.subTest(prefix=P, number=N, period=R):
                dicts = [parse_reference(t) for t in all_forms_period(P, N, R)]
                for d in dicts[1:]:
                    self.assertEqual(strip_raw(d), strip_raw(dicts[0]))
                plain = [parse_reference(t) for t in all_forms_plain(P, N)]
                for d in plain[1:]:
                    self.assertEqual(strip_raw(d), strip_raw(plain[0]))
                self.assertNotEqual(strip_raw(dicts[0]), strip_raw(plain[0]))

    def test_leading_zeros_in_bill_number_are_kept(self):
        """Zeros in a bill number are not stripped."""
        ref = parse_reference("SBC/0887/26-27")
        self.assertEqual(ref["number"], "0887")
        self.assertEqual(ref["key"], "SBC08872627")
        self.assertEqual(ref["base_key"], "SBC0887")
        self.assertNotEqual(parse_reference("SBC-0887")["key"], parse_reference("SBC-887")["key"])

    def test_different_number_changes_key(self):
        """A different number gives a different key and base_key, with prefix and period unchanged."""
        for P, N, R in gen_triples(24, 50):
            with self.subTest(prefix=P, number=N):
                a = parse_reference("%s/%s/%s" % (P, N, R))
                b = parse_reference("%s/%s/%s" % (P, bump_digit(N), R))
                self.assertNotEqual(a["key"], b["key"])
                self.assertNotEqual(a["base_key"], b["base_key"])
                self.assertEqual(a["prefix"], b["prefix"])
                self.assertEqual(a["period"], b["period"])
                self.assertEqual(b["key"], P + bump_digit(N) + period_digits(R))

    def test_different_prefix_changes_key_but_not_number(self):
        """The same number under two vendor prefixes gives different keys but the same number."""
        for P, N, R in gen_triples(25, 50):
            P2 = bump_prefix(P)
            with self.subTest(prefix=P, other=P2, number=N):
                a = parse_reference("%s-%s" % (P, N))
                b = parse_reference("%s-%s" % (P2, N))
                self.assertEqual(a["number"], b["number"])
                self.assertNotEqual(a["key"], b["key"])
                self.assertNotEqual(a["base_key"], b["base_key"])
                self.assertEqual(b["prefix"], P2)
                a2 = parse_reference("%s/%s/%s" % (P, N, R))
                b2 = parse_reference("%s/%s/%s" % (P2, N, R))
                self.assertNotEqual(a2["key"], b2["key"])

    def test_period_typo_keeps_base_key_but_changes_key(self):
        """A typo in only the period gives the same base_key but a different key."""
        pairs = [("26-27", "06-27"), ("26-27", "62-27"), ("25-26", "05-26"), ("24-25", "24-26")]
        for P, N, _ in gen_triples(26, 40):
            for good, typo in pairs:
                with self.subTest(prefix=P, number=N, good=good, typo=typo):
                    a = parse_reference("%s/%s/%s" % (P, N, good))
                    b = parse_reference("%s/%s/%s" % (P, N, typo))
                    self.assertEqual(a["base_key"], b["base_key"])
                    self.assertNotEqual(a["key"], b["key"])
                    self.assertEqual(b["key"], P + N + period_digits(typo))
                    self.assertEqual(b["period"], period_digits(typo))

    def test_period_present_versus_absent(self):
        """The same bill with and without a period shares base_key but not key."""
        for P, N, R in gen_triples(27, 40):
            with self.subTest(prefix=P, number=N):
                a = parse_reference("%s/%s/%s" % (P, N, R))
                b = parse_reference("%s/%s" % (P, N))
                self.assertEqual(a["base_key"], b["base_key"])
                self.assertNotEqual(a["key"], b["key"])
                self.assertIsNone(b["period"])
                self.assertEqual(a["period"], period_digits(R))

    def test_invoice_and_bill_with_same_number_differ(self):
        """INV-887 is an invoice with key 887; SBC-887 is a bill with key SBC887."""
        inv = parse_reference("INV-887")
        bill = parse_reference("SBC-887")
        self.assertEqual((inv["kind"], inv["key"]), ("invoice", "887"))
        self.assertEqual((bill["kind"], bill["key"]), ("bill", "SBC887"))
        self.assertEqual(inv["number"], bill["number"])


class TestParseTokenEdges(unittest.TestCase):
    def test_trailing_comma_and_full_stop_are_not_part_of_the_token(self):
        """A trailing comma or full stop gives the same dict as without it, and raw excludes it."""
        tokens = []
        for P, N, R in gen_triples(31, 15):
            tokens.append("%s/%s/%s" % (P, N, R))
            tokens.append("%s-%s" % (P, N))
        tokens += ["VST/710/26-27", "INV-2111", "Inv 2111", "Invoice 45"]
        for token in tokens:
            for tail in (",", "."):
                with self.subTest(token=token, tail=tail):
                    plain = parse_reference(token)
                    punct = parse_reference(token + tail)
                    self.assertEqual(punct, plain)
                    self.assertEqual(punct["raw"], token)

    def test_spec_example_with_trailing_comma(self):
        """VST/710/26-27, parses like VST/710/26-27."""
        ref = parse_reference("VST/710/26-27,")
        self.assertEqual(ref["raw"], "VST/710/26-27")
        self.assertEqual(strip_raw(ref), expect_bill("VST", "710", "2627"))

    def test_surrounding_spaces_are_not_part_of_raw(self):
        """Leading and trailing spaces are ignored and left out of raw."""
        for token in ["INV-2111", "SBC/887/26-27", "vst-710", "Invoice 45"]:
            with self.subTest(token=token):
                self.assertEqual(parse_reference("   " + token + "  "), parse_reference(token))
                self.assertEqual(parse_reference("   " + token + "  ")["raw"], token)

    def test_non_references_return_none(self):
        """Empty text, whitespace, bare words, dates and generic words without a number are not references."""
        for text in ["", " ", "   ", "\t", "\n", " \t \n", "RA", "ra", "bill", "Bill", "abc", "ABC",
                     "2026-07-04", "2025-12-31", "1999-01-15", "INV", "Invoice", "inv-", "SBC-",
                     "payment", "hello", "TDS", "no", "Recd"]:
            with self.subTest(text=text):
                self.assertIsNone(parse_reference(text))

    def test_near_misses_of_real_references_return_none(self):
        """Mutation: removing the number from a real reference makes it a non-reference."""
        for P, N, R in gen_triples(32, 25):
            with self.subTest(prefix=P):
                self.assertIsNotNone(parse_reference("%s-%s" % (P, N)))
                self.assertIsNone(parse_reference(P))
                self.assertIsNone(parse_reference(P + "-"))
                self.assertIsNone(parse_reference(P.lower()))

    def test_none_input_raises_value_error(self):
        """None is invalid input and raises ValueError."""
        with self.assertRaises(ValueError):
            parse_reference(None)

    def test_stub_proof_returns_distinct_dicts_for_distinct_tokens(self):
        """Distinct references give distinct keys, so a constant-returning function fails."""
        keys = set()
        for P, N, R in gen_triples(33, 60):
            keys.add(parse_reference("%s/%s/%s" % (P, N, R))["key"])
        self.assertGreaterEqual(len(keys), 55)


# --------------------------------------------------------------------------- extract_references
NARR_PARTIES = ["Kelvora Steel Pvt Ltd", "Tavrik Hardware Stores", "Zephran Paints & Coatings Pvt Ltd",
                "Mirelo Testing Laboratories", "Holmveld Ready Mix Concrete Ltd",
                "Sri Hasparo Cements Pvt Ltd", "Brivano Plastics LLP", "Tolmack Steel and Tubes Ltd",
                "Quillen Textiles Equipment LLP", "Yarnell Educational Society"]
TRICKY_PARTIES = ["Inventive Foods", "Investo Traders Pvt Ltd", "Invicta Steels Ltd", "Billimoria & Sons",
                  "Billing Solutions Ltd", "Invoicing Hub Pvt Ltd", "Bills Hub LLP", "Inventory Mart"]
INV_CUES = ["Inv", "INV", "inv", "Invoice", "INVOICE", "invoice"]
INV_TEMPLATES = [
    "Recd from {p} against {c} {n}, TDS deducted",
    "Recd from {p} against {c} {n} (part payment), TDS deducted",
    "Recd from {p} against {c} {n}.",
    "Recd from {p} against {c} {n}",
]
BILL_CUES = ["bill no", "Bill No", "BILL NO", "bill", "Bill", "BILL"]
BILL_TEMPLATES = [
    "Being payment to {p} against {c} {t}",
    "Being payment to {p} against {c} {t}, TDS deducted",
    "Being payment to {p} against {c} {t}.",
    "Being payment to {p} against {c} {t} (part payment), TDS deducted",
]
NEG_TEMPLATES = [
    "Recd from {p} towards RA bill, TDS deducted",
    "Recd from {p}",
    "Being payment to {p}",
    "Being payment to {p} vide chq no {chq}",
    "Being payment to {p} against bill no",
    "Recd from {p} against Inv",
    "Recd from {p} against Inv for services rendered",
    "Being payment to {p} against bill, TDS deducted",
]
BANK_NAMES = ["TAVRIK HARDWARE STO", "ZORVANE STEEL PRIVATE", "KELVORA CEMENTS AND",
              "MIRELO TESTING LABORA", "SUNVERO CEMENT PRIVATE", "XYLBERT DEVELOPERS PVT",
              "NILVERA TEXTILES", "ZEPHRAN PAINTS AND"]
BANK_SHAPES = ["NEFT CR", "RTGS CR", "NEFT DR", "RTGS DR"]
BANK_CODES = ["KARB0700606", "UBIN0553212", "SBXY0004417", "PNBZ0123456", "HDXC0987654", "ICIX0001122"]


TAIL_FIXTURES = [("QZV", "710", "874", "2140", "26-27"), ("DRKL", "812", "907", "2275", "25-26"),
                 ("MBN", "45", "123", "60", "27-28"), ("WXT", "612", "619", "2201", "06-27"),
                 ("HFGS", "863", "865", "77", "24-25"), ("JKP", "820", "824", "5", "62-27"),
                 ("PNC", "071", "079", "083", "26-27")]
TAIL_NAMES = ["TAVRIK HARDWARE STORES", "KELVORA CEMENTS SUPPLI", "NILVERA TEXTILES", "BRIVANO PLASTICS LLP",
              "MIRELO TESTING LABORA", "ZEPHRAN PAINTS AND", "XYLBERT DEVELOPERS PVT",
              "SUNVERO CEMENT PRIVATE", "ORSINO GLASS AND ALUM", "KESTRIN OWNERS"]
STRUCTURED_SHAPES = [("NEFT CR", "KARB0700606"), ("RTGS DR", "UBIN0553212"), ("CHQ PAID", "000341"),
                     ("CLG CR", "7712"), ("NEFT DR", "SBXY0004417"), ("RTGS CR", "ICIX0001122")]
NON_STRUCTURED = ["SWEEP FD INT CR JUL26 A/C 50300099187", "ECS DR-HOME LOAN 84471203",
                  "RTGS CHGS INCL GST 12345678", "EPFO ECR PMT TRRN5161546154", "GST PMT CPIN 260712345678",
                  "BULK SAL UPLOAD JUL26 ZENBANK", "SMS ALERT CHGS JUL26",
                  "TAX PMT CBDT ITNS281 CIN9586298082", "ECS DR-VEHICLE LOAN 5512",
                  "ECS RTN CHGS INCL GST 04JUL26", "Recd from Acme Traders against Inv 2111"]
FRAGMENTS = ["/26-27", "2/26-27", "/859/26-27", "-27", "/", "7/26-27"]


def _inv(n):
    return expect_invoice(n)


def _bill(prefix, number, period_text=None):
    return expect_bill(prefix, number, period_digits(period_text) if period_text else None)


# name -> builder(P, a, b, c, R) -> (tail text, expected references without raw)
TAIL_SHAPES = {
    "hyphen": lambda P, a, b, c, R: ("%s-%s" % (P, a), [_bill(P, a)]),
    "slash_with_period": lambda P, a, b, c, R: ("%s/%s/%s" % (P, a, R), [_bill(P, a, R)]),
    "glued": lambda P, a, b, c, R: ("%s%s" % (P, a), [_bill(P, a)]),
    "invoice_glued": lambda P, a, b, c, R: ("INV%s" % a, [_inv(a)]),
    "invoice_slash": lambda P, a, b, c, R: ("INV/%s" % a, [_inv(a)]),
    "two_spaced_invoices": lambda P, a, b, c, R: ("INV %s INV %s" % (a, b), [_inv(a), _inv(b)]),
    "three_invoices_mixed": lambda P, a, b, c, R: ("INV%s INV-%s INV-%s" % (a, b, c),
                                                   [_inv(a), _inv(b), _inv(c)]),
    "slash_then_hyphen": lambda P, a, b, c, R: ("%s/%s/%s %s-%s" % (P, a, R, P, b),
                                                [_bill(P, a, R), _bill(P, b)]),
    "hyphen_then_slash": lambda P, a, b, c, R: ("%s-%s %s/%s/%s" % (P, a, P, b, R),
                                                [_bill(P, a), _bill(P, b, R)]),
    "glued_then_slash": lambda P, a, b, c, R: ("%s%s %s/%s/%s" % (P, a, P, b, R),
                                               [_bill(P, a), _bill(P, b, R)]),
    "slash_then_bare": lambda P, a, b, c, R: ("%s/%s/%s %s" % (P, a, R, b), [_bill(P, a, R), _bill(P, b)]),
    "invoice_then_bare": lambda P, a, b, c, R: ("INV %s %s" % (a, b), [_inv(a), _inv(b)]),
    "bare_then_invoice": lambda P, a, b, c, R: ("%s INV%s" % (a, b), [_inv(a), _inv(b)]),
    "invoice_hyphen_then_bare": lambda P, a, b, c, R: ("INV-%s %s" % (a, b), [_inv(a), _inv(b)]),
    "invoice_part": lambda P, a, b, c, R: ("INV-%s PART" % a, [_inv(a)]),
    "bare_part": lambda P, a, b, c, R: ("%s PART" % a, [_inv(a)]),
    "fragment_then_glued": lambda P, a, b, c, R: ("-27 %s%s" % (P, a), [_bill(P, a)]),
    "invoice_then_fragment": lambda P, a, b, c, R: ("INV-%s /26-27" % a, [_inv(a)]),
    "fragment_then_invoice": lambda P, a, b, c, R: ("/859/26-27 INV-%s" % a, [_inv(a)]),
    "bill_then_two_bare": lambda P, a, b, c, R: ("%s-%s %s %s" % (P, a, b, c),
                                                 [_bill(P, a), _bill(P, b), _bill(P, c)]),
    "repeated_invoice_once": lambda P, a, b, c, R: ("INV-%s INV%s" % (a, a), [_inv(a)]),
    "repeated_bill_once": lambda P, a, b, c, R: ("%s-%s %s%s" % (P, a, P, a), [_bill(P, a)]),
    "invoice_then_same_bare_once": lambda P, a, b, c, R: ("INV %s %s" % (a, a), [_inv(a)]),
    "same_base_two_periods": lambda P, a, b, c, R: ("%s/%s/26-27 %s/%s/06-27" % (P, a, P, a),
                                                    [_bill(P, a, "26-27"), _bill(P, a, "06-27")]),
}


def structured(i, name, tail=""):
    shape, code = STRUCTURED_SHAPES[i % len(STRUCTURED_SHAPES)]
    return "%s-%s-%s%s" % (shape, code, name, (" " + tail) if tail else "")


def raw_checks(case, ref, text):
    case.assertEqual(set(ref), KEYS)
    case.assertEqual(ref["raw"], ref["raw"].strip())
    case.assertTrue(ref["raw"])
    case.assertNotIn(ref["raw"][-1], ",.;)(")
    case.assertIn(ref["raw"], text)


def extract_ok(case, text, source, expected):
    got = extract_references(text, source)
    case.assertIsInstance(got, list)
    case.assertEqual([strip_raw(r) for r in got], expected)
    for ref in got:
        raw_checks(case, ref, text)
    return got


class TestExtractInputs(unittest.TestCase):
    def test_empty_and_whitespace_text_gives_empty_list(self):
        """Empty and whitespace-only text (spaces, tabs, newlines) returns [] for both sources, not an error."""
        for source in ("narration", "bank"):
            for text in ["", " ", "   ", "\t", "\n", " \t \n", "\r\n"]:
                with self.subTest(source=source, text=text):
                    self.assertEqual(extract_references(text, source), [])

    def test_none_text_raises_value_error_for_both_sources(self):
        """None text raises ValueError for narration and for bank."""
        for source in ("narration", "bank"):
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    extract_references(None, source)

    def test_unknown_source_raises_value_error(self):
        """Any source other than narration or bank raises ValueError, whatever the text."""
        for source in ("tally", "sap", "email", "", None, "narrations", "banks"):
            for text in ("Recd from X against Inv 2111", "", "NEFT CR-KARB0700606-X VST-710"):
                with self.subTest(source=source, text=text):
                    with self.assertRaises(ValueError):
                        extract_references(text, source)

    def test_failed_call_does_not_break_later_calls(self):
        """After a ValueError the function still returns correct results."""
        with self.assertRaises(ValueError):
            extract_references(None, "narration")
        with self.assertRaises(ValueError):
            extract_references("x", "tally")
        extract_ok(self, "Recd from Acme against Inv 2111, TDS deducted", "narration", [expect_invoice("2111")])


class TestExtractNarrationInvoice(unittest.TestCase):
    def test_invoice_after_each_cue_and_template(self):
        """A number after Inv/Invoice (any case) is returned as an invoice reference in every sentence shape."""
        rng = random.Random(41)
        numbers = gen_numbers(rng, 120)
        for i in range(120):
            party = NARR_PARTIES[i % len(NARR_PARTIES)]
            cue = INV_CUES[i % len(INV_CUES)]
            template = INV_TEMPLATES[(i // 6) % len(INV_TEMPLATES)]
            n = numbers[i]
            text = template.format(p=party, c=cue, n=n)
            with self.subTest(text=text):
                got = extract_ok(self, text, "narration", [expect_invoice(n)])
                self.assertIn(n, got[0]["raw"])

    def test_spec_sentences(self):
        """The two real narration shapes give invoice 2111."""
        for text in ["Recd from Acme Traders Pvt Ltd against Inv 2111, TDS deducted",
                     "Recd from Acme Traders Pvt Ltd against Inv 2111 (part payment), TDS deducted"]:
            extract_ok(self, text, "narration", [expect_invoice("2111")])

    def test_changing_the_number_changes_the_result(self):
        """Mutation: changing the number in the sentence changes key and number accordingly."""
        for i, n in enumerate(gen_numbers(random.Random(42), 40)):
            party = NARR_PARTIES[i % len(NARR_PARTIES)]
            other = bump_digit(n)
            a = extract_references(INV_TEMPLATES[0].format(p=party, c="Inv", n=n), "narration")
            b = extract_references(INV_TEMPLATES[0].format(p=party, c="Inv", n=other), "narration")
            with self.subTest(number=n):
                self.assertEqual(a[0]["key"], n)
                self.assertEqual(b[0]["key"], other)
                self.assertNotEqual(a[0]["key"], b[0]["key"])

    def test_changing_the_cue_removes_the_reference(self):
        """Mutation: replacing the cue word by a non-cue word gives no reference."""
        for i, n in enumerate(gen_numbers(random.Random(43), 30)):
            party = NARR_PARTIES[i % len(NARR_PARTIES)]
            for word in ["Ref", "Rcv", "Ivn", "Invoicing", "Inventory", "Billing", "Doc"]:
                text = INV_TEMPLATES[i % 4].format(p=party, c=word, n=n)
                with self.subTest(text=text):
                    self.assertEqual(extract_references(text, "narration"), [])

    def test_party_names_containing_inv_or_bill_do_not_create_references(self):
        """A party name that merely contains inv/bill/invoice letters gives exactly the one real reference, or none."""
        for i, party in enumerate(TRICKY_PARTIES * 3):
            n = str(2111 + 7 * i)
            with self.subTest(party=party, number=n):
                extract_ok(self, "Recd from %s against Inv %s" % (party, n), "narration",
                           [expect_invoice(n)])
                extract_ok(self, "Recd from %s against Invoice %s, TDS deducted" % (party, n),
                           "narration", [expect_invoice(n)])
                self.assertEqual(extract_references("Recd from %s" % party, "narration"), [])
                self.assertEqual(extract_references("Being payment to %s, TDS deducted" % party,
                                                    "narration"), [])

    def test_spec_example_inventive_foods(self):
        """'Recd from Inventive Foods against Inv 2111' gives exactly the reference 2111."""
        got = extract_ok(self, "Recd from Inventive Foods against Inv 2111", "narration",
                         [expect_invoice("2111")])
        self.assertEqual(len(got), 1)


class TestExtractNarrationBill(unittest.TestCase):
    @staticmethod
    def tokens(P, N, R):
        return [("%s/%s/%s" % (P, N, R), period_digits(R)), ("%s-%s" % (P, N), None),
                ("%s/%s" % (P, N), None), ("%s/%s/%s" % (P.lower(), N, R), period_digits(R))]

    def test_bill_after_each_cue_and_template(self):
        """A bill token after 'bill no' or 'bill' (any case) is returned with prefix, number and period in every sentence shape."""
        triples = gen_triples(51, 80)
        count = 0
        for i, (P, N, R) in enumerate(triples):
            for j, (tok, per) in enumerate(self.tokens(P, N, R)):
                party = NARR_PARTIES[(i + j) % len(NARR_PARTIES)]
                cue = BILL_CUES[(i + j) % len(BILL_CUES)]
                template = BILL_TEMPLATES[(i + 2 * j) % len(BILL_TEMPLATES)]
                text = template.format(p=party, c=cue, t=tok)
                count += 1
                with self.subTest(text=text):
                    got = extract_ok(self, text, "narration", [expect_bill(P, N, per)])
                    self.assertIn(tok, got[0]["raw"])
        self.assertEqual(count, 320)

    def test_spec_sentences(self):
        """The real bill shapes give SBC887 with period 2627, and a mistyped period keeps the base key."""
        a = extract_ok(self, "Being payment to Kelvora Steel against bill no SBC/887/26-27", "narration",
                       [expect_bill("SBC", "887", "2627")])
        b = extract_ok(self, "Being payment to Kelvora Steel against bill no SBC/887/06-27", "narration",
                       [expect_bill("SBC", "887", "0627")])
        self.assertEqual(a[0]["base_key"], b[0]["base_key"])
        self.assertNotEqual(a[0]["key"], b[0]["key"])

    def test_mistyped_period_changes_only_the_key(self):
        """Mutation: a typo in only the period of the narration gives the same base_key and a different key."""
        for P, N, R in gen_triples(52, 40):
            with self.subTest(prefix=P, number=N):
                a = extract_references("Being payment to Tavrik against bill no %s/%s/26-27" % (P, N), "narration")
                b = extract_references("Being payment to Tavrik against bill no %s/%s/06-27" % (P, N), "narration")
                self.assertEqual(a[0]["base_key"], b[0]["base_key"])
                self.assertEqual(a[0]["key"], P + N + "2627")
                self.assertEqual(b[0]["key"], P + N + "0627")

    def test_changing_the_cue_removes_the_bill(self):
        """Mutation: a non-cue word before the same token gives no reference."""
        for i, (P, N, R) in enumerate(gen_triples(53, 30)):
            for word in ["ref", "doc", "billing", "billed", "chq no", "vide"]:
                text = "Being payment to %s against %s %s/%s/%s" % (NARR_PARTIES[i % 10], word, P, N, R)
                with self.subTest(text=text):
                    self.assertEqual(extract_references(text, "narration"), [])


class TestExtractNarrationNegatives(unittest.TestCase):
    def test_sentences_without_a_reference_give_empty_list(self):
        """RA bill, plain party sentences, cheque numbers and loan or rent notes give no reference."""
        rng = random.Random(61)
        for i, template in enumerate(NEG_TEMPLATES * 3):
            party = (NARR_PARTIES + TRICKY_PARTIES)[i % 18]
            text = template.format(p=party, chq="%06d" % rng.randrange(10 ** 6))
            with self.subTest(text=text):
                self.assertEqual(extract_references(text, "narration"), [])
        for i in range(12):
            mon, yr = MONTHS[i], 2024 + i % 5
            loan = str(rng.randrange(10 ** 7, 10 ** 8))
            for text in ["EMI for %s %d, loan %s" % (mon, yr, loan), "Office rent for %s %d" % (mon, yr),
                         "Salary for %s %d" % (mon, yr)]:
                with self.subTest(text=text):
                    self.assertEqual(extract_references(text, "narration"), [])

    def test_cue_without_a_number_is_not_a_reference(self):
        """Mutation: removing the number from a real narration removes the reference."""
        for i, n in enumerate(gen_numbers(random.Random(62), 20)):
            party = NARR_PARTIES[i % 10]
            self.assertEqual(len(extract_references("Recd from %s against Inv %s" % (party, n), "narration")), 1)
            self.assertEqual(extract_references("Recd from %s against Inv" % party, "narration"), [])
            self.assertEqual(extract_references("Recd from %s against Invoice, TDS deducted" % party,
                                                 "narration"), [])

    def test_bank_style_text_has_no_cue_in_narration(self):
        """A bank description fed as a narration has no cue word and gives no reference."""
        for name, ref in zip(BANK_NAMES, ["VST-710", "XYZQ-90412", "SBC-887", "AB-1"] * 2):
            text = "NEFT CR-KARB0700606-%s %s" % (name, ref)
            with self.subTest(text=text):
                self.assertEqual(extract_references(text, "narration"), [])


class TestExtractNarrationMultiple(unittest.TestCase):
    def test_order_of_appearance_and_no_duplicates_by_key(self):
        """Several references come back in order of appearance, and a repeated key is returned once."""
        numbers = gen_numbers(random.Random(71), 60)
        for i in range(0, 60, 3):
            n1, n2, n3 = numbers[i], bump_digit(numbers[i + 1]), numbers[i + 2]
            if len({n1, n2, n3}) < 3:
                continue
            party = NARR_PARTIES[i % 10]
            text = "Recd from %s against Inv %s, Inv %s and Inv %s and Invoice %s" % (party, n1, n2, n1, n3)
            with self.subTest(text=text):
                got = extract_ok(self, text, "narration",
                                 [expect_invoice(n1), expect_invoice(n2), expect_invoice(n3)])
                self.assertEqual(len(got), 3)

    def test_invoice_and_bill_in_one_narration_keep_their_order(self):
        """An invoice followed by a bill, and a bill followed by an invoice, come back in text order."""
        for P, N, R in gen_triples(72, 30):
            n = bump_digit(N)
            tok = "%s/%s/%s" % (P, N, R)
            party = NARR_PARTIES[len(P) % 10]
            with self.subTest(prefix=P):
                extract_ok(self, "Recd from %s against Inv %s and bill no %s" % (party, n, tok), "narration",
                           [expect_invoice(n), expect_bill(P, N, period_digits(R))])
                extract_ok(self, "Paid %s against bill no %s and Inv %s" % (party, tok, n), "narration",
                           [expect_bill(P, N, period_digits(R)), expect_invoice(n)])

    def test_same_base_with_different_period_gives_two_references(self):
        """Dedup is by key: the same bill with two different periods is two references, in order."""
        for P, N, _ in gen_triples(73, 25):
            text = "Being payment to Tavrik against bill no %s/%s/26-27 and bill no %s/%s/06-27" % (P, N, P, N)
            with self.subTest(text=text):
                got = extract_ok(self, text, "narration",
                                 [expect_bill(P, N, "2627"), expect_bill(P, N, "0627")])
                self.assertEqual(got[0]["base_key"], got[1]["base_key"])

    def test_same_reference_written_differently_is_returned_once(self):
        """The same invoice as Inv and Invoice, and the same bill with different case, appears once."""
        extract_ok(self, "Recd from Kelvora against Inv 2111 and later Invoice 2111", "narration",
                   [expect_invoice("2111")])
        for P, N, R in gen_triples(74, 20):
            text = "Paid against bill no %s/%s/%s and Bill %s/%s/%s" % (P, N, R, P.lower(), N, R)
            with self.subTest(text=text):
                extract_ok(self, text, "narration", [expect_bill(P, N, period_digits(R))])


class TestExtractBank(unittest.TestCase):
    REF_CASES = [("VST-710", expect_bill("VST", "710")), ("INV-2113", expect_invoice("2113")),
                 ("SBC-887", expect_bill("SBC", "887")), ("AB-1", expect_bill("AB", "1")),
                 ("XYZQ-90412", expect_bill("XYZQ", "90412")), ("INV-45", expect_invoice("45")),
                 ("MNOPQ-007", expect_bill("MNOPQ", "007"))]

    def test_trailing_reference_is_found(self):
        """A last token of 2 to 5 letters, a hyphen and digits is returned, whatever the mode, code and name."""
        count = 0
        for i, name in enumerate(BANK_NAMES * 3):
            for j, (ref, expected) in enumerate(self.REF_CASES):
                shape = BANK_SHAPES[(i + j) % 4]
                code = BANK_CODES[(i + 2 * j) % len(BANK_CODES)]
                text = "%s-%s-%s %s" % (shape, code, name, ref)
                count += 1
                with self.subTest(text=text):
                    got = extract_references(text, "bank")
                    self.assertEqual(got, [dict(expected, raw=ref)])
        self.assertEqual(count, len(BANK_NAMES) * 3 * len(self.REF_CASES))

    def test_spec_examples(self):
        """INV-2113 at the end gives invoice 2113; SBC-887 gives bill SBC887 with period None."""
        a = extract_references("NEFT CR-KARB0700606-TAVRIK HARDWARE STO INV-2113", "bank")
        self.assertEqual([strip_raw(r) for r in a], [expect_invoice("2113")])
        self.assertEqual(a[0]["key"], "2113")
        b = extract_references("RTGS DR-UBIN0553212-KELVORA CEMENTS AND SBC-887", "bank")
        self.assertEqual([strip_raw(r) for r in b], [expect_bill("SBC", "887")])
        self.assertEqual((b[0]["kind"], b[0]["base_key"], b[0]["period"]), ("bill", "SBC887", None))

    def test_surrounding_whitespace_does_not_matter(self):
        """Spaces, tabs or a newline after the reference do not hide it."""
        for tail in ["", " ", "   ", "\t", "\n", " \r\n"]:
            text = "NEFT CR-KARB0700606-NILVERA TEXTILES VST-710" + tail
            with self.subTest(tail=repr(tail)):
                self.assertEqual(extract_references(text, "bank"),
                                 [dict(expect_bill("VST", "710"), raw="VST-710")])

    def test_changing_the_reference_changes_the_result(self):
        """Mutation: another number, another prefix or no reference gives another key or no result."""
        base = "NEFT CR-KARB0700606-NILVERA TEXTILES %s"
        self.assertEqual(extract_references(base % "VST-710", "bank")[0]["key"], "VST710")
        self.assertEqual(extract_references(base % "VST-711", "bank")[0]["key"], "VST711")
        self.assertEqual(extract_references(base % "XYZ-710", "bank")[0]["key"], "XYZ710")
        self.assertEqual(extract_references(base % "INV-710", "bank")[0]["key"], "710")
        self.assertEqual(extract_references("NEFT CR-KARB0700606-NILVERA TEXTILES", "bank"), [])

    def test_descriptions_without_a_trailing_reference_give_empty_list(self):
        """Codes, cheque numbers, account and loan numbers, and a description ending in a party name give no reference."""
        cases = []
        for name in BANK_NAMES:
            for shape, code in zip(BANK_SHAPES, BANK_CODES):
                cases.append("%s-%s-%s" % (shape, code, name))
            cases.append("CHQ PAID-000341-%s" % name)
            cases.append("CLG CR-7712-%s" % name)
        cases += ["NEFT DR-KARB0564844-ZORVANE", "RTGS CR-UBIN0553212-NILVERA",
                  "TAX PMT CBDT ITNS281 CIN9586298082", "EPFO ECR PMT TRRN5161546154",
                  "GST PMT CPIN 260712345678", "SWEEP FD INT CR JUL26 A/C 50300099187",
                  "ECS DR-HOME LOAN 84471203", "RTGS CHGS INCL GST 12345678",
                  "BULK SAL UPLOAD JUL26 ZENBANK", "SMS ALERT CHGS JUL26",
                  "ECS RTN CHGS INCL GST 04JUL26", "ECS DR-VEHICLE LOAN 5512"]
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(extract_references(text, "bank"), [])

    def test_end_run_stops_at_the_first_token_that_is_not_reference_like(self):
        """The scan goes backwards from the end and stops at the first token that is not reference-like, so a name word, RENT, JUL or AND ends it and wrong-shaped tokens give nothing."""
        stem = "NEFT CR-KARB0700606-ZORVANE STEEL"
        for text in [stem + " VST-710 AND", stem + " X-710", stem + " ABCDEF-710", stem + " VST-ABC",
                     stem + " VST-710A", stem + " VST-", stem + " VST-123456", stem + " 123456",
                     stem + " RENT JUL", stem + " AND", stem + " VST-710 RENT", stem + " INV-2112 JUL",
                     stem + " VST-710 AND INV"]:
            with self.subTest(text=text):
                self.assertEqual(extract_references(text, "bank"), [])

    def test_part_glued_and_bare_tails_that_used_to_give_nothing_now_give_references(self):
        """Replaces the old 'last token only' rule: 'VST-710 PART', 'VST710' and '710' at the end are references."""
        stem = "NEFT CR-KARB0700606-ZORVANE STEEL"
        cases = [(" VST-710 PART", [expect_bill("VST", "710")]), (" VST-710 part", [expect_bill("VST", "710")]),
                 (" VST710", [expect_bill("VST", "710")]), (" 710", [expect_invoice("710")]),
                 (" 710 PART", [expect_invoice("710")])]
        for tail, expected in cases:
            with self.subTest(tail=tail):
                extract_ok(self, stem + tail, "bank", expected)

    def test_all_references_in_the_end_run_are_returned_in_text_order(self):
        """Replaces the old 'only the last token' rule: two reference-shaped tokens at the end are both returned, in order."""
        text = "NEFT CR-KARB0700606-ZORVANE STEEL INV-2112 VST-710"
        extract_ok(self, text, "bank", [expect_invoice("2112"), expect_bill("VST", "710")])
        text = "NEFT CR-KARB0700606-ZORVANE STEEL VST-710 INV-2112"
        extract_ok(self, text, "bank", [expect_bill("VST", "710"), expect_invoice("2112")])

    def test_generated_descriptions_with_random_codes_and_names(self):
        """Random invented names, codes and references give exactly the reference that was appended, and none without it."""
        rng = random.Random(81)
        prefixes = gen_prefixes(rng, 40)
        numbers = gen_numbers(rng, 40)
        for i in range(40):
            name = "%s %s" % ("".join(rng.choice(LETTERS) for _ in range(7)),
                              "".join(rng.choice(LETTERS) for _ in range(5)))
            code = "%s0%06d" % ("".join(rng.choice(LETTERS) for _ in range(4)), rng.randrange(10 ** 6))
            base = "%s-%s-%s" % (BANK_SHAPES[i % 4], code, name)
            ref = "%s-%s" % (prefixes[i], numbers[i])
            with self.subTest(text=base + " " + ref):
                self.assertEqual(extract_references(base, "bank"), [])
                self.assertEqual(extract_references(base + " " + ref, "bank"),
                                 [dict(expect_bill(prefixes[i], numbers[i]), raw=ref)])

    def test_the_two_sources_are_not_interchangeable(self):
        """A bank-style trailing reference is not found as a narration, and a narration cue sentence is not a bank reference."""
        self.assertEqual(extract_references("NEFT CR-KARB0700606-NILVERA TEXTILES VST-710", "narration"), [])
        self.assertEqual(len(extract_references("NEFT CR-KARB0700606-NILVERA TEXTILES VST-710", "bank")), 1)
        text = "Recd from Acme Traders against Inv 2111, TDS deducted"
        self.assertEqual(len(extract_references(text, "narration")), 1)
        self.assertEqual(extract_references(text, "bank"), [])
        text = "Being payment to Kelvora against bill no SBC/887/26-27"
        self.assertEqual(len(extract_references(text, "narration")), 1)
        self.assertEqual(extract_references(text, "bank"), [])

    def test_every_tail_shape_gives_exactly_the_expected_list(self):
        """Each tail shape, appended to varied names (cut at 22 characters or shorter) and structured prefixes, returns exactly the expected references in text order."""
        count = 0
        for fi, fixture in enumerate(TAIL_FIXTURES):
            for si, (shape_name, build) in enumerate(TAIL_SHAPES.items()):
                tail, expected = build(*fixture)
                desc = structured(fi + si, TAIL_NAMES[(fi * 3 + si) % len(TAIL_NAMES)], tail)
                count += 1
                with self.subTest(shape=shape_name, text=desc):
                    extract_ok(self, desc, "bank", expected)
        self.assertEqual(count, len(TAIL_FIXTURES) * len(TAIL_SHAPES))

    def test_every_tail_shape_works_with_every_prefix_and_name_style(self):
        """The same tail gives the same list behind every structured prefix (NEFT/RTGS CR/DR, CHQ PAID, CLG CR) and every name."""
        fixture = TAIL_FIXTURES[1]
        for shape_name in ("slash_then_bare", "bare_then_invoice", "fragment_then_glued", "invoice_part"):
            tail, expected = TAIL_SHAPES[shape_name](*fixture)
            for i in range(len(STRUCTURED_SHAPES)):
                for name in TAIL_NAMES:
                    desc = structured(i, name, tail)
                    with self.subTest(shape=shape_name, text=desc):
                        extract_ok(self, desc, "bank", expected)

    def test_fragments_alone_give_nothing_and_inside_a_run_they_are_ignored(self):
        """'/26-27', '2/26-27', '/859/26-27', '-27' give [] on their own; between or beside references they produce nothing."""
        for i, fragment in enumerate(FRAGMENTS):
            with self.subTest(fragment=fragment):
                self.assertEqual(extract_references(structured(i, TAIL_NAMES[i], fragment), "bank"), [])
        for i, (P, a, b, c, R) in enumerate(TAIL_FIXTURES):
            desc = structured(i, TAIL_NAMES[i], "INV-%s %s %s-%s" % (a, FRAGMENTS[i % len(FRAGMENTS)], P, b))
            with self.subTest(text=desc):
                extract_ok(self, desc, "bank", [_inv(a), _bill(P, b)])

    def test_bare_number_takes_the_kind_of_the_previous_reference(self):
        """After a bill a bare number is a bill with the same prefix and no period; after an invoice it is an invoice; at the start it is an invoice."""
        for i, (P, a, b, c, R) in enumerate(TAIL_FIXTURES):
            name = TAIL_NAMES[i]
            with self.subTest(prefix=P):
                extract_ok(self, structured(i, name, "%s/%s/%s %s" % (P, a, R, b)), "bank",
                           [_bill(P, a, R), _bill(P, b)])
                extract_ok(self, structured(i, name, "INV %s %s" % (a, b)), "bank", [_inv(a), _inv(b)])
                extract_ok(self, structured(i, name, "%s INV%s" % (a, b)), "bank", [_inv(a), _inv(b)])
                extract_ok(self, structured(i, name, "%s PART" % a), "bank", [_inv(a)])
                extract_ok(self, structured(i, name, "%s-%s %s %s" % (P, a, b, c)), "bank",
                           [_bill(P, a), _bill(P, b), _bill(P, c)])

    def test_changing_one_digit_or_prefix_letter_changes_the_result(self):
        """Mutation: one changed digit changes that reference's key, one changed prefix letter changes the prefix, dropping the tail gives [], adding PART changes nothing."""
        bill_shapes = ("slash_then_bare", "hyphen_then_slash", "bill_then_two_bare", "glued_then_slash")
        for fi, fixture in enumerate(TAIL_FIXTURES):
            P, a, b, c, R = fixture
            P2 = bump_prefix(P)
            a2 = bump_digit(a)
            for si, shape_name in enumerate(bill_shapes + ("invoice_then_bare",)):
                build = TAIL_SHAPES[shape_name]
                name = TAIL_NAMES[(fi + si) % len(TAIL_NAMES)]
                tail, expected = build(P, a, b, c, R)
                base = extract_references(structured(fi, name, tail), "bank")
                self.assertEqual([strip_raw(r) for r in base], expected)
                with self.subTest(shape=shape_name, mutation="digit"):
                    tail2, expected2 = build(P, a2, b, c, R)
                    got2 = extract_references(structured(fi, name, tail2), "bank")
                    self.assertEqual([strip_raw(r) for r in got2], expected2)
                    self.assertNotEqual([r["key"] for r in got2], [r["key"] for r in base])
                if shape_name in bill_shapes:
                    with self.subTest(shape=shape_name, mutation="prefix"):
                        tail3, expected3 = build(P2, a, b, c, R)
                        got3 = extract_references(structured(fi, name, tail3), "bank")
                        self.assertEqual([strip_raw(r) for r in got3], expected3)
                        self.assertEqual({r["prefix"] for r in got3}, {P2})
                        self.assertNotEqual([r["key"] for r in got3], [r["key"] for r in base])
                with self.subTest(shape=shape_name, mutation="drop tail"):
                    self.assertEqual(extract_references(structured(fi, name), "bank"), [])
                with self.subTest(shape=shape_name, mutation="add PART"):
                    for word in (" PART", " part", " Part"):
                        got4 = extract_references(structured(fi, name, tail) + word, "bank")
                        self.assertEqual([strip_raw(r) for r in got4], expected)

    def test_the_same_tail_on_a_non_structured_description_gives_nothing(self):
        """Charges, taxes, EPFO, GST, salary, sweep, SMS, ECS and loan descriptions give [] even when they end in a reference-shaped tail."""
        fixture = TAIL_FIXTURES[0]
        for base in NON_STRUCTURED:
            self.assertEqual(extract_references(base, "bank"), [])
            for shape_name in ("hyphen", "slash_with_period", "glued", "invoice_part", "bare_part",
                               "two_spaced_invoices", "slash_then_bare", "fragment_then_glued"):
                tail, _ = TAIL_SHAPES[shape_name](*fixture)
                text = "%s %s" % (base, tail)
                with self.subTest(text=text):
                    self.assertEqual(extract_references(text, "bank"), [])

    def test_a_structured_prefix_is_needed_for_the_tail_to_count(self):
        """Negative twin: the same name and tail with the structured prefix gives references; without the '<MODE> <CR|DR>-code-' prefix it gives none."""
        for fi, (P, a, b, c, R) in enumerate(TAIL_FIXTURES):
            tail, expected = TAIL_SHAPES["slash_then_bare"](P, a, b, c, R)
            name = TAIL_NAMES[fi]
            with self.subTest(prefix=P):
                extract_ok(self, structured(fi, name, tail), "bank", expected)
                self.assertEqual(extract_references("%s %s" % (name, tail), "bank"), [])
                self.assertEqual(extract_references("ECS DR-%s %s" % (name, tail), "bank"), [])


if __name__ == "__main__":
    unittest.main()
