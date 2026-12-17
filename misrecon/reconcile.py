"""Reconciliation: link SAP invoices to Tally vouchers (passes 6-8) and Tally vouchers to bank lines (passes 1-5).

Everything is derived from the ingested tables and written to derived SQLite tables, which are rebuilt
from scratch on every run, so running twice gives identical results."""
import csv
import datetime
import itertools
import re
from decimal import Decimal, ROUND_HALF_UP

from misrecon.parties import PartyResolver
from misrecon.refs import extract_references, parse_reference

RATES = (0.0, 0.1, 1.0, 2.0, 10.0)   # TDS rates, percent of the net amount
TOL = 1.0                            # rupees of slack on an expected cash amount
EXACT = 0.005                        # equal amounts
PAY_WINDOW = (0, 6)                  # bank date minus voucher date for payments, in days
RCT_WINDOW = (-2, 1)                 # ... for receipts
CHEQUE_DAYS = 30
MAX_SUBSET = 5
MAX_POOL = 20
MAX_DIFF = 0.20                      # pass 5 relative amount difference
REVIEW_CONF = 0.5

DERIVED = """
CREATE TABLE IF NOT EXISTS links (
  left_source TEXT, left_id TEXT, right_source TEXT, right_id TEXT, match_type TEXT,
  confidence REAL, reason TEXT, pass_no TEXT, allocated_amount REAL,
  PRIMARY KEY (left_source, left_id, right_source, right_id));
CREATE TABLE IF NOT EXISTS review_candidates (
  left_source TEXT, left_id TEXT, right_source TEXT, right_id TEXT, pass_no TEXT, reason TEXT,
  PRIMARY KEY (left_source, left_id, right_source, right_id));
CREATE TABLE IF NOT EXISTS duplicates (
  source TEXT, record_id TEXT, duplicate_of TEXT, PRIMARY KEY (source, record_id));
CREATE TABLE IF NOT EXISTS amount_mismatches (
  voucher_no TEXT, txn_id TEXT, voucher_amount REAL, bank_amount REAL, difference REAL, note TEXT,
  PRIMARY KEY (voucher_no, txn_id));
CREATE TABLE IF NOT EXISTS invoice_cash (
  document_no TEXT PRIMARY KEY, rate REAL, cash_due REAL);
CREATE TABLE IF NOT EXISTS opposite_pairs (
  voucher_no TEXT, txn_id TEXT, amount REAL, PRIMARY KEY (voucher_no, txn_id));
CREATE TABLE IF NOT EXISTS mistyped_refs (
  voucher_no TEXT, narration_ref TEXT, document_no TEXT, sap_reference TEXT,
  PRIMARY KEY (voucher_no, narration_ref, document_no));
CREATE TABLE IF NOT EXISTS party_rates (party_id TEXT PRIMARY KEY, rate REAL, source TEXT);
"""
TABLES = ["invoice_cash", "links", "review_candidates", "duplicates", "amount_mismatches", "opposite_pairs",
          "mistyped_refs", "party_rates"]

# keyword -> category; used only to keep non-party vouchers and bank lines of different kinds apart
CATEGORIES = [
    ("charges", ("chgs", "charges", "charge")),
    ("interest", ("interest", "int cr")),
    ("rent", ("rent",)),
    ("tds", ("tds", "tax pmt", "cbdt")),
    ("loan", ("loan", "emi")),
    ("pf", ("pf and", "pf &", "esi", "epfo")),
    ("gst", ("gst",)),
    ("salary", ("salar", "bulk sal")),
]


def category(text):
    """Category of a non-party ledger/narration or bank description, or None."""
    low = text.lower()
    for name, words in CATEGORIES:
        if any(w in low for w in words):
            return name
    return None


def _d(iso):
    return datetime.date.fromisoformat(iso)


def _round_rupee(x):
    return int(Decimal(repr(x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def expected_cash(gross, net, rate):
    """Cash expected for an invoice: gross minus TDS (rate percent of net, rounded to the rupee)."""
    return round(gross - _round_rupee(net * rate / 100.0), 2)


def _fits(a, b, tol=TOL):
    return abs(a - b) <= tol + 1e-9


_LIST = re.compile(r"(?:bill\s+no\.?|bill|invoices?|inv\.?)\s*[:#]?\s*([^()]*)", re.I)


def narration_refs(text):
    """References in a Tally narration, including a comma-separated list after one cue
    ('against bill no A/1/26-27, A/2/26-27')."""
    refs = list(extract_references(text, "narration"))
    seen = {r["key"] for r in refs}
    for m in _LIST.finditer(text):
        parts = [p.strip(" .") for p in re.split(r",|;|&|\band\b", m.group(1)) if p.strip(" .")]
        for p in parts[1:]:
            tok = p.split()[0] if p.split() else ""
            ref = parse_reference(tok)
            if ref is None and tok.isdigit() and re.search(r"inv", m.group(0), re.I):
                ref = parse_reference("INV-" + tok)
            if ref is not None and ref["key"] not in seen:
                seen.add(ref["key"])
                refs.append(ref)
    return refs


class Invoice(object):
    def __init__(self, row):
        (self.id, self.date, self.type, self.party, self.name, ref, self.net, self.gross) = row
        self.ref = parse_reference(ref) if ref else None
        self.paid = 0.0
        self.rate = None

    def exp(self, rate):
        return expected_cash(self.gross, self.net, rate)

    def remaining(self, rate):
        return max(self.exp(rate) - self.paid, 0.0)


class Voucher(object):
    def __init__(self, row, resolver):
        (self.id, self.date, self.type, self.ledger, self.narr, debit, credit) = row
        self.side = "in" if debit > 0 else "out"
        self.amount = debit if debit > 0 else credit
        res = resolver.resolve(self.ledger, "tally") if self.ledger and self.ledger.strip() else None
        self.party = res["party_id"] if res else None
        self.ambiguous = bool(res and res["ambiguous"])
        m = re.search(r"(?:chq|cheque)\s*(?:no\.?)?\s*([0-9]+)", self.narr or "", re.I)
        self.cheque = m.group(1) if m else None
        self.part = bool(re.search(r"part\s*(?:payment|pay)", self.narr or "", re.I))
        self.cat = category(self.ledger + " " + (self.narr or ""))
        self.is_journal = self.type == "Journal"
        self.eff_side = self.side   # the side the bank shows (differs only for a wrongly typed voucher)
        self.dup = False      # pass 1
        self.tb = False       # settled or held in the tally-to-bank pool
        self.st = False       # settled in the sap-to-tally pool
        self.refs = narration_refs(self.narr) if self.narr else []


class BankLine(object):
    def __init__(self, row, resolver):
        (self.id, self.line_no, self.date, self.desc, self.ref_no, debit, credit) = row
        self.side = "in" if credit > 0 else "out"
        self.amount = credit if credit > 0 else debit
        res = resolver.resolve(self.desc, "bank") if self.desc and self.desc.strip() else None
        self.party = res["party_id"] if res else None
        self.cat = category(self.desc)
        self.cheque_line = bool(re.match(r"\s*(?:CLG|CHQ)\b", self.desc or "", re.I))
        self.dup = False
        self.done = False


class Recon(object):
    def __init__(self, conn):
        self.conn = conn
        resolver = PartyResolver(conn)
        self.invoices = [Invoice(r) for r in conn.execute(
            "SELECT document_no, posting_date, doc_type, party_id, party_name, reference, net_amount, "
            "gross_amount FROM sap_invoices ORDER BY posting_date, document_no")]
        self.vouchers = [Voucher(r, resolver) for r in conn.execute(
            "SELECT voucher_no, voucher_date, voucher_type, party_ledger, narration, debit, credit "
            "FROM tally_vouchers ORDER BY voucher_date, voucher_no")]
        self.banks = [BankLine(r, resolver) for r in conn.execute(
            "SELECT txn_id, line_no, txn_date, description, ref_no, debit, credit "
            "FROM bank_transactions ORDER BY line_no")]
        self.by_voucher = {v.id: v for v in self.vouchers}
        self.links = {}          # (ls, lid, rs, rid) -> dict
        self.reviews = {}        # same key -> dict
        self.duplicates = []
        self.mismatches = []
        self.bank_amount = {}
        self.a2_groups = []
        self.a3_pairs = []
        self.opposite = []
        self.mistyped = []
        self.rates = {}          # party -> (rate, how)
        self.fractions = set()
        self.part_tol = TOL
        self.arbitrary = 0
        self.inv_index = {}
        for inv in self.invoices:
            if inv.ref:
                self.inv_index.setdefault((inv.party, inv.type, inv.ref["key"]), []).append(inv)

    # ------------------------------------------------------------------ recording
    def link(self, left, right, mtype, conf, reason, pass_no, alloc=None):
        key = (left[0], left[1], right[0], right[1])
        self.links[key] = {"match_type": mtype, "confidence": conf, "reason": reason,
                           "pass_no": pass_no, "allocated": alloc}

    def review(self, left, right, pass_no, reason):
        key = (left[0], left[1], right[0], right[1])
        self.reviews[key] = {"pass_no": pass_no, "reason": reason}

    # ------------------------------------------------------------------ pass 1
    def pass1_duplicates(self):
        seen = {}
        for v in self.vouchers:
            if v.is_journal:
                continue
            ident = (v.party or v.ledger.strip().lower(), round(v.amount, 2), v.side,
                     " ".join((v.narr or "").lower().split()))
            for earlier in seen.get(ident, []):
                if 0 <= (_d(v.date) - _d(earlier.date)).days <= 1:
                    v.dup = True
                    self.duplicates.append(("tally", v.id, earlier.id))
                    break
            else:
                seen.setdefault(ident, []).append(v)
        seen = {}
        for b in self.banks:
            ident = (b.date, b.side, b.desc, b.ref_no, round(b.amount, 2))
            if ident in seen:
                b.dup = True
                self.duplicates.append(("bank", b.id, seen[ident]))
            else:
                seen[ident] = b.id

    # ------------------------------------------------------------------ tally to bank helpers
    def window_ok(self, v, b, days=None):
        diff = (_d(b.date) - _d(v.date)).days
        if days is not None:
            return 0 <= diff <= days
        lo, hi = PAY_WINDOW if v.side == "out" else RCT_WINDOW
        if b.cheque_line:
            hi = CHEQUE_DAYS   # cheques take days to clear
        return lo <= diff <= hi

    def mutual_pass(self, vouchers, banks, cand, pass_no, mtype, conf, reason, review_reason):
        """Link voucher/bank pairs that are each other's unique closest candidate; contested ones become review."""
        while True:
            vbest, bbest = {}, {}
            for v in vouchers:
                if v.tb:
                    continue
                cs = [(rank, b) for rank, b in cand(v) if not b.done]
                if not cs:
                    continue
                low = min(r for r, _ in cs)
                vbest[v.id] = [b for r, b in cs if r == low]
                for r, b in cs:
                    bbest.setdefault(b.id, []).append((r, v))
            bwin = {}
            for bid, items in bbest.items():
                low = min(r for r, _ in items)
                bwin[bid] = [v for r, v in items if r == low]
            fresh = []
            for v in vouchers:
                bs = vbest.get(v.id)
                if bs and len(bs) == 1 and len(bwin[bs[0].id]) == 1 and bwin[bs[0].id][0] is v:
                    fresh.append((v, bs[0]))
            if not fresh:
                break
            for v, b in fresh:
                v.tb = b.done = True
                self.link(("tally", v.id), ("bank", b.id), mtype, conf, reason, pass_no)
        for v in vouchers:
            if v.tb:
                continue
            cs = [(rank, b) for rank, b in cand(v) if not b.done]
            if not cs:
                continue
            low = min(r for r, _ in cs)
            for r, b in cs:
                if r == low:
                    self.review(("tally", v.id), ("bank", b.id), pass_no, review_reason)
                    b.done = True
            v.tb = True

    def pass2_exact(self):
        vs = [v for v in self.vouchers if not v.dup and not v.is_journal and v.party]
        bs = [b for b in self.banks if not b.dup]
        by_chq = {}
        for b in bs:
            if b.ref_no:
                by_chq.setdefault(b.ref_no, []).append(b)
        self.cheque_pairs = {}
        for v in vs:
            if not v.cheque:
                continue
            cands = [b for b in by_chq.get(v.cheque, []) if b.party == v.party and b.side == v.side
                     and self.window_ok(v, b, CHEQUE_DAYS) and not b.done]
            same_chq = [w for w in vs if w.cheque == v.cheque and w.party == v.party]
            if len(cands) == 1 and len(same_chq) == 1:
                b = cands[0]
                if _fits(v.amount, b.amount, EXACT):
                    v.tb = b.done = True
                    self.link(("tally", v.id), ("bank", b.id), "exact", 1.0,
                              "Cheque number, party and amount match", 2)
                else:
                    self.cheque_pairs[v.id] = b

        def cand(v):
            return [(abs((_d(b.date) - _d(v.date)).days), b) for b in bs
                    if b.party == v.party and b.side == v.side and _fits(b.amount, v.amount, EXACT)
                    and self.window_ok(v, b)]

        self.mutual_pass(vs, bs, cand, 2, "exact", 1.0, "Same amount, party and date window",
                         "Several equally likely bank lines for this voucher")
        # one bank line for several vouchers of one party
        for b in bs:
            if b.done or not b.party:
                continue
            pool = [v for v in vs if not v.tb and v.party == b.party and v.side == b.side
                    and self.window_ok(v, b)]
            pool.sort(key=lambda v: abs((_d(b.date) - _d(v.date)).days))
            pool = pool[:MAX_POOL]
            fits = []
            for k in range(2, MAX_SUBSET + 1):
                for combo in itertools.combinations(pool, k):
                    if _fits(sum(v.amount for v in combo), b.amount, EXACT):
                        fits.append(combo)
            if len(fits) == 1:
                b.done = True
                for v in fits[0]:
                    v.tb = True
                    self.link(("tally", v.id), ("bank", b.id), "fuzzy", 0.8,
                              "One bank line for several vouchers", 2)
            elif len(fits) > 1:
                b.done = True
                for combo in fits:
                    for v in combo:
                        v.tb = True
                        self.review(("tally", v.id), ("bank", b.id), 2, "Several voucher combinations fit this bank line")

    # ------------------------------------------------------------------ pass 3
    def pass3_journals(self):
        for v in self.vouchers:
            if not v.is_journal or v.dup or v.tb or v.cat not in ("charges", "interest"):
                continue
            side = "in" if v.side == "in" else "out"
            ym = v.date[:7]
            pool = [b for b in self.banks if not b.dup and not b.done and not b.party and b.side == side
                    and b.cat == v.cat and b.date[:7] == ym and b.date <= v.date]
            if not pool:
                continue
            total = round(sum(b.amount for b in pool), 2)
            chosen = None
            if _fits(total, v.amount, 0.01):
                chosen = pool
            elif total > v.amount:
                excess = round(total - v.amount, 2)
                groups = {}
                for b in pool:
                    groups.setdefault(round(b.amount, 2), []).append(b)
                values = sorted(groups)
                if len(values) <= 25:
                    found = []
                    for k in range(1, MAX_SUBSET + 1):
                        for combo in itertools.combinations_with_replacement(values, k):
                            if abs(sum(combo) - excess) <= 0.01 and all(
                                    combo.count(x) <= len(groups[x]) for x in set(combo)):
                                found.append(combo)
                    if found:
                        if len(found) > 1:   # prefer the explanation that leaves the fewest lines unbooked
                            fewest = min(len(f) for f in found)
                            found = [f for f in found if len(f) == fewest]
                        # Among identical lines the highest Txn ID is the one left out (later in file order).
                        most = {}
                        for combo in found:
                            for x in set(combo):
                                most[x] = max(most.get(x, 0), combo.count(x))
                        out_lines = []
                        for x, n in most.items():
                            lines = sorted(groups[x], key=lambda b: b.id)
                            out_lines.extend(lines[-n:])
                        drop = {b.id for b in out_lines}
                        chosen = [b for b in pool if b.id not in drop]
                        if len(found) > 1:
                            # different amount sets of the same size explain the gap: only the lines
                            # that some set leaves out are in doubt
                            for b in out_lines:
                                self.review(("tally", v.id), ("bank", b.id), 3, "Several line sets explain this journal")
                            for b in out_lines:
                                b.done = True
            if chosen:
                v.tb = True
                what = "bank charge" if v.cat == "charges" else "interest credit"
                for b in chosen:
                    b.done = True
                    self.link(("tally", v.id), ("bank", b.id), "exact" if len(chosen) == 1 else "fuzzy",
                              1.0 if len(chosen) == 1 else 0.85,
                              "Monthly journal books this %s" % what, 3)

    # ------------------------------------------------------------------ pass 4
    def pass4_nonparty(self):
        vs = [v for v in self.vouchers if not v.dup and not v.is_journal and not v.party and not v.tb]
        bs = [b for b in self.banks if not b.dup and not b.party]

        def cand(v):
            return [(abs((_d(b.date) - _d(v.date)).days), b) for b in bs
                    if b.side == v.side and _fits(b.amount, v.amount, EXACT) and self.window_ok(v, b)
                    and (v.cat == b.cat or v.cat is None or b.cat is None)]

        self.mutual_pass(vs, bs, cand, 4, "fuzzy", 0.85, "Same amount, category and date window (no SAP party)",
                         "Several equally likely bank lines for this voucher")

    # ------------------------------------------------------------------ pass 5
    def pass5_differ(self):
        vs = [v for v in self.vouchers if not v.dup and not v.is_journal and v.party and not v.tb]
        bs = [b for b in self.banks if not b.dup and not b.done and b.party]

        def cand(v):
            out = []
            for b in bs:
                if b.done or b.party != v.party or b.side != v.side:
                    continue
                forced = self.cheque_pairs.get(v.id) is b
                if not (forced or self.window_ok(v, b)):
                    continue
                if _fits(b.amount, v.amount, EXACT):
                    return []
                if abs(b.amount - v.amount) <= MAX_DIFF * v.amount:
                    out.append(b)
            return out

        cands = {v.id: cand(v) for v in vs}
        bcount = {}
        for v in vs:
            for b in cands[v.id]:
                bcount[b.id] = bcount.get(b.id, 0) + 1
        for v in vs:
            cs = cands[v.id]
            if len(cs) == 1 and bcount[cs[0].id] == 1:
                b = cs[0]
                v.tb = b.done = True
                diff = round(v.amount - b.amount, 2)
                self.mismatches.append((v.id, b.id, v.amount, b.amount, diff, self.mismatch_note(v, b)))
                self.bank_amount[v.id] = b.amount
                self.link(("tally", v.id), ("bank", b.id), "fuzzy", 0.6,
                          "Same transaction, amounts differ (see exceptions)", 5)
    # ------------------------------------------------------------------ sap to tally
    def rate_options(self, party):
        r = self.rates.get(party)
        return [r[0]] if r else list(RATES)

    def candidates_for_ref(self, v, ref, typ):
        return self.inv_index.get((v.party, typ, ref["key"]), [])

    def inv_type(self, v):
        return "Sales" if v.eff_side == "in" else "Purchase"

    def learn_rates(self):
        votes = {}
        for v in self.vouchers:
            if v.dup or v.is_journal or not v.party or v.part or len(v.refs) != 1:
                continue
            invs = self.candidates_for_ref(v, v.refs[0], self.inv_type(v))
            if len(invs) != 1:
                continue
            fit = {r for r in RATES if _fits(v.amount, invs[0].exp(r))}
            if fit:
                votes.setdefault(v.party, []).append(fit)
        for party, sets in votes.items():
            common = set.intersection(*sets)
            if len(common) == 1:
                self.rates[party] = (next(iter(common)), "learned")

    def fit_full(self, v, invs, amount=None):
        """Rates at which the invoices' remaining cash adds up to the voucher amount."""
        amount = v.amount if amount is None else amount
        out = []
        for r in self.rate_options(v.party):
            if _fits(amount, sum(i.remaining(r) for i in invs)):
                out.append(r)
        return out

    def settle(self, v, invs, rate, mtype, conf, reason, pass_no, part_amount=None):
        v.st = True
        for inv in invs:
            alloc = part_amount if part_amount is not None else inv.remaining(rate)
            inv.paid += alloc
            if rate is not None:
                inv.rate = rate
            if v.party not in self.rates:
                pass
            self.link(("sap", inv.id), ("tally", v.id), mtype, conf, reason, pass_no, round(alloc, 2))

    def try_reference(self, v, fuzzy, pass_no):
        typ = self.inv_type(v)
        invs, marks = [], []
        for ref in v.refs:
            found = self.candidates_for_ref(v, ref, typ)
            if len(found) == 1:
                invs.append(found[0])
                continue
            if found or not fuzzy:
                return False
            near = [i for i in self.invoices if i.party == v.party and i.type == typ and i.ref
                    and i.ref["kind"] == ref["kind"] and self.near_ref(ref, i.ref)
                    and i.paid + TOL < i.exp(min(RATES))]
            if len(near) != 1:
                return False
            invs.append(near[0])
            marks.append((ref["raw"], near[0]))
        invs = list(dict.fromkeys(invs))
        if not invs:
            return False
        if fuzzy and not marks:
            return False
        mtype, conf = ("fuzzy", 0.75) if marks else ("exact", 1.0)
        label = ", ".join(i.ref["raw"] if i.ref else i.id for i in invs)
        reason = ("Reference %s in narration" % label) if not marks else \
            "Mistyped reference %s matched to %s by amount" % (", ".join(m[0] for m in marks), label)
        if v.part and len(invs) == 1:
            inv = invs[0]
            rates = self.rate_options(v.party)
            room = max(inv.remaining(r) for r in rates)
            if v.amount <= room + TOL:
                rate = rates[0] if len(rates) == 1 else None
                if inv.paid == 0 and rate is not None:
                    frac = round(v.amount / inv.exp(rate), 2)
                    if frac < 0.95:
                        self.fractions.add(frac)
                        self.part_tol = max(self.part_tol, min(abs(v.amount - frac * inv.exp(rate)), 100.0))
                self.settle(v, invs, rate, mtype, conf, reason + "; part payment", pass_no, part_amount=v.amount)
                self.record_marks(v, marks)
                return True
            return False
        fit = self.fit_full(v, invs)
        if not fit and v.id in self.bank_amount:
            # the voucher amount was mistyped: the bank line it was linked to shows the real amount
            fit = self.fit_full(v, invs, self.bank_amount[v.id])
        if len(fit) != 1:
            return False
        self.settle(v, invs, fit[0], mtype, conf, reason, pass_no)
        self.record_marks(v, marks)
        return True

    def record_marks(self, v, marks):
        for raw, inv in marks:
            self.mistyped.append((v.id, raw, inv.id, inv.ref["raw"] if inv.ref else ""))

    @staticmethod
    def near_ref(a, b):
        """Same base key (period differs) or a one-character difference in the number."""
        if a["base_key"] == b["base_key"]:
            return a["key"] != b["key"]
        if a["prefix"] == b["prefix"] and a["period"] == b["period"] and len(a["number"]) == len(b["number"]):
            return sum(x != y for x, y in zip(a["number"], b["number"])) == 1
        return False

    def sap_vouchers(self, only=None):
        return [v for v in self.vouchers if not v.dup and not v.is_journal and v.party and not v.st
                and not v.ambiguous and (only is None or v.id in only)]

    def pass8(self, only=None):
        for v in self.sap_vouchers(only):
            typ = self.inv_type(v)
            rates = self.rate_options(v.party)
            vdate = v.date
            pool = [i for i in self.invoices if i.party == v.party and i.type == typ and i.date <= vdate
                    and i.paid + TOL < i.exp(max(RATES))]
            pool.sort(key=lambda i: (abs((_d(vdate) - _d(i.date)).days), i.id))
            fits = []
            for i in pool:      # a single invoice may be any open one, however old
                for r in rates:
                    if i.paid + TOL < i.exp(r) and _fits(v.amount, i.remaining(r)):
                        fits.append(((i,), r))
            if not fits:
                pool = pool[:MAX_POOL]
                for k in range(2, MAX_SUBSET + 1):
                    for combo in itertools.combinations(pool, k):
                        for r in rates:
                            if all(i.paid + TOL < i.exp(r) for i in combo) and _fits(
                                    v.amount, sum(i.remaining(r) for i in combo)):
                                fits.append((combo, r))
            if fits:
                rate_set = {r for _, r in fits}
                if len(rate_set) == 1 and len(fits) == 1:
                    combo, r = fits[0]
                    self.settle(v, list(combo), r, "fuzzy", 0.85,
                                "Party, amount (net of TDS) and date", 8)
                else:
                    for combo, _ in fits:
                        for i in combo:
                            self.review(("sap", i.id), ("tally", v.id), 8, "Several invoice sets fit this voucher")
                    v.st = True
                continue
            hit = []
            for i in pool:
                if i.paid > 0:
                    continue
                for r in rates:
                    for f in self.fractions:
                        if _fits(v.amount, f * i.exp(r), self.part_tol + 0.01):
                            hit.append((i, r))
            if len({i.id for i, _ in hit}) == 1 and len({r for _, r in hit}) == 1:
                i, r = hit[0]
                self.settle(v, [i], r, "fuzzy", 0.7, "Party, amount (net of TDS) and date; part payment", 8,
                            part_amount=v.amount)
            elif hit:
                for i, _ in hit:
                    self.review(("sap", i.id), ("tally", v.id), 8, "Several invoices fit this part payment")
                v.st = True

    def pass6(self, only=None):
        if only is None:
            self.learn_rates()
        for v in self.sap_vouchers(only):
            if v.refs:
                self.try_reference(v, False, 6)

    def pass7(self, only=None):
        for v in self.sap_vouchers(only):
            if v.refs:
                self.try_reference(v, True, 7)


    # ------------------------------------------------------------------ part A follow-ups
    @staticmethod
    def voucher_order(v):
        nums = re.findall(r"[0-9]+", v.id)
        return (re.sub(r"[0-9]+", "", v.id), int(nums[-1]) if nums else 0, v.id)

    def mismatch_note(self, v, b):
        diff = round(abs(v.amount - b.amount), 2)
        if v.side == "in" and b.amount < v.amount:
            return "Bank credit is Rs %.2f less than the voucher: customer's bank deducted charges" % diff
        return "Voucher says %.2f, bank %s %.2f" % (v.amount, "paid" if b.side == "out" else "credited", b.amount)

    def leftovers(self):
        vs = [v for v in self.vouchers if not v.dup and not v.is_journal and v.party and not v.tb]
        bs = [b for b in self.banks if not b.dup and not b.done and b.party]
        return vs, bs

    def a1_receipt_window(self):
        """Receipts: exact party and amount, unique candidate, bank date 7 days before to 1 day after."""
        vs, bs = self.leftovers()
        cand = {}
        for v in vs:
            if v.side != "in":
                continue
            cand[v.id] = [b for b in bs if b.side == "in" and b.party == v.party
                          and _fits(b.amount, v.amount, EXACT) and -7 <= (_d(b.date) - _d(v.date)).days <= 1]
        count = {}
        for lst in cand.values():
            for b in lst:
                count[b.id] = count.get(b.id, 0) + 1
        for v in vs:
            lst = cand.get(v.id, [])
            if len(lst) == 1 and count[lst[0].id] == 1:
                b = lst[0]
                v.tb = b.done = True
                self.link(("tally", v.id), ("bank", b.id), "fuzzy", 0.75,
                          "Same amount and party; bank date outside the usual window", "A1")

    def a2_group_differs(self):
        """Several vouchers of one party against one bank line whose amount differs slightly from their sum."""
        vs, bs = self.leftovers()
        found = {}
        for b in bs:
            if b.done:
                continue
            lo, hi = (-7, 1) if b.side == "in" else PAY_WINDOW
            pool = [v for v in vs if not v.tb and v.party == b.party and v.side == b.side
                    and lo <= (_d(b.date) - _d(v.date)).days <= hi]
            pool.sort(key=lambda v: (abs((_d(b.date) - _d(v.date)).days), v.id))
            pool = pool[:MAX_POOL]
            fits = []
            for k in range(2, MAX_SUBSET + 1):
                for combo in itertools.combinations(pool, k):
                    total = sum(v.amount for v in combo)
                    if abs(total - b.amount) <= MAX_DIFF * total:
                        fits.append(combo)
            if len(fits) == 1:
                found[b.id] = (b, fits[0])
        used = {}
        for bid, (b, combo) in found.items():     # a voucher may belong to only one group
            for v in combo:
                used[v.id] = used.get(v.id, 0) + 1
        for bid in sorted(found):
            b, combo = found[bid]
            if any(used[v.id] > 1 for v in combo):
                continue
            combo = sorted(combo, key=self.voucher_order)
            total = round(sum(v.amount for v in combo), 2)
            b.done = True
            for v in combo:
                v.tb = True
                self.link(("tally", v.id), ("bank", b.id), "fuzzy", 0.7,
                          "One bank line for several vouchers; amounts differ slightly", "A2")
            word = "paid" if b.side == "out" else "credited"
            note = "%s total %.2f, bank %s %.2f" % (" + ".join(v.id for v in combo), total, word, b.amount)
            self.mismatches.append((combo[0].id, b.id, total, b.amount, round(total - b.amount, 2), note))
            self.a2_groups.append((b.id, [v.id for v in combo]))

    def a3_wrong_side(self):
        """A voucher typed on the wrong side: the bank shows the opposite direction for the same amount."""
        vtypes = {}
        for inv in self.invoices:
            vtypes.setdefault(inv.party, set()).add(inv.type)
        vs, bs = self.leftovers()
        cand = {}
        for v in vs:
            kinds = vtypes.get(v.party, set())
            wrong = (v.side == "in" and kinds == {"Purchase"}) or (v.side == "out" and kinds == {"Sales"})
            if not wrong:
                continue
            cand[v.id] = [b for b in bs if b.side != v.side and b.party == v.party
                          and _fits(b.amount, v.amount, EXACT) and self.window_ok(v, b)]
        count = {}
        for lst in cand.values():
            for b in lst:
                count[b.id] = count.get(b.id, 0) + 1
        flipped = set()
        for v in vs:
            lst = cand.get(v.id, [])
            if len(lst) != 1 or count[lst[0].id] != 1:
                continue
            b = lst[0]
            v.tb = b.done = True
            self.link(("tally", v.id), ("bank", b.id), "fuzzy", 0.7,
                      "Same amount and party; voucher recorded on the opposite side to the bank", "A3")
            was = "receipt" if v.side == "in" else "payment"
            shows = "debit" if b.side == "out" else "credit"
            self.mismatches.append((v.id, b.id, v.amount, b.amount, 0.0,
                                    "Recorded as a %s; the bank shows a %s of the same amount" % (was, shows)))
            self.a3_pairs.append((v.id, b.id))
            for key in [k for k in self.links if k[0] == "sap" and k[3] == v.id]:
                inv = next(i for i in self.invoices if i.id == key[1])
                inv.paid = max(inv.paid - (self.links[key]["allocated"] or 0.0), 0.0)
                del self.links[key]
            v.st = False
            v.eff_side = b.side
            flipped.add(v.id)
        if flipped:
            self.pass6(flipped)
            self.pass7(flipped)
            self.pass8(flipped)

    def pass8b_tenths(self):
        """A4: first parts of 0.1 to 0.9 of the cash due, rounded to the 100 rupees; unique candidates only."""
        tenths = [round(0.1 * k, 1) for k in range(1, 10)]
        for v in self.sap_vouchers():
            typ = self.inv_type(v)
            rates = self.rate_options(v.party)
            pool = [i for i in self.invoices if i.party == v.party and i.type == typ and i.date <= v.date
                    and i.paid == 0 and i.exp(max(RATES)) > TOL]
            hit = []
            for i in pool:
                for r in rates:
                    for f in tenths:
                        if _fits(v.amount, f * i.exp(r), 50.0 + TOL):
                            hit.append((i, r, f))
            ids = {i.id for i, _, _ in hit}
            if len(hit) == 1 or (len(ids) == 1 and len({r for _, r, _ in hit}) == 1):
                i, r, f = hit[0]
                self.settle(v, [i], r, "fuzzy", 0.65, "Party and amount are %.1f of the cash due; part payment" % f,
                            "A4", part_amount=v.amount)
            elif hit:
                for i in ids:
                    self.review(("sap", i), ("tally", v.id), "A4", "Several invoices fit this part payment")
                v.st = True

    def report_opposite(self):
        for v in self.vouchers:
            if v.dup or v.tb:
                continue
            for b in self.banks:
                if b.dup or b.done or b.side == v.side or not _fits(b.amount, v.amount, EXACT):
                    continue
                if abs((_d(b.date) - _d(v.date)).days) <= 6:
                    self.opposite.append((v.id, b.id, v.amount))

    def invoice_cash(self):
        """(document_no, rate, cash due) for every invoice that has links; the rate is the one used when linking."""
        out = []
        for inv in self.invoices:
            if inv.paid <= 0:
                continue
            rate = inv.rate
            if rate is None and inv.party in self.rates:
                rate = self.rates[inv.party][0]
            if rate is None:
                fit = [r for r in RATES if _fits(inv.paid, inv.exp(r))]
                rate = fit[0] if len(fit) == 1 else None
            out.append((inv.id, rate, inv.exp(rate) if rate is not None else None))
        return out

    # ------------------------------------------------------------------ run
    def run(self):
        self.pass1_duplicates()
        self.pass2_exact()
        self.pass3_journals()
        self.pass4_nonparty()
        self.pass5_differ()
        self.pass6()
        self.pass7()
        self.pass8()
        self.a1_receipt_window()
        self.a2_group_differs()
        self.a3_wrong_side()
        self.pass8b_tenths()
        self.pass8()
        self.report_opposite()
        return self

    def save(self):
        conn = self.conn
        for t in TABLES:
            conn.execute("DROP TABLE IF EXISTS %s" % t)
        conn.executescript(DERIVED)
        conn.executemany("INSERT INTO links VALUES (?,?,?,?,?,?,?,?,?)", [
            (k[0], k[1], k[2], k[3], d["match_type"], d["confidence"], d["reason"], d["pass_no"], d["allocated"])
            for k, d in sorted(self.links.items())])
        conn.executemany("INSERT INTO review_candidates VALUES (?,?,?,?,?,?)", [
            (k[0], k[1], k[2], k[3], d["pass_no"], d["reason"]) for k, d in sorted(self.reviews.items())
            if k not in self.links])
        conn.executemany("INSERT INTO duplicates VALUES (?,?,?)", self.duplicates)
        conn.executemany("INSERT INTO amount_mismatches VALUES (?,?,?,?,?,?)", self.mismatches)
        conn.executemany("INSERT OR IGNORE INTO opposite_pairs VALUES (?,?,?)", self.opposite)
        conn.executemany("INSERT OR IGNORE INTO mistyped_refs VALUES (?,?,?,?)", self.mistyped)
        conn.executemany("INSERT INTO invoice_cash VALUES (?,?,?)", self.invoice_cash())
        conn.executemany("INSERT INTO party_rates VALUES (?,?,?)",
                         [(p, r[0], r[1]) for p, r in sorted(self.rates.items())])
        conn.commit()


def reconcile(conn):
    """Run every pass and store the results in the derived tables; returns the Recon object."""
    recon = Recon(conn).run()
    recon.save()
    return recon


MATCH_COLUMNS = ["match_id", "left_source", "left_id", "right_source", "right_id",
                 "match_type", "confidence", "reason"]


def write_matches(conn, path):
    """Write matches.csv from the derived tables; all links of one payment share a match_id."""
    rows = [(a, b, c, d, t, conf, reason) for a, b, c, d, t, conf, reason in conn.execute(
        "SELECT left_source, left_id, right_source, right_id, match_type, confidence, reason FROM links")]
    firm = len(rows)
    rows += [(a, b, c, d, "review", REVIEW_CONF, reason) for a, b, c, d, reason in conn.execute(
        "SELECT left_source, left_id, right_source, right_id, reason FROM review_candidates")]
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, r in enumerate(rows):
        # review links form their own groups, apart from firm ones
        tag = "f" if i < firm else "r"
        a, b = (tag, r[0], r[1]), (tag, r[2], r[3])
        parent[find(a)] = find(b)
    groups = {}
    for i, r in enumerate(rows):
        tag = "f" if i < firm else "r"
        groups.setdefault(find((tag, r[0], r[1])), []).append(r)
    ordered = sorted(groups.values(), key=lambda g: min((x[0], x[1], x[2], x[3]) for x in g))
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(MATCH_COLUMNS)
        for n, grp in enumerate(ordered, 1):
            for r in sorted(grp):
                w.writerow(["M%05d" % n, r[0], r[1], r[2], r[3], r[4], r[5], r[6]])
