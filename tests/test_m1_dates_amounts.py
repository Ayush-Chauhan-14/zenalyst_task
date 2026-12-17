import random
import unittest
from datetime import date, timedelta

from misrecon.ingest import (
    parse_amount,
    parse_bank_date,
    parse_sap_date,
    parse_tally_date,
)

MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
       "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def tally_formats(d):
    return ["%d-%s-%02d" % (d.day, MON[d.month - 1], d.year % 100),
            "%02d-%s-%02d" % (d.day, MON[d.month - 1], d.year % 100),
            d.isoformat()]


def sap_str(d):
    return "%02d.%02d.%04d" % (d.day, d.month, d.year)


def bank_str(d):
    return "%02d/%02d/%04d" % (d.day, d.month, d.year)


def days_between(a, b):
    d = a
    while d <= b:
        yield d
        d += timedelta(days=1)


def indian(n):
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail])


def western(n):
    return "{:,}".format(n)


def generated_amounts():
    """Return (rupees, paise, negative) triples: varied magnitudes, whole and paise values."""
    rng = random.Random(20260717)
    out = []
    for k in range(1, 11):
        out.append((10 ** k - 1, 99, False))
        out.append((10 ** (k - 1), 0, True))
    for _ in range(300):
        rupees = rng.randrange(0, 10 ** rng.randint(1, 10))
        paise = 0 if rng.random() < 0.3 else rng.randrange(0, 100)
        neg = rng.random() < 0.4 and (rupees or paise)
        out.append((rupees, paise, bool(neg)))
    return out


class TestTallyDate(unittest.TestCase):
    def test_valid_formats(self):
        """Tally dates in d-Mon-yy, dd-Mon-yy and ISO forms parse to the correct ISO date, with yy mapped to 20yy."""
        cases = [
            ("1-Jul-26", "2026-07-01"),
            ("01-Jul-26", "2026-07-01"),
            ("2026-07-04", "2026-07-04"),
            ("31-Jan-25", "2025-01-31"),
            ("28-Feb-27", "2027-02-28"),
            ("29-Feb-28", "2028-02-29"),
            ("30-Apr-26", "2026-04-30"),
            ("1-Dec-30", "2030-12-01"),
            ("31-Dec-26", "2026-12-31"),
            ("2025-01-01", "2025-01-01"),
            ("9-Sep-09", "2009-09-09"),
            ("15-Mar-24", "2024-03-15"),
        ]
        for text, iso in cases:
            with self.subTest(text=text):
                self.assertEqual(parse_tally_date(text), iso)

    def test_round_trip_every_day_2024_to_2028_all_three_formats(self):
        """Every day from 2024-01-01 to 2028-12-31, written in d-Mon-yy, dd-Mon-yy and ISO, parses to date.isoformat()."""
        failures = []
        count = 0
        for d in days_between(date(2024, 1, 1), date(2028, 12, 31)):
            count += 1
            for s in tally_formats(d):
                try:
                    got = parse_tally_date(s)
                except Exception as exc:  # collected so one report shows all failures
                    got = "raised %r" % exc
                if got != d.isoformat():
                    failures.append((s, d.isoformat(), got))
        self.assertEqual(count, 1827)
        self.assertEqual(failures[:5], [])
        self.assertEqual(len(failures), 0)

    def test_same_date_three_formats_agree(self):
        """The same calendar date written in all three Tally formats yields identical output."""
        triples = [
            ("1-Jul-26", "01-Jul-26", "2026-07-01"),
            ("9-Nov-25", "09-Nov-25", "2025-11-09"),
            ("5-Feb-28", "05-Feb-28", "2028-02-05"),
        ]
        for a, b, c in triples:
            with self.subTest(a=a):
                self.assertEqual(parse_tally_date(a), parse_tally_date(b))
                self.assertEqual(parse_tally_date(b), parse_tally_date(c))
                self.assertEqual(parse_tally_date(c), c)

    def test_different_dates_give_different_output(self):
        """Mutation: changing the day, month or year changes the parsed output."""
        self.assertEqual(parse_tally_date("10-Jul-26"), "2026-07-10")
        self.assertEqual(parse_tally_date("11-Jul-26"), "2026-07-11")
        self.assertEqual(parse_tally_date("10-Aug-26"), "2026-08-10")
        self.assertEqual(parse_tally_date("10-Jul-27"), "2027-07-10")

    def test_invalid_dates_raise(self):
        """Impossible calendar dates, zero day or month, empty and garbage input raise ValueError."""
        bad = [
            "31-Apr-26", "30-Feb-26", "32-Jul-26", "29-Feb-27",
            "2026-13-01", "2026-02-30", "2026-04-31", "2027-02-29",
            "0-Jul-26", "00-Jul-26", "2026-00-10", "2026-07-00",
            "1-Foo-26", "", "   ", "garbage",
        ]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_tally_date(text)

    def test_rejects_formats_that_are_not_tally_formats(self):
        """Tally rejects SAP dot, bank slash, ISO with slashes and full month names."""
        for text in ["03.04.2026", "03/04/2026", "2026/07/04", "3-July-2026"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_tally_date(text)

    def test_none_raises_value_error(self):
        """None input raises ValueError (not TypeError)."""
        with self.assertRaises(ValueError):
            parse_tally_date(None)

    def test_leap_year_boundary(self):
        """29 Feb is valid in 2028 and invalid in 2027."""
        self.assertEqual(parse_tally_date("29-Feb-28"), "2028-02-29")
        with self.assertRaises(ValueError):
            parse_tally_date("29-Feb-27")


class TestSapDate(unittest.TestCase):
    def test_valid_dates(self):
        """SAP dd.mm.yyyy dates parse to ISO, including month and year boundaries."""
        cases = [
            ("03.04.2026", "2026-04-03"),
            ("31.12.2026", "2026-12-31"),
            ("01.01.2025", "2025-01-01"),
            ("29.02.2028", "2028-02-29"),
            ("30.04.2026", "2026-04-30"),
            ("12.11.2024", "2024-11-12"),
            ("28.02.2027", "2027-02-28"),
            ("31.01.2030", "2030-01-31"),
        ]
        for text, iso in cases:
            with self.subTest(text=text):
                self.assertEqual(parse_sap_date(text), iso)

    def test_round_trip_every_day_2024_to_2028(self):
        """Every day from 2024-01-01 to 2028-12-31 written as dd.mm.yyyy parses to date.isoformat()."""
        failures = []
        for d in days_between(date(2024, 1, 1), date(2028, 12, 31)):
            try:
                got = parse_sap_date(sap_str(d))
            except Exception as exc:
                got = "raised %r" % exc
            if got != d.isoformat():
                failures.append((sap_str(d), d.isoformat(), got))
        self.assertEqual(failures[:5], [])
        self.assertEqual(len(failures), 0)

    def test_day_month_not_swapped(self):
        """03.04.2026 is 3 April, not 4 March, and swapping the inputs changes the output."""
        self.assertEqual(parse_sap_date("03.04.2026"), "2026-04-03")
        self.assertEqual(parse_sap_date("04.03.2026"), "2026-03-04")
        self.assertNotEqual(parse_sap_date("03.04.2026"), parse_sap_date("04.03.2026"))

    def test_invalid_dates_raise(self):
        """Invalid calendar dates, zero day or month, empty and garbage input raise ValueError."""
        for text in ["31.04.2026", "30.02.2026", "32.07.2026", "15.13.2026",
                     "29.02.2027", "00.07.2026", "15.00.2026", "00.00.2026",
                     "", "   ", "garbage"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_sap_date(text)

    def test_rejects_other_sources_formats(self):
        """SAP rejects the bank slash format, ISO and Tally month-name format."""
        for text in ["03/04/2026", "2026-04-03", "3-Jul-26"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_sap_date(text)

    def test_none_raises_value_error(self):
        """None input raises ValueError (not TypeError)."""
        with self.assertRaises(ValueError):
            parse_sap_date(None)


class TestBankDate(unittest.TestCase):
    def test_valid_dates(self):
        """Bank dd/mm/yyyy dates parse to ISO, including month and year boundaries."""
        cases = [
            ("03/04/2026", "2026-04-03"),
            ("31/12/2025", "2025-12-31"),
            ("01/01/2027", "2027-01-01"),
            ("29/02/2028", "2028-02-29"),
            ("30/06/2026", "2026-06-30"),
            ("12/11/2024", "2024-11-12"),
            ("28/02/2027", "2027-02-28"),
        ]
        for text, iso in cases:
            with self.subTest(text=text):
                self.assertEqual(parse_bank_date(text), iso)

    def test_round_trip_every_day_2024_to_2028(self):
        """Every day from 2024-01-01 to 2028-12-31 written as dd/mm/yyyy parses to date.isoformat()."""
        failures = []
        for d in days_between(date(2024, 1, 1), date(2028, 12, 31)):
            try:
                got = parse_bank_date(bank_str(d))
            except Exception as exc:
                got = "raised %r" % exc
            if got != d.isoformat():
                failures.append((bank_str(d), d.isoformat(), got))
        self.assertEqual(failures[:5], [])
        self.assertEqual(len(failures), 0)

    def test_day_month_not_swapped(self):
        """03/04/2026 is 3 April, and swapping day and month changes the output."""
        self.assertEqual(parse_bank_date("03/04/2026"), "2026-04-03")
        self.assertEqual(parse_bank_date("04/03/2026"), "2026-03-04")
        self.assertEqual(parse_bank_date("13/01/2026"), "2026-01-13")

    def test_invalid_dates_raise(self):
        """Invalid calendar dates, zero day or month, empty and garbage input raise ValueError."""
        for text in ["31/04/2026", "30/02/2026", "32/07/2026", "15/13/2026",
                     "29/02/2027", "00/07/2026", "15/00/2026", "00/00/2026",
                     "", "   ", "garbage"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_bank_date(text)

    def test_rejects_other_sources_formats(self):
        """Bank rejects the SAP dot format, ISO and Tally month-name format."""
        for text in ["03.04.2026", "2026-04-03", "3-Jul-26"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_bank_date(text)

    def test_none_raises_value_error(self):
        """None input raises ValueError (not TypeError)."""
        with self.assertRaises(ValueError):
            parse_bank_date(None)


class TestDateShiftMutation(unittest.TestCase):
    def test_shifting_day_month_or_year_changes_output_to_the_independent_iso(self):
        """For 60 generated dates, shifting day, month or year by one changes the output and equals the independently computed ISO string."""
        rng = random.Random(99)
        checked = 0
        for _ in range(60):
            d = date(rng.randint(2024, 2027), rng.randint(1, 12), rng.randint(1, 27))
            shifted = {
                "day": date(d.year, d.month, d.day + 1),
                "month": date(d.year, d.month + 1 if d.month < 12 else 1, d.day),
                "year": date(d.year + 1, d.month, d.day),
            }
            for label, s in shifted.items():
                with self.subTest(date=d.isoformat(), shift=label):
                    tally_fmt = rng.randrange(3)
                    pairs = [
                        (parse_tally_date, tally_formats(d)[tally_fmt], tally_formats(s)[tally_fmt]),
                        (parse_sap_date, sap_str(d), sap_str(s)),
                        (parse_bank_date, bank_str(d), bank_str(s)),
                    ]
                    for parser, orig_text, new_text in pairs:
                        orig_out = parser(orig_text)
                        new_out = parser(new_text)
                        self.assertEqual(orig_out, d.isoformat())
                        self.assertNotEqual(orig_out, new_out)
                        self.assertEqual(new_out, s.isoformat())
                        checked += 1
        self.assertEqual(checked, 60 * 3 * 3)


class TestParseAmount(unittest.TestCase):
    def test_valid_amounts(self):
        """Indian, western and ungrouped amounts, negatives and padded strings parse to the exact value."""
        cases = [
            ("1,23,456.00", 123456.0),
            ("1,234,567.89", 1234567.89),
            ("1234", 1234.0),
            ("0.00", 0.0),
            ("1,234.5", 1234.5),
            ("-1,23,456.00", -123456.0),
            ("  99.99 ", 99.99),
            ("\t7,50,000.25\n", 750000.25),
            ("12,34,56,789.10", 123456789.1),
            ("-0.75", -0.75),
            ("5", 5.0),
        ]
        for text, value in cases:
            with self.subTest(text=text):
                result = parse_amount(text)
                self.assertIsInstance(result, float)
                self.assertEqual(result, value)

    def test_generated_amounts_indian_and_western_grouping(self):
        """At least 200 generated amounts, formatted with Indian and western grouping, parse to the expected float."""
        triples = generated_amounts()
        self.assertGreaterEqual(len(triples), 200)
        rng = random.Random(7)
        failures = []
        for rupees, paise, neg in triples:
            sign = "-" if neg else ""
            form = rng.randrange(3)
            if form == 1 and paise % 10 == 0:
                frac = ".%d" % (paise // 10)
            elif form == 2 and paise == 0:
                frac = ""
            else:
                frac = ".%02d" % paise
            expected = float("%s%d.%02d" % (sign, rupees, paise))
            for label, grouped in (("indian", indian(rupees)), ("western", western(rupees))):
                text = sign + grouped + frac
                try:
                    got = parse_amount(text)
                except Exception as exc:
                    got = "raised %r" % exc
                if got != expected:
                    failures.append((label, text, expected, got))
        self.assertEqual(failures[:5], [])
        self.assertEqual(len(failures), 0)

    def test_result_is_rounded_to_two_decimals(self):
        """The result equals round(x, 2) of the written value, and tricky decimals compare equal to the float literal."""
        self.assertEqual(parse_amount("1,234.5"), round(1234.5, 2))
        self.assertEqual(parse_amount("0.10"), round(0.10, 2))
        self.assertEqual(parse_amount("0.10"), 0.1)
        self.assertEqual(parse_amount("0.30"), 0.3)
        self.assertEqual(parse_amount("19.99"), 19.99)
        for text in ["4.35", "8.20", "1.10", "0.07", "1,234,567.89", "2.30", "0.29", "57.15", "1.15"]:
            with self.subTest(text=text):
                self.assertEqual(parse_amount(text), float(text.replace(",", "")))
        for rupees, paise, neg in generated_amounts()[:100]:
            got = parse_amount("%s%d.%02d" % ("-" if neg else "", rupees, paise))
            self.assertEqual(got, round(got, 2))

    def test_different_inputs_different_outputs(self):
        """Mutation: a one-paisa change in the input changes the output by one paisa."""
        self.assertEqual(parse_amount("100.00"), 100.0)
        self.assertEqual(parse_amount("100.01"), 100.01)
        self.assertNotEqual(parse_amount("100.00"), parse_amount("100.01"))
        self.assertEqual(parse_amount("-100.00"), -100.0)

    def test_mutation_loop_one_paisa_and_one_rupee(self):
        """For 60 generated amounts, adding one paisa or one rupee changes the parsed value to the independently computed one."""
        rng = random.Random(5)
        for _ in range(60):
            rupees = rng.randrange(0, 10 ** rng.randint(1, 9))
            paise = rng.randrange(0, 99)
            base = parse_amount("%s.%02d" % (indian(rupees), paise))
            plus_paisa = parse_amount("%s.%02d" % (indian(rupees), paise + 1))
            plus_rupee = parse_amount("%s.%02d" % (indian(rupees + 1), paise))
            self.assertNotEqual(base, plus_paisa)
            self.assertNotEqual(base, plus_rupee)
            self.assertEqual(plus_paisa, float("%d.%02d" % (rupees, paise + 1)))
            self.assertEqual(plus_rupee, float("%d.%02d" % (rupees + 1, paise)))

    def test_grouping_style_does_not_change_value(self):
        """The same number written with Indian, western and no grouping gives equal results."""
        self.assertEqual(parse_amount("1,23,456.00"), parse_amount("123,456.00"))
        self.assertEqual(parse_amount("123,456.00"), parse_amount("123456.00"))
        self.assertEqual(parse_amount("123456.00"), 123456.0)

    def test_invalid_amounts_raise(self):
        """Empty, whitespace, alphabetic, multi-point, exponent, nan/inf, underscore, hex, stray-sign, malformed-comma and currency-symbol strings raise ValueError."""
        bad = [
            "", "   ", "abc", "1.2.3", "12.34.56", "12abc", "1,23,456.00x", "--5",
            "1e5", "nan", "inf", "-inf", "1_000", "0x10",
            ".", "-", "- 5", "+",
            ",100", "100,", "1,,234",
            "₹100", "1 000",
        ]
        for text in bad:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_amount(text)

    def test_none_raises_value_error(self):
        """None input raises ValueError (not TypeError)."""
        with self.assertRaises(ValueError):
            parse_amount(None)


if __name__ == "__main__":
    unittest.main()
