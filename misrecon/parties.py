"""Resolve Tally ledger names and bank descriptions to SAP parties by name closeness."""
import re

from misrecon.refs import split_bank_tail

_HON = ("sri", "shri")
_CANON = {"private": "pvt", "limited": "ltd"}
_SPLIT = re.compile(r"[^a-z0-9]+")
_P_BRACKET = re.compile(r"\(\s*p\s*\)")
_BANK_STRUCT = re.compile(r"^[A-Za-z ]+-[A-Za-z0-9]+-(.+)$", re.S)
_STOP = ("and", "pvt", "ltd", "llp")

THRESHOLD = 0.45        # minimum closeness to call a name a party
TIE_MARGIN = 0.03       # parties within this of the best score are tied (ambiguous)
INPUT_SHARE = 0.7       # share of the score denominator taken by the input words
HEAD_WEIGHT = 3.0
HON_WEIGHT = 0.5
ACRONYM_SIM = 0.9
TRUNCATED_SIM = 0.85


def _tokens(text):
    """Lower-case word tokens: '&' becomes 'and', punctuation is dropped, suffix spellings unified."""
    words = _SPLIT.split(_P_BRACKET.sub(" pvt ", text.lower()).replace("&", " and "))
    return [_CANON.get(w, w) for w in words if w]


def _split_honorific(tokens):
    """Return (core tokens, honorific position) where position is '', 'lead' or 'end'."""
    if len(tokens) > 1 and tokens[0] in _HON:
        return tokens[1:], "lead"
    if len(tokens) > 1 and tokens[-1] in _HON:
        return tokens[:-1], "end"
    return tokens, ""


def _weights(tokens, partial_last=False):
    """Importance of each token: the head counts most, suffix and 'and' count little."""
    out = []
    n = len(tokens)
    for i, t in enumerate(tokens):
        prev = tokens[i - 1] if i else ""
        if i == 0:
            w = HEAD_WEIGHT
        elif t == "and":
            w = 0.3
        elif t == "pvt":
            w = 0.5
        elif t == "ltd":
            w = 0.5 if prev == "pvt" else 1.0
        elif (partial_last and i == n - 1 and prev == "pvt"
              and ("ltd".startswith(t) or "limited".startswith(t))):
            w = 0.5
        else:
            w = 1.0
        out.append(w)
    return out


def _sim(t, s, final):
    """Similarity of input word t to SAP word s (1.0 exact; the last input word may be cut off)."""
    if t == s:
        return 1.0
    if final:
        spellings = {"pvt": ("pvt", "private"), "ltd": ("ltd", "limited")}.get(s, (s,))
        if any(sp.startswith(t) for sp in spellings):
            return TRUNCATED_SIM
    if not (t.isalpha() and s.isalpha()):
        return 0.0
    lt, ls = len(t), len(s)
    if lt >= 3 and ls > lt and s.startswith(t):
        return 0.6 + 0.3 * lt / ls
    if ls >= 3 and lt > ls and t.startswith(s):
        return 0.7
    cp = 0
    while cp < min(lt, ls) and t[cp] == s[cp]:
        cp += 1
    shorter = min(lt, ls)
    if cp >= 3 and cp / shorter >= 0.5:
        return 0.5 + 0.3 * cp / shorter
    return 0.0


class _Party(object):
    def __init__(self, pid, name):
        self.id = pid
        self.name = name
        core, pos = _split_honorific(_tokens(name))
        self.tokens = core
        self.hon = pos == "lead"
        self.weights = _weights(core)
        self.total = sum(self.weights) + (HON_WEIGHT if self.hon else 0.0)


def _score(tokens, hon_pos, party):
    """Weighted closeness between input tokens and a party (1.0 only for an equivalent name)."""
    if tokens == party.tokens and hon_pos != "end" and (hon_pos == "lead") == party.hon:
        return 1.0
    n, m = len(tokens), len(party.tokens)
    s_tok, s_w = party.tokens, party.weights
    t_w = _weights(tokens, partial_last=True)
    neg = float("-inf")
    best = [[neg] * (m + 1) for _ in range(n + 1)]
    best[1][1] = min(t_w[0], s_w[0])
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cur = best[i][j]
            if cur == neg:
                continue
            if i < n and cur > best[i + 1][j]:
                best[i + 1][j] = cur
            if j < m and cur > best[i][j + 1]:
                best[i][j + 1] = cur
            if i < n and j < m:
                g = cur + min(t_w[i], s_w[j]) * _sim(tokens[i], s_tok[j], i == n - 1)
                if g > best[i + 1][j + 1]:
                    best[i + 1][j + 1] = g
            if i < n:
                t = tokens[i]
                k = len(t)
                if 2 <= k <= 4 and t.isalpha() and j + k <= m and all(
                        s_tok[j + x][0] == t[x] for x in range(k)):
                    g = cur + min(t_w[i], sum(s_w[j:j + k])) * ACRONYM_SIM
                    if g > best[i + 1][j + k]:
                        best[i + 1][j + k] = g
    matched = best[n][m] + (HON_WEIGHT if hon_pos == "lead" and party.hon else 0.0)
    # Words in the input that match nothing count against a party more than SAP words that were
    # left out: ledgers shorten names far more often than they add words.
    t_total = sum(t_w) + (HON_WEIGHT if hon_pos else 0.0)
    return min(matched / (INPUT_SHARE * t_total + (1.0 - INPUT_SHARE) * party.total), 0.999)


def _align(tokens, s_tok):
    """Re-space input words to the party's spacing: merge words that join into a party word, split words that
    equal several consecutive party words. The last words may join into a cut-off start of a party word."""
    known = set(s_tok)
    out, i, n = [], 0, len(tokens)
    while i < n:
        t = tokens[i]
        if t in known:
            out.append(t)
            i += 1
            continue
        step = 0
        for k in (3, 2):
            if i + k <= n:
                c = "".join(tokens[i:i + k])
                if c in known or (i + k == n and len(c) >= 4 and any(
                        w.startswith(c) and len(w) > len(c) for w in s_tok)):
                    out.append(c)
                    step = k
                    break
        if not step:
            for j in range(len(s_tok)):
                for k in (2, 3, 4):
                    if j + k <= len(s_tok) and "".join(s_tok[j:j + k]) == t:
                        out.extend(s_tok[j:j + k])
                        step = 1
                        break
                if step:
                    break
        if not step:
            out.append(t)
            step = 1
        i += step
    return out


def _supported(tokens, party, head_n=1):
    """True when most of the input's words after the first (ignoring suffix words) relate to a party word."""
    cut = ("and", "pvt", "private", "ltd", "limited", "llp")
    rest = [(t, i == len(tokens) - 1) for i, t in enumerate(tokens) if i >= head_n and t not in _STOP
            and not (i == len(tokens) - 1 and any(w.startswith(t) for w in cut))]
    words = [w for w in party.tokens[1:] if w not in _STOP]
    if not rest or not words:
        return True
    ok = 0
    for t, final in rest:
        if any(_sim(t, w, final) > 0 for w in words) or _acronym_of(t, words):
            ok += 1
    return ok * 2 > len(rest)


def _acronym_of(t, words):
    """True when t (2 to 4 letters) is the initials of consecutive words."""
    k = len(t)
    if not (2 <= k <= 4 and t.isalpha()):
        return False
    return any(all(words[j + x][0] == t[x] for x in range(k)) for j in range(len(words) - k + 1))


def _bank_name(text):
    """The NAME part of a bank description, without mode/code prefix or trailing reference."""
    t = text.strip()
    m = _BANK_STRUCT.match(t)
    if m:
        t = m.group(1)
    parts, _ = split_bank_tail(t.split())
    return " ".join(parts)


class PartyResolver(object):
    """Maps names to SAP parties. All SAP parties are read once, at construction."""

    def __init__(self, conn):
        names = {}
        rows = conn.execute("SELECT DISTINCT party_id, party_name FROM sap_invoices").fetchall()
        for pid, name in rows:
            if pid is None or name is None or not str(pid).strip() or not str(name).strip():
                continue
            if pid not in names or name < names[pid]:
                names[pid] = name
        self._by_head = {}
        for pid in sorted(names):
            party = _Party(pid, names[pid])
            if party.tokens:
                for k in (1, 2, 3):
                    key = "".join(party.tokens[:k])
                    group = self._by_head.setdefault(key, [])
                    if party not in group:
                        group.append(party)

    def resolve(self, text, source):
        """Resolve a Tally ledger name (source 'tally') or bank description (source 'bank')."""
        if source not in ("tally", "bank"):
            raise ValueError("unknown source: %r" % (source,))
        if not isinstance(text, str) or not text.strip():
            raise ValueError("text must be a non-empty string")
        name = _bank_name(text) if source == "bank" else text
        tokens, hon_pos = _split_honorific(_tokens(name))
        scored = []
        cands = {}
        for k in (1, 2, 3):
            for party in self._by_head.get("".join(tokens[:k]), []) if len(tokens) >= k else []:
                cands[party.id] = party
        for pid in sorted(cands):
            party = cands[pid]
            aligned = _align(tokens, party.tokens)
            score = _score(aligned, hon_pos, party)
            head_n = next((k for k in (1, 2, 3) if "".join(party.tokens[:k]) == tokens[0]), 1)
            if score >= THRESHOLD and _supported(aligned, party, head_n):
                scored.append((score, party))
        if not scored:
            return {"party_id": None, "party_name": None, "confidence": 0.0,
                    "ambiguous": False, "candidates": []}
        scored.sort(key=lambda sp: (-sp[0], sp[1].id))
        best = scored[0][0]
        candidates = [{"party_id": p.id, "party_name": p.name, "score": s} for s, p in scored[:3]]
        tied = [1 for s, _ in scored if best - s < TIE_MARGIN]
        if len(tied) > 1:
            return {"party_id": None, "party_name": None, "confidence": float(best),
                    "ambiguous": True, "candidates": candidates}
        top = scored[0][1]
        return {"party_id": top.id, "party_name": top.name, "confidence": float(best),
                "ambiguous": False, "candidates": candidates}
