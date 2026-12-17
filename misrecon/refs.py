"""Parsing of invoice / bill references found in Tally narrations and bank descriptions."""
import re

_SEP = r"[ \-/._]"
_INVOICE = re.compile(
    r"inv(?:oice)?\.?(?:" + _SEP + r"*no\b\.?)?" + _SEP + r"*([0-9]+)", re.I | re.A)
_BILL = re.compile(
    r"([A-Za-z]+)" + _SEP + r"*([0-9]+)(?:" + _SEP + r"+([0-9]{2})" + _SEP + r"+([0-9]{2}))?", re.A)
_CUE = re.compile(
    r"\b(invoice|inv|bill\s+no|bill)\b\.?(?:\s+no\b\.?)?[\s:#\-]*([A-Za-z0-9/_.\-]+)?", re.I | re.A)
_BANK_REF = re.compile(r"([A-Za-z]{2,5})-([0-9]+)", re.A)


def _make(kind, prefix, number, period, raw):
    """Build a reference dict."""
    key = number if kind == "invoice" else prefix + number + (period or "")
    base = number if kind == "invoice" else prefix + number
    return {"raw": raw, "kind": kind, "prefix": prefix, "number": number,
            "period": period, "key": key, "base_key": base}


def parse_reference(token):
    """Parse one bare reference token into a dict, or return None if it is not a reference."""
    if not isinstance(token, str):
        raise ValueError("token must be a string")
    raw = token.strip().rstrip(",.").strip()
    if not raw:
        return None
    if _MONTH_YEAR.fullmatch(raw):
        return None
    m = _INVOICE.fullmatch(raw)
    if m:
        return _make("invoice", "", m.group(1), None, raw)
    m = _BILL.fullmatch(raw)
    if m:
        period = (m.group(3) + m.group(4)) if m.group(3) else None
        return _make("bill", m.group(1).upper(), m.group(2), period, raw)
    return None


def _narration_refs(text):
    out = []
    for m in _CUE.finditer(text):
        chunk = (m.group(2) or "").rstrip(".,")
        if not chunk:
            continue
        cue = m.group(1).lower()
        ref = None
        if chunk.isdigit() and cue in ("inv", "invoice"):
            ref = _make("invoice", "", chunk, None, chunk)
        else:
            ref = parse_reference(chunk)
        if ref is not None:
            out.append(ref)
    return out


_STRUCT = re.compile(r"^[A-Za-z]+(?: [A-Za-z]+)*-[A-Za-z0-9]*[0-9][A-Za-z0-9]*-(.*)$", re.S)
_MONTH_YEAR = re.compile(r"(?i)(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[-/ ]?(?:[0-9]{2}|[0-9]{4})")
_B_INV = re.compile(r"(?i)inv(?:[-/.]?)([0-9]{1,5})")
_B_HYPHEN = re.compile(r"([A-Za-z]{2,5})-([0-9]{1,5})")
_B_SLASH = re.compile(r"([A-Za-z]{2,5})/([0-9]{1,5})(?:/([0-9]{2})-([0-9]{2}))?")
_B_GLUED = re.compile(r"([A-Za-z]{2,5})([0-9]{1,5})")
_B_NUMBER = re.compile(r"[0-9]{1,5}")
_B_FRAGMENT = re.compile(r"[0-9/\-]*[/\-][0-9/\-]*")


def _bank_token(tok):
    """Classify one bank-tail token: ('ref', kind, prefix, number, period), 'num', 'cue' or 'skip'; None if not tail-like."""
    low = tok.lower()
    if low == "part":
        return "skip"
    if low == "inv":
        return "cue"
    if _MONTH_YEAR.fullmatch(tok):
        return "skip"
    m = _B_INV.fullmatch(tok)
    if m:
        return ("ref", "invoice", "", m.group(1), None)
    for rx in (_B_HYPHEN, _B_SLASH, _B_GLUED):
        m = rx.fullmatch(tok)
        if m:
            period = (m.group(3) + m.group(4)) if rx is _B_SLASH and m.group(3) else None
            return ("ref", "bill", m.group(1).upper(), m.group(2), period)
    if _B_NUMBER.fullmatch(tok):
        return "num"
    if _B_FRAGMENT.fullmatch(tok):
        return "skip"
    return None


def split_bank_tail(tokens):
    """Split a token list into (name tokens, reference tokens): the tail is the run of reference-like tokens at the end."""
    k = len(tokens)
    while k > 0 and _bank_token(tokens[k - 1]) is not None:
        k -= 1
    return tokens[:k], tokens[k:]


def _bank_refs(text):
    m = _STRUCT.match(text.strip())
    if not m:
        return []
    _, tail = split_bank_tail(m.group(1).split())
    out = []
    prev = None
    for tok in tail:
        c = _bank_token(tok)
        if c in ("skip", "cue"):
            continue
        if c == "num":
            if prev is not None and prev[0] == "bill":
                c = ("ref", "bill", prev[1], tok, None)
            else:
                c = ("ref", "invoice", "", tok, None)
        out.append(_make(c[1], c[2], c[3], c[4], tok))
        prev = (c[1], c[2])
    return out


def extract_references(text, source):
    """Return the references in a Tally narration ("narration") or bank description ("bank")."""
    if source not in ("narration", "bank"):
        raise ValueError("unknown source: %r" % (source,))
    if not isinstance(text, str):
        raise ValueError("text must be a string")
    if not text.strip():
        return []
    found = _narration_refs(text) if source == "narration" else _bank_refs(text)
    seen, out = set(), []
    for ref in found:
        if ref["key"] not in seen:
            seen.add(ref["key"])
            out.append(ref)
    return out
