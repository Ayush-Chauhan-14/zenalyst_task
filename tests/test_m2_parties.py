# tests/test_m2_parties.py
import itertools
import random
import unittest

from misrecon.ingest import init_db
from misrecon.parties import PartyResolver

# --------------------------------------------------------------------------- fixture words
# Every name below is invented for these tests.
PLAIN_HEADS = ["Zorvane", "Kelvora", "Tavrik", "Dunvash", "Quillen", "Brivano", "Nilvera", "Ostrelo",
               "Pelmora", "Sabrenko", "Tessarin", "Umbrelo", "Vornish", "Wexmoor", "Yoltrane",
               "Zinthor", "Plendrix", "Rovenna"]
CORES = ["Hardware", "Cements", "Steel", "Timber", "Textiles", "Plastics", "Ceramics", "Foods",
         "Motors", "Pumps", "Cables", "Glass", "Paper", "Rubber", "Tiles", "Bricks"]
TAILS = ["Stores", "Supplies", "Works", "Hire", "Equipment"]
SUFFIXES = ["Pvt Ltd", "Private Limited", "Ltd", "Limited", "LLP"]

SUFFIX_GROUP = {"Pvt Ltd": 1, "Pvt. Ltd.": 1, "Private Limited": 1, "Pvt Limited": 1, "Private Ltd": 1,
                "Ltd": 2, "Limited": 2, "Ltd.": 2, "LLP": 3}
SUFFIX_CHANGES = {
    "Pvt Ltd": ["Private Limited", "Pvt. Ltd.", "Pvt Limited", "Ltd", "Limited"],
    "Private Limited": ["Pvt Ltd", "Pvt. Ltd.", "Private Ltd", "Ltd", "Limited"],
    "Ltd": ["Limited", "Ltd.", "Pvt Ltd", "Private Limited"],
    "Limited": ["Ltd", "Ltd.", "Pvt Ltd", "Private Limited"],
    "LLP": ["Pvt Ltd", "Limited"],
}
DOTTED = {"Pvt Ltd": "Pvt. Ltd.", "Private Limited": "Private Limited.", "Ltd": "Ltd.",
          "Limited": "Limited.", "LLP": "LLP."}
ABBR = {"Developers": ["Dev.", "Dev"], "Educational": ["Edu", "Edu."], "Laboratories": ["Labs", "Lab"],
        "Sanitaryware": ["Sanitary"], "Painting": ["Painters"], "Fabrication": ["Fabricators"],
        "Technologies": ["Tech"], "Pharmaceuticals": ["Pharma"], "Manufacturing": ["Manufacturers"],
        "Printing": ["Printers"], "Chemicals": ["Chem"]}
ACRONYMS = [(("Ready", "Mix", "Concrete"), "RMC"), (("Owners", "Association"), "OA"),
            (("Residents", "Welfare", "Association"), "RWA"), (("Cold", "Storage", "Facility"), "CSF")]

# spacing: adjacent words written as one, compound words split in two
MERGES = {("Sand", "Blasting"): "Sandblasting", ("Water", "Proofing"): "Waterproofing",
          ("Steel", "Work"): "Steelwork", ("Bore", "Well"): "Borewell", ("Fly", "Ash"): "Flyash",
          ("Road", "Ways"): "Roadways", ("Green", "House"): "Greenhouse", ("Ready", "Mix"): "Readymix"}
SPLITS = {"Earthworks": ["Earth", "Works"], "Waterproofing": ["Water", "Proofing"],
          "Sandstone": ["Sand", "Stone"], "Steelwork": ["Steel", "Work"], "Hardboard": ["Hard", "Board"],
          "Greenhouse": ["Green", "House"], "Roadways": ["Road", "Ways"], "Woodcraft": ["Wood", "Craft"],
          "Brickwork": ["Brick", "Work"], "Pipeline": ["Pipe", "Line"]}
# words that appear in no SAP name, abbreviation, stem or acronym
UNRELATED = [("Properties", "Holidays", "Travel"), ("Orchards", "Gallery", "Studios"),
             ("Pottery", "Boutique", "Cinema"), ("Bakery", "Florist", "Laundry"),
             ("Salon", "Tailoring", "Rentals")]
UNRELATED_SPACING = ["Movers", "Holidays", "Orchards", "Gallery", "Studios", "Rentals"]
# reference tails of bank descriptions: (P prefix, a, b, c numbers, R period)
TAIL_FIXTURES = [("QZV", "710", "874", "2140", "26-27"), ("DRKL", "812", "907", "2275", "25-26"),
                 ("MBN", "45", "123", "60", "27-28")]
TAIL_BUILDERS = [
    lambda P, a, b, c, R: "%s-%s" % (P, a),
    lambda P, a, b, c, R: "%s/%s/%s" % (P, a, R),
    lambda P, a, b, c, R: "%s%s" % (P, a),
    lambda P, a, b, c, R: "INV%s" % a,
    lambda P, a, b, c, R: "INV %s INV %s" % (a, b),
    lambda P, a, b, c, R: "INV%s INV-%s INV-%s" % (a, b, c),
    lambda P, a, b, c, R: "%s/%s/%s %s-%s" % (P, a, R, P, b),
    lambda P, a, b, c, R: "%s-%s %s/%s/%s" % (P, a, P, b, R),
    lambda P, a, b, c, R: "%s%s %s/%s/%s" % (P, a, P, b, R),
    lambda P, a, b, c, R: "%s/%s/%s %s" % (P, a, R, b),
    lambda P, a, b, c, R: "INV %s %s" % (a, b),
    lambda P, a, b, c, R: "%s INV%s" % (a, b),
    lambda P, a, b, c, R: "INV-%s PART" % a,
    lambda P, a, b, c, R: "%s PART" % a,
    lambda P, a, b, c, R: "INV-%s %s" % (a, b),
    lambda P, a, b, c, R: "-27 %s%s" % (P, a),
    lambda P, a, b, c, R: "/26-27",
    lambda P, a, b, c, R: "2/26-27",
    lambda P, a, b, c, R: "/859/26-27",
]

UNKNOWN_HEADS = ["Qwertyl", "Grindlow", "Mopstead", "Yuvelka", "Frondish"]
NON_PARTY_LEDGERS = ["Staff Welfare Payable", "Telephone Expense", "Interest on Term Deposit",
                     "Office Rent - Bandra", "Bank Charges", "Salary Payable", "Loan from Director",
                     "TDS Payable", "GST Input Credit", "Electricity Expenses", "Sundry Creditors",
                     "Round Off"]
UNMATCHED_BANK_NAMES = ["ZXQV UNKNOWN COLLECTIVE", "MOPSTEAD VENTURES", "FRONDISH BAKERY",
                        "YUVELKA GALLERY", "GRINDLOW ORCHARDS"]
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]

BLANK_TEXTS = [None, "", " ", "   ", "\t", "\n", " \t \n", "\r\n"]
BAD_SOURCES = ["sap", "narration", "ledger", "", None, "tallyy", "banks"]
RESULT_KEYS = {"party_id", "party_name", "confidence", "ambiguous", "candidates"}
CAND_KEYS = {"party_id", "party_name", "score"}

SHAPES = ["NEFT CR", "RTGS CR", "NEFT DR", "RTGS DR", "CHQ PAID", "CLG CR"]
BANK_PREFIXES = ["KARB", "UBIN", "SBXY", "PNBZ", "HDXC", "ICIX"]
REFS = ["VST-710", "INV-2113", "SBC-887", "AB-1", "XYZQ-90412", "INV-45"]

_DOC = itertools.count(1)
INSERT_SQL = ("INSERT INTO sap_invoices (document_no, posting_date, doc_type, party_id, party_name, "
              "reference, net_amount, gst_amount, gross_amount, due_date) "
              "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)")


# --------------------------------------------------------------------------- parties
class Party(object):
    def __init__(self, pid, head, words=(), suffix="", honorific="", pair=False, shared=False, shape="",
                 spacing="", head_alt=""):
        self.id = pid
        self.head = head
        self.words = list(words)
        self.suffix = suffix
        self.honorific = honorific
        self.pair = pair          # differs from a neighbour only by suffix / one trailing word
        self.shared = shared      # shares its first word with another party
        self.shape = shape        # "&" shapes: A trailing phrase, B middle phrase, C partner names
        self.spacing = spacing    # "merge", "split", "head_merge" or "head_split" (spacing shapes)
        self.head_alt = head_alt  # the head written with the spaces moved (head_merge / head_split)

    @property
    def core_tokens(self):
        return ([self.honorific] if self.honorific else []) + [self.head] + self.words

    @property
    def core(self):
        return " ".join(self.core_tokens)

    @property
    def name(self):
        return self.core + (" " + self.suffix if self.suffix else "")


def build_universe():
    parties = []

    def add(head, words=(), suffix="", **kw):
        parties.append(Party("PT%03d" % (len(parties) + 1), head, words, suffix, **kw))

    for i, head in enumerate(PLAIN_HEADS):
        words = [CORES[i % len(CORES)]]
        if i % 4 != 3:
            words.append(TAILS[i % len(TAILS)])
        add(head, words, "" if i % 6 == 5 else SUFFIXES[i % len(SUFFIXES)])
    # "&" / "and" (two parties share a first word)
    add("Zephran", ["Paints", "&", "Coatings"], "Pvt Ltd", shared=True)
    add("Zephran", ["Logistics", "Parks"], "Pvt Ltd", shared=True)
    add("Tolmack", ["Steel", "and", "Tubes"], "Ltd")
    add("Ulverno", ["Nuts", "&", "Bolts"], "Private Limited")
    add("Vexilor", ["Gifts", "&", "Novelties"], "LLP")
    add("Ravindel", ["Fasteners", "&", "Tools"], "Pvt Ltd")      # cut at 22 ends with AND
    add("Wandora", ["Fruits", "and", "Vegetables"], "Pvt Ltd")
    add("Sunvero", ["Cement"], "Private Limited")                 # cut at 22 ends with PRIVATE
    # abbreviated words
    add("Xylbert", ["Developers"], "Pvt Ltd")
    add("Yarnell", ["Educational", "Society"], "")
    add("Zimbrow", ["Laboratories"], "Pvt Ltd")
    add("Arkonde", ["Sanitaryware"], "Ltd")
    add("Belvario", ["Painting"], "Pvt Ltd")
    add("Corvint", ["Fabrication"], "LLP")
    add("Dravenko", ["Technologies"], "Pvt Ltd")
    add("Elmorin", ["Pharmaceuticals"], "Ltd")
    add("Fenlora", ["Manufacturing"], "Private Limited")
    add("Garvelin", ["Printing"], "Pvt Ltd")
    add("Jorstan", ["Chemicals"], "Limited")
    # acronyms
    add("Holmveld", ["Ready", "Mix", "Concrete"], "Pvt Ltd")
    add("Irvando", ["Ready", "Mix", "Concrete"], "Ltd")
    add("Jandrel", ["Ready", "Mix", "Concrete"], "LLP")
    add("Kestrin", ["Owners", "Association"], "")
    add("Lumbrey", ["Owners", "Association"], "")
    add("Nesbori", ["Residents", "Welfare", "Association"], "")
    add("Orlinde", ["Cold", "Storage", "Facility"], "Pvt Ltd")
    add("Prestavo", ["Precast", "Ready", "Mix", "Concrete"], "Ltd")
    # middle word dropped
    add("Mirelo", ["Testing", "Laboratories"], "Pvt Ltd")
    add("Quorvin", ["Research", "Laboratories"], "Ltd")
    add("Rendolf", ["Clinical", "Laboratories"], "LLP")
    # honorifics
    add("Hasparo", ["Cements"], "Pvt Ltd", honorific="Sri")
    add("Dalmeric", ["Steel", "Traders"], "Ltd", honorific="Shri")
    add("Fyndrake", ["Agro", "Products"], "LLP", honorific="Sri")
    # shared first word
    add("Lindmark", ["Textiles"], "Pvt Ltd", shared=True)
    add("Lindmark", ["Foods"], "Pvt Ltd", shared=True)
    add("Lindmark", ["Marine", "Hire"], "LLP", shared=True)
    # differ only by legal suffix / by one trailing word
    add("Norvale", ["Builders"], "Pvt Ltd", pair=True)
    add("Norvale", ["Builders"], "LLP", pair=True)
    add("Calderin", ["Motors"], "Private Limited", pair=True)
    add("Calderin", ["Motors"], "LLP", pair=True)
    add("Fostrel", ["Hardware", "Stores"], "Pvt Ltd", pair=True)
    add("Fostrel", ["Hardware", "Supplies"], "Pvt Ltd", pair=True)
    for tail in ("Stores", "Supplies", "Works", "Hire"):
        add("Quendel", ["Foods", tail], "Pvt Ltd", pair=True)
    # "&" shapes found in real ledgers. A: the ledger holds only the part before "& ..."
    # (each A party has a sibling that shares its first word).
    add("Sorwick", ["Earthmovers", "&", "Equipment", "Hire"], "Pvt Ltd", shared=True, shape="A")
    add("Sorwick", ["Stationers"], "Pvt Ltd", shared=True)
    add("Gaspern", ["Fabrication", "&", "Welding"], "Ltd", shared=True, shape="A")
    add("Gaspern", ["Logistics"], "Ltd", shared=True)
    add("Dekhrin", ["Paints", "&", "Coatings"], "LLP", shared=True, shape="A")
    add("Dekhrin", ["Foods"], "LLP", shared=True)
    add("Nordhaven", ["Tiles", "&", "Sanitary", "Ware"], "Private Limited", shared=True, shape="A")
    add("Nordhaven", ["Agro"], "Private Limited", shared=True)
    # B: a middle "& Word" phrase is dropped
    add("Orsino", ["Glass", "&", "Aluminium", "Works"], "Pvt Ltd", shape="B")
    add("Verlund", ["Timber", "&", "Plywood", "Works"], "Limited", shape="B")
    add("Maxtrel", ["Ceramic", "&", "Glass", "Equipment"], "LLP", shape="B")
    add("Fiskerton", ["Cable", "&", "Wire", "Supplies"], "Pvt Ltd", shape="B")
    # C: partner names after "&", then a descriptor that can be dropped
    add("Brandel", ["&", "Voss", "Structural", "Consultants"], "Pvt Ltd", shape="C")
    add("Halden", ["&", "Pryce", "Chartered", "Surveyors"], "LLP", shape="C")
    add("Rowntek", ["&", "Sadler", "Marine", "Engineers"], "Ltd", shape="C")
    add("Ormsby", ["&", "Telk", "Legal", "Advisors"], "Private Limited", shape="C")
    # D: honorific together with "&"
    add("Maldor", ["Sand", "&", "Aggregates"], "Pvt Ltd", honorific="Sri")
    add("Aldricke", ["Bricks", "&", "Blocks"], "LLP", honorific="Shri")
    add("Lorimund", ["Rice", "&", "Pulses"], "Private Limited", honorific="Sri")
    add("Tormund", ["Salt", "&", "Spices"], "Limited", honorific="Shri")
    # two non-head words of 7 or more letters (used by the misspelling tests)
    add("Aldermoor", ["Textiles", "Equipment"], "Pvt Ltd")
    add("Bexcombe", ["Plastics", "Supplies"], "LLP")
    add("Cranmoor", ["Hardware", "Equipment"], "Ltd")
    add("Dunsmere", ["Ceramics", "Equipment"], "Private Limited")
    add("Elstowe", ["Cements", "Supplies"], "Pvt Ltd")
    add("Farnleigh", ["Laboratories", "Equipment"], "LLP")
    add("Gallowick", ["Fabrication", "Supplies"], "Ltd")
    add("Hartsend", ["Waterproofing", "Equipment"], "Pvt Ltd")
    # spacing, shape 1: two adjacent words that a ledger may write as one ("Sand Blasting" -> "Sandblasting")
    add("Ardenwick", ["Sand", "Blasting"], "Pvt Ltd", spacing="merge")
    add("Garrowby", ["Water", "Proofing", "Hire"], "Ltd", spacing="merge")
    add("Brackenholt", ["Steel", "Work", "Equipment"], "LLP", spacing="merge")
    add("Berrington", ["Bore", "Well", "Supplies"], "Private Limited", spacing="merge")
    add("Yelverton", ["Fly", "Ash", "Bricks"], "Pvt Ltd", spacing="merge")
    add("Pennaroo", ["Road", "Ways"], "Ltd", spacing="merge")
    add("Haverstock", ["Green", "House", "Stores"], "Pvt Ltd", spacing="merge")
    add("Fernwick", ["Ready", "Mix", "&", "Aggregates"], "Pvt Ltd", spacing="merge")
    # spacing, shape 2: a compound word that a ledger may split ("Earthworks" -> "Earth Works")
    add("Marnoth", ["Earthworks"], "Pvt Ltd", spacing="split")
    add("Velquist", ["Waterproofing", "Hire"], "Ltd", spacing="split")
    add("Tevoran", ["Sandstone"], "LLP", spacing="split")
    add("Okrinal", ["Steelwork", "Equipment"], "Pvt Ltd", spacing="split")
    add("Pavlinok", ["Hardboard"], "Private Limited", spacing="split")
    add("Duskerry", ["Greenhouse", "Supplies"], "Pvt Ltd", spacing="split")
    add("Wollerton", ["Roadways"], "Ltd", spacing="split")
    add("Brymoor", ["Woodcraft", "&", "Joinery"], "LLP", spacing="split")
    # spacing, shape 3: the SAP head is two words, the ledger writes it as one ("Maa Tara" -> "Maatara")
    add("Maa Tara", ["Waterproofing"], "Ltd", spacing="head_merge", head_alt="Maatara", shared=True)
    add("Maa Tara", ["Foods"], "Ltd", shared=True)
    add("Om Sakthi", ["Sandstone"], "LLP", spacing="head_merge", head_alt="Omsakthi", shared=True)
    add("Om Sakthi", ["Agro"], "LLP", shared=True)
    add("Jai Bhavani", ["Hardboard", "Stores"], "Pvt Ltd", spacing="head_merge", head_alt="Jaibhavani",
        shared=True)
    add("Jai Bhavani", ["Motors"], "Pvt Ltd", shared=True)
    add("Nav Durga", ["Greenhouse", "Supplies"], "Private Limited", spacing="head_merge", head_alt="Navdurga",
        shared=True)
    add("Nav Durga", ["Cables"], "Private Limited", shared=True)
    add("Veer Hanuman", ["Roadways"], "Ltd", spacing="head_merge", head_alt="Veerhanuman")
    add("Raj Kamal", ["Woodcraft", "&", "Joinery"], "LLP", spacing="head_merge", head_alt="Rajkamal")
    add("Ved Prakash", ["Brickwork", "Hire"], "Pvt Ltd", spacing="head_merge", head_alt="Vedprakash")
    add("Shiv Kailash", ["Pipeline"], "Limited", spacing="head_merge", head_alt="Shivkailash")
    # spacing, shape 4: the SAP head is one word, the ledger writes it as two ("Hariom" -> "Hari Om")
    add("Hariom", ["Earthworks"], "Pvt Ltd", spacing="head_split", head_alt="Hari Om", shared=True)
    add("Hariom", ["Traders"], "Pvt Ltd", shared=True)
    add("Gurukripa", ["Waterproofing", "Hire"], "Ltd", spacing="head_split", head_alt="Guru Kripa", shared=True)
    add("Gurukripa", ["Textiles"], "Ltd", shared=True)
    add("Shyamsundar", ["Sandstone"], "LLP", spacing="head_split", head_alt="Shyam Sundar")
    add("Nandanvan", ["Hardboard"], "Pvt Ltd", spacing="head_split", head_alt="Nandan Van")
    add("Chandrakant", ["Greenhouse", "&", "Nurseries"], "Private Limited", spacing="head_split",
        head_alt="Chandra Kant")
    add("Manjunath", ["Roadways"], "Ltd", spacing="head_split", head_alt="Manju Nath")
    add("Kamalnath", ["Woodcraft"], "Limited", spacing="head_split", head_alt="Kamal Nath")
    add("Ramgopal", ["Brickwork", "Stores"], "Pvt Ltd", spacing="head_split", head_alt="Ram Gopal")
    return parties


def party_by_name(parties, name):
    return [p for p in parties if p.name == name][0]


def insert_parties(conn, parties, rows_per_party=1, order_seed=None, counts=None):
    rows = []
    for p in parties:
        k = counts.get(p.id, rows_per_party) if counts else rows_per_party
        for _ in range(k):
            rows.append(("DOC-%06d" % next(_DOC), "2026-05-15", "Sales", p.id, p.name, "",
                         100.0, 18.0, 118.0, "2026-06-15"))
    if order_seed is not None:
        random.Random(order_seed).shuffle(rows)
    conn.executemany(INSERT_SQL, rows)
    conn.commit()


def db_state(conn):
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall()]
    data = {t: [tuple(r) for r in conn.execute("SELECT * FROM %s ORDER BY 1, 2" % t).fetchall()]
            for t in tables}
    return data, conn.total_changes


# --------------------------------------------------------------------------- variant pipelines
STYLE_FUNCS = {
    "upper": lambda t: t.upper(),
    "lower": lambda t: t.lower(),
    "swapcase": lambda t: t.swapcase(),
    "pad": lambda t: "  %s   " % t,
    "spaced": lambda t: t.replace(" ", "   "),
    "lower_spaced": lambda t: "  " + t.lower().replace(" ", "  ") + " ",
    "comma_first": lambda t: (t.split(" ", 1)[0] + ", " + t.split(" ", 1)[1]) if " " in t else t,
    "period": lambda t: t + ".",
}
PUNCT_STYLES = {"comma_first", "period"}


def _drop_suffix(p, s, a):
    if not s["suffix"]:
        return False
    s["suffix"] = ""
    s["strict"] = True
    return True


def _change_suffix(p, s, a):
    alts = SUFFIX_CHANGES.get(s["suffix"], [])
    if not s["suffix"] or a >= len(alts):
        return False
    if SUFFIX_GROUP[alts[a]] == SUFFIX_GROUP[s["suffix"]]:
        s["norm"] = True
    else:
        s["strict"] = True
    s["suffix"] = alts[a]
    return True


def _suffix_style(style):
    def step(p, s, a):
        if not s["suffix"]:
            return False
        s["suffix_style"] = style
        return True
    return step


def _drop_tail(p, s, a):
    if not s["words"] or s["words"][-1] not in TAILS:
        return False
    s["words"].pop()
    s["strict"] = True
    return True


def _drop_middle(p, s, a):
    if p.shared or len(s["words"]) < 2 or "&" in s["words"] or "and" in s["words"]:
        return False
    del s["words"][0]
    s["strict"] = True
    return True


def _abbr(p, s, a):
    for i, w in enumerate(s["words"]):
        forms = ABBR.get(w, [])
        if a < len(forms):
            s["words"][i] = forms[a]
            s["strict"] = True
            return True
    return False


def _acro(p, s, a):
    words = s["words"]
    for phrase, acro in ACRONYMS:
        n = len(phrase)
        for i in range(len(words) - n + 1):
            if tuple(words[i:i + n]) == phrase:
                words[i:i + n] = [acro]
                s["strict"] = True
                return True
    return False


def _honor_add(p, s, a):
    if s["hon"] or s["bracket"]:
        return False
    s["hon"] = ("Sri", "Shri")[a % 2]
    s["strict"] = True
    return True


def _honor_drop(p, s, a):
    if not s["hon"]:
        return False
    s["hon"] = ""
    s["strict"] = True
    return True


def _honor_bracket(p, s, a):
    if not s["hon"]:
        return False
    s["bracket"], s["hon"] = s["hon"], ""
    s["strict"] = True
    return True


def _swap_amp(p, s, a):
    if "&" not in s["words"] and "and" not in s["words"]:
        return False
    s["words"] = ["and" if w == "&" else "&" if w == "and" else w for w in s["words"]]
    s["norm"] = True
    return True


def _amp_trailing(p, s, a):
    """Shape A: drop the trailing '& Word ...' phrase (everything from '&' on)."""
    if p.shape != "A" or "&" not in s["words"]:
        return False
    s["words"] = s["words"][:s["words"].index("&")]
    s["strict"] = True
    return True


def _amp_middle(p, s, a):
    """Shape B: drop a middle '& Word' phrase, keeping the last word."""
    if p.shape != "B" or "&" not in s["words"]:
        return False
    i = s["words"].index("&")
    del s["words"][i:i + 2]
    s["strict"] = True
    return True


def _amp_drop_desc(p, s, a):
    """Shape C: drop the descriptor that follows the partner name ('& Voss Structural Consultants')."""
    if p.shape != "C" or len(s["words"]) < 4:
        return False
    del s["words"][2]
    s["strict"] = True
    return True


def _sp_merge(p, s, a):
    """Spacing: two adjacent words written as one."""
    if p.spacing != "merge":
        return False
    words = s["words"]
    for i in range(len(words) - 1):
        merged = MERGES.get((words[i], words[i + 1]))
        if merged:
            words[i:i + 2] = [merged]
            s["spacing"] = True
            return True
    return False


def _sp_split(p, s, a):
    """Spacing: a compound word written as two words."""
    if not p.spacing:
        return False
    for i, w in enumerate(s["words"]):
        if w in SPLITS:
            s["words"][i:i + 1] = SPLITS[w]
            s["spacing"] = True
            return True
    return False


def _sp_head_merge(p, s, a):
    if p.spacing != "head_merge":
        return False
    s["head"] = p.head_alt
    s["spacing"] = True
    return True


def _sp_head_split(p, s, a):
    if p.spacing != "head_split":
        return False
    s["head"] = p.head_alt
    s["spacing"] = True
    return True


STEP_FUNCS = {
    "sp_merge": _sp_merge, "sp_split": _sp_split, "sp_head_merge": _sp_head_merge,
    "sp_head_split": _sp_head_split,
    "drop_suffix": _drop_suffix, "change_suffix": _change_suffix,
    "suffix_paren": _suffix_style("paren"), "suffix_comma": _suffix_style("comma"),
    "suffix_dots": _suffix_style("dots"), "drop_tail": _drop_tail,
    "drop_middle": _drop_middle, "abbr": _abbr, "acro": _acro, "honor_add": _honor_add,
    "honor_drop": _honor_drop, "honor_bracket": _honor_bracket, "swap_amp": _swap_amp,
    "amp_trailing": _amp_trailing, "amp_middle": _amp_middle, "amp_drop_desc": _amp_drop_desc,
}


def build_variant(p, steps, allow_pair=False):
    """Return (text, mode) or None when the steps do not apply to this party.
    mode: 'one' = only case/spaces differ; 'norm' = words equal but punctuation, & or suffix spelling
    differ, or any spacing variant (confidence only > 0 and <= 1); 'lt1' = words dropped, abbreviated,
    added or changed."""
    if p.pair and not allow_pair:
        return None
    s = {"hon": p.honorific, "head": p.head, "words": list(p.words), "suffix": p.suffix, "bracket": "",
         "suffix_style": "", "strict": False, "norm": False, "spacing": False, "styles": []}
    for step in steps:
        name, arg = step if isinstance(step, tuple) else (step, 0)
        if name in STYLE_FUNCS:
            s["styles"].append(name)
        elif not STEP_FUNCS[name](p, s, arg):
            return None
    text = " ".join(([s["hon"]] if s["hon"] else []) + [s["head"]] + s["words"])
    if s["suffix"]:
        style = s["suffix_style"]
        if style == "paren":
            text += " (%s)" % s["suffix"]
        elif style == "comma":
            text += ", " + s["suffix"]
        elif style == "dots":
            text += " " + DOTTED.get(s["suffix"], s["suffix"])
        else:
            text += " " + s["suffix"]
    if s["bracket"]:
        text += " (%s)" % s["bracket"]
    norm = s["norm"] or bool(s["suffix_style"])
    for style in s["styles"]:
        if style == "comma_first" and " " in s["head"]:
            return None
        text = STYLE_FUNCS[style](text)
        if style in PUNCT_STYLES:
            norm = True
    if s["spacing"]:
        return text, "norm"
    return text, ("lt1" if s["strict"] else "norm" if norm else "one")


def with_case_and_suffix(base):
    """The same base steps alone, with case/spacing, with the suffix dropped and with the suffix changed."""
    base = list(base)
    return [base, base + ["upper"], base + ["lower_spaced"], base + ["drop_suffix"],
            base + ["drop_suffix", "upper"], base + [("change_suffix", 0)],
            base + [("change_suffix", 1), "upper"], base + [("change_suffix", 2)]]


CLASS_PIPELINES = {
    "case_space": [["upper"], ["lower"], ["swapcase"], ["pad"], ["spaced"], ["lower_spaced"]],
    "punctuation": [["comma_first"], ["period"], ["comma_first", "period"], ["suffix_paren"],
                    ["suffix_comma"], ["suffix_dots"], ["suffix_dots", "upper"]],
    "suffix": [["drop_suffix"], ["drop_suffix", "upper"], ["drop_suffix", "lower"],
               [("change_suffix", 0)], [("change_suffix", 1)], [("change_suffix", 2)],
               [("change_suffix", 3)], [("change_suffix", 4)], [("change_suffix", 0), "upper"],
               [("change_suffix", 1), "lower_spaced"]],
    "ampersand": [["swap_amp"], ["swap_amp", "upper"], ["swap_amp", "lower"]],
    "trailing": [["drop_tail"], ["drop_tail", "drop_suffix"], ["drop_tail", "drop_suffix", "upper"]],
    "honorific": [["honor_drop"], ["honor_drop", "drop_suffix"], ["honor_bracket"],
                  ["honor_bracket", "drop_suffix"], [("honor_add", 0)], [("honor_add", 1)],
                  [("honor_add", 0), "drop_suffix"], [("honor_add", 0), "drop_suffix", "upper"]],
    "abbreviation": [[("abbr", 0)], [("abbr", 0), "drop_suffix"], [("abbr", 1)],
                     [("abbr", 1), "drop_suffix"], [("abbr", 0), "drop_suffix", "upper"]],
    "acronym": [["acro"], ["acro", "drop_suffix"], ["acro", "lower"], ["acro", "drop_suffix", "upper"]],
    "middle": [["drop_middle"], ["drop_middle", "drop_suffix"], ["drop_middle", ("abbr", 0)],
               ["drop_middle", ("abbr", 0), "drop_suffix"]],
    # "&" shapes
    "amp_trailing": with_case_and_suffix(["amp_trailing"]),
    "amp_middle": with_case_and_suffix(["amp_middle"]),
    "amp_swap_desc": with_case_and_suffix(["swap_amp", "amp_drop_desc"]),
    "amp_honorific": (with_case_and_suffix(["honor_drop", "swap_amp"])
                      + [["honor_bracket", "swap_amp"], ["honor_bracket", "swap_amp", "drop_suffix"],
                         ["honor_bracket", "swap_amp", "lower"]]),
    # spacing: merged words, split compounds, head written as one word, head written as two words,
    # each alone and combined with case, dropped/changed suffix, "&" for "and" and a dropped trailing descriptor
    "sp_merge": (with_case_and_suffix(["sp_merge"])
                 + [["sp_merge", "swap_amp"], ["sp_merge", "drop_tail"],
                    ["sp_merge", "drop_tail", "drop_suffix", "upper"]]),
    "sp_split": (with_case_and_suffix(["sp_split"])
                 + [["sp_split", "swap_amp"], ["sp_split", "drop_tail"],
                    ["sp_split", "drop_tail", "drop_suffix"]]),
    "sp_head_merge": (with_case_and_suffix(["sp_head_merge"])
                      + [["sp_head_merge", "sp_split"], ["sp_head_merge", "sp_split", "upper"],
                         ["sp_head_merge", "sp_split", "drop_suffix"], ["sp_head_merge", "swap_amp"],
                         ["sp_head_merge", "sp_split", "swap_amp"], ["sp_head_merge", "drop_tail"],
                         ["sp_head_merge", "sp_split", ("change_suffix", 0)]]),
    "sp_head_split": (with_case_and_suffix(["sp_head_split"])
                      + [["sp_head_split", "sp_split"], ["sp_head_split", "sp_split", "upper"],
                         ["sp_head_split", "sp_split", "drop_suffix"], ["sp_head_split", "swap_amp"],
                         ["sp_head_split", "sp_split", "swap_amp"], ["sp_head_split", "drop_tail"],
                         ["sp_head_split", "sp_split", ("change_suffix", 0)]]),
}
COMBINED = [
    ["drop_suffix", "upper"],
    [("change_suffix", 0), "lower_spaced"],
    [("change_suffix", 2), "upper"],
    ["drop_suffix", "comma_first", "period"],
    ["swap_amp", "drop_suffix", "lower"],
    ["swap_amp", ("change_suffix", 0)],
    [("honor_add", 0), "drop_suffix", "upper"],
    [("honor_add", 1), ("change_suffix", 1)],
    ["honor_bracket", "drop_suffix", "lower"],
    ["honor_drop", ("change_suffix", 0), "upper"],
    ["drop_tail", "upper", "period"],
    ["drop_tail", "drop_suffix", "lower_spaced"],
    ["drop_tail", ("honor_add", 0)],
    [("abbr", 0), "drop_suffix", "upper"],
    [("abbr", 0), ("change_suffix", 0)],
    ["acro", "drop_suffix", "lower"],
    ["acro", ("change_suffix", 0), "upper"],
    ["drop_middle", ("abbr", 0)],
    ["drop_middle", "drop_suffix", "upper"],
    ["drop_middle", ("abbr", 0), "drop_suffix", "lower_spaced"],
]


def class_items(parties, pipelines, allow_pair=False):
    items = []
    for p in parties:
        for steps in pipelines:
            v = build_variant(p, steps, allow_pair=allow_pair)
            if v is not None:
                items.append((p, v[0], v[1]))
    return items


# --------------------------------------------------------------------------- bank helpers
def bank_name(text):
    """How the bank writes a name: upper case, single spaces, & as AND."""
    return " ".join(text.upper().replace("&", "AND").split())


def bank_code(shape, n):
    if shape == "CHQ PAID":
        return "%06d" % (341 + 13 * n)
    if shape == "CLG CR":
        return "%d" % (7700 + n)
    return "%s0%06d" % (BANK_PREFIXES[n % len(BANK_PREFIXES)], (700606 + 37 * n) % 1000000)


def bank_desc(name_text, n, shape=None, ref=None):
    shape = shape or SHAPES[n % len(SHAPES)]
    text = "%s-%s-%s" % (shape, bank_code(shape, n), name_text)
    return text + (" " + ref if ref else "")


def render(text, source, n):
    """Tally text as is; bank text wrapped in a description shape (with a trailing reference sometimes)."""
    if source == "tally":
        return text
    shape = SHAPES[n % len(SHAPES)]
    ref = REFS[n % len(REFS)] if (n % 3 == 0 and shape not in ("CHQ PAID", "CLG CR")) else None
    return bank_desc(bank_name(text), n, shape, ref)


def truncations(parties, core_only=False):
    """(party, cut length, cut text, mode) for NAME cut at 18..26 characters."""
    out = []
    for p in parties:
        if p.pair:
            continue
        if core_only and not p.suffix:
            continue
        full = bank_name(p.core if core_only else p.name)
        for length in range(18, 27):
            cut = full[:length].rstrip()
            if core_only:
                mode = "lt1"
            elif cut == p.name.upper():
                mode = "one"
            elif cut == bank_name(p.name):
                mode = "norm"
            else:
                mode = "lt1"
            out.append((p, length, cut, mode, full))
    return out


def bank_nonparty_descriptions(n):
    rng = random.Random(1000 + n)
    mon, yy = MONTHS[rng.randrange(12)], "%02d" % rng.randint(24, 29)
    loans = ["HOME LOAN", "VEHICLE LOAN", "TERM LOAN", "GOLD LOAN"]
    banks = ["ZENBANK", "CRESTBANK", "PLAINSBANK"]
    return [
        "RTGS CHGS INCL GST %08d" % rng.randrange(10 ** 8),
        "TAX PMT CBDT ITNS281 CIN%d" % rng.randrange(10 ** 10, 10 ** 11),
        "ECS DR-%s %d" % (loans[n % len(loans)], rng.randrange(10 ** 6, 10 ** 8)),
        "EPFO ECR PMT TRRN%d" % rng.randrange(10 ** 10, 10 ** 11),
        "GST PMT CPIN %d" % rng.randrange(10 ** 11, 10 ** 12),
        "BULK SAL UPLOAD %s%s %s" % (mon, yy, banks[n % len(banks)]),
        "SWEEP FD INT CR %s%s A/C %d" % (mon, yy, rng.randrange(10 ** 10, 10 ** 11)),
        "SMS ALERT CHGS %s%s" % (mon, yy),
        "ECS RTN CHGS INCL GST %02d%s%s" % (rng.randint(1, 28), mon, yy),
    ]


# --------------------------------------------------------------------------- shared test base
class ResolverCase(unittest.TestCase):
    def setUp(self):
        self.conn = init_db(":memory:")
        self.addCleanup(self.conn.close)
        self.parties = build_universe()
        self.names = {p.id: p.name for p in self.parties}
        insert_parties(self.conn, self.parties)
        self.resolver = PartyResolver(self.conn)

    def check_shape(self, res, names=None):
        names = self.names if names is None else names
        self.assertIsInstance(res, dict)
        self.assertEqual(set(res), RESULT_KEYS)
        self.assertIsInstance(res["confidence"], float)
        self.assertIs(type(res["ambiguous"]), bool)
        self.assertTrue(0.0 <= res["confidence"] <= 1.0)
        cands = res["candidates"]
        self.assertIsInstance(cands, list)
        self.assertLessEqual(len(cands), 3)
        seen, last = set(), None
        for c in cands:
            self.assertEqual(set(c), CAND_KEYS)
            self.assertIn(c["party_id"], names)
            self.assertEqual(c["party_name"], names[c["party_id"]])
            self.assertIn(type(c["score"]), (int, float))
            if last is not None:
                self.assertLessEqual(c["score"], last + 1e-12)
            last = c["score"]
            self.assertNotIn(c["party_id"], seen)
            seen.add(c["party_id"])
        if res["party_id"] is None:
            self.assertIsNone(res["party_name"])
        else:
            self.assertEqual(res["party_name"], names[res["party_id"]])

    def assertResolved(self, res, party, mode, names=None):
        self.check_shape(res, names)
        self.assertEqual(res["party_id"], party.id)
        self.assertEqual(res["party_name"], party.name)
        self.assertIs(res["ambiguous"], False)
        c = res["confidence"]
        if mode == "one":
            self.assertEqual(c, 1.0)
        elif mode == "lt1":
            self.assertGreater(c, 0.0)
            self.assertLess(c, 1.0)
        else:
            self.assertGreater(c, 0.0)
            self.assertLessEqual(c, 1.0)
        self.assertGreaterEqual(len(res["candidates"]), 1)
        self.assertEqual(res["candidates"][0]["party_id"], party.id)

    def assertNonParty(self, res, names=None):
        self.check_shape(res, names)
        self.assertIsNone(res["party_id"])
        self.assertIsNone(res["party_name"])
        self.assertEqual(res["confidence"], 0.0)
        self.assertIs(res["ambiguous"], False)
        self.assertEqual(res["candidates"], [])

    def assertAmbiguous(self, res, ids, names=None):
        self.check_shape(res, names)
        self.assertIsNone(res["party_id"])
        self.assertIsNone(res["party_name"])
        self.assertIs(res["ambiguous"], True)
        got = [c["party_id"] for c in res["candidates"]]
        if len(ids) <= 3:
            self.assertEqual(set(got[:len(ids)]), set(ids))
        else:
            self.assertEqual(len(got), 3)
            self.assertTrue(set(got) <= set(ids))

    def assertSameResult(self, a, b):
        self.assertEqual(a["party_id"], b["party_id"])
        self.assertEqual(a["party_name"], b["party_name"])
        self.assertEqual(a["ambiguous"], b["ambiguous"])
        self.assertAlmostEqual(a["confidence"], b["confidence"], places=9)
        ca, cb = a["candidates"], b["candidates"]
        self.assertEqual(sorted(c["party_id"] for c in ca), sorted(c["party_id"] for c in cb))
        for x, y in zip(sorted(c["score"] for c in ca), sorted(c["score"] for c in cb)):
            self.assertAlmostEqual(x, y, places=9)
        if not a["ambiguous"] and ca:
            self.assertEqual(ca[0]["party_id"], cb[0]["party_id"])

    def check_variants(self, items, sources=("tally", "bank"), resolver=None):
        resolver = resolver or self.resolver
        for n, (party, text, mode) in enumerate(items):
            for source in sources:
                payload = render(text, source, n)
                m = "norm" if (source == "bank" and mode == "one" and "&" in party.name) else mode
                with self.subTest(party=party.name, source=source, text=payload, mode=m):
                    self.assertResolved(resolver.resolve(payload, source), party, m)


# --------------------------------------------------------------------------- fixture sanity
class TestFixtureSanity(ResolverCase):
    def test_universe_has_more_than_thirty_distinct_parties_with_unique_heads(self):
        """The SAP fixture holds more than 30 distinct parties; heads are unique except the planned shared-head groups."""
        self.assertGreater(len({p.id for p in self.parties}), 30)
        self.assertEqual(len({p.name for p in self.parties}), len(self.parties))
        heads = [p.head for p in self.parties if not p.shared and not p.pair]
        self.assertEqual(len(heads), len(set(heads)))
        shared = [p.head for p in self.parties if p.shared]
        self.assertEqual(sorted(set(shared)), ["Dekhrin", "Gaspern", "Gurukripa", "Hariom", "Jai Bhavani", "Lindmark",
                                               "Maa Tara", "Nav Durga", "Nordhaven", "Om Sakthi", "Sorwick",
                                               "Zephran"])
        rows = self.conn.execute("SELECT COUNT(*), COUNT(DISTINCT party_id) FROM sap_invoices").fetchone()
        self.assertEqual(tuple(rows), (len(self.parties), len(self.parties)))

    def test_planned_cut_at_22_endings(self):
        """Ravindel's name cut at 22 ends with AND and Sunvero's ends with PRIVATE, as in real bank descriptions."""
        ravindel = bank_name(party_by_name(self.parties, "Ravindel Fasteners & Tools Pvt Ltd").name)
        sunvero = bank_name(party_by_name(self.parties, "Sunvero Cement Private Limited").name)
        self.assertEqual(ravindel[:22], "RAVINDEL FASTENERS AND")
        self.assertEqual(sunvero[:22], "SUNVERO CEMENT PRIVATE")

    def test_truncations_include_word_boundary_and_mid_word_cuts(self):
        """The generated truncation set contains both word-boundary cuts and mid-word cuts, and names ending in AND and PRIVATE."""
        boundary = mid = 0
        endings = set()
        for p, length, cut, mode, full in truncations(self.parties):
            if len(full) > length:
                if full[length] == " ":
                    boundary += 1
                elif full[length - 1] != " ":
                    mid += 1
            endings.add(cut.split(" ")[-1])
        self.assertGreater(boundary, 30)
        self.assertGreater(mid, 150)
        self.assertIn("AND", endings)
        self.assertIn("PRIVATE", endings)

    def test_variant_generators_produce_cases_for_every_class(self):
        """Every variant class produces cases on enough parties (so no class silently tests nothing)."""
        minimum = {"case_space": 60, "punctuation": 50, "suffix": 45, "ampersand": 18, "trailing": 12,
                   "honorific": 40, "abbreviation": 11, "acronym": 7, "middle": 14,
                   "amp_trailing": 4, "amp_middle": 4, "amp_swap_desc": 4, "amp_honorific": 4,
                   "sp_merge": 8, "sp_split": 24, "sp_head_merge": 8, "sp_head_split": 8}
        for name, pipelines in CLASS_PIPELINES.items():
            items = class_items(self.parties, pipelines, allow_pair=(name == "case_space"))
            parties = {p.id for p, _, _ in items}
            self.assertGreaterEqual(len(parties), minimum[name], name)
        combined = class_items(self.parties, COMBINED)
        self.assertGreaterEqual(len({p.id for p, _, _ in combined}), 40)
        self.assertGreaterEqual(len(combined), 150)

    def test_each_spacing_shape_has_at_least_eight_parties_and_the_variants_differ_only_in_spaces(self):
        """Every spacing shape has 8 or more invented parties, and a spacing variant has exactly the same letters as the SAP name."""
        shapes = {}
        for p in self.parties:
            if p.spacing:
                shapes.setdefault(p.spacing, []).append(p)
        self.assertEqual(sorted(shapes), ["head_merge", "head_split", "merge", "split"])
        for shape, members in shapes.items():
            self.assertGreaterEqual(len(members), 8, shape)
        letters = lambda t: "".join(t.lower().split())
        for name in ("sp_merge", "sp_split", "sp_head_merge", "sp_head_split"):
            for p, text, mode in class_items(self.parties, CLASS_PIPELINES[name][:1]):
                self.assertEqual(letters(text), letters(p.name), (name, p.name, text))
                self.assertNotEqual(text, p.name)

    def test_variant_texts_really_differ_from_the_sap_name(self):
        """Strict variants differ from the SAP name in more than case and spacing, so 'less than 1' is a fair expectation."""
        for name, pipelines in CLASS_PIPELINES.items():
            for p, text, mode in class_items(self.parties, pipelines, allow_pair=(name == "case_space")):
                same = " ".join(text.lower().split()) == " ".join(p.name.lower().split())
                self.assertEqual(same, name == "case_space", (name, p.name, text))
                self.assertEqual(mode == "one", name == "case_space", (name, p.name, text))


# --------------------------------------------------------------------------- input validation
class TestInputValidation(ResolverCase):
    def test_unknown_source_raises_value_error(self):
        """Any source other than 'tally' or 'bank' raises ValueError, whatever the text."""
        for source in BAD_SOURCES:
            for text in ("Tavrik Steel Works", "NEFT CR-KARB0700606-TAVRIK STEEL WORKS", "", None):
                with self.subTest(source=source, text=text):
                    with self.assertRaises(ValueError):
                        self.resolver.resolve(text, source)

    def test_none_empty_and_whitespace_text_raises_for_both_sources(self):
        """None, '', spaces, tabs and newlines in any mix raise ValueError for tally and for bank."""
        for text in BLANK_TEXTS:
            for source in ("tally", "bank"):
                with self.subTest(text=text, source=source):
                    with self.assertRaises(ValueError):
                        self.resolver.resolve(text, source)

    def test_whitespace_around_a_real_name_is_not_an_error(self):
        """A real name with surrounding spaces, tabs or newlines resolves normally, for both sources."""
        for i in (0, 5, 20):
            p = self.parties[i]
            for left, right, mode in [(" ", "", "one"), ("", "   ", "one"), ("  ", " ", "one"),
                                      ("\t", "\n", "norm"), (" \t ", " \r\n", "norm")]:
                with self.subTest(party=p.name, left=repr(left), right=repr(right)):
                    self.assertResolved(self.resolver.resolve(left + p.name + right, "tally"), p, mode)
                    desc = bank_desc(bank_name(p.name), i)
                    m = "norm" if "&" in p.name else mode
                    self.assertResolved(self.resolver.resolve(left + desc + right, "bank"), p, m)

    def test_failed_call_leaves_database_and_resolver_usable(self):
        """After ValueError the database is unchanged and the next call returns the right party."""
        before = db_state(self.conn)
        p = self.parties[2]
        for text in BLANK_TEXTS:
            with self.assertRaises(ValueError):
                self.resolver.resolve(text, "tally")
            self.assertResolved(self.resolver.resolve(p.name, "tally"), p, "one")
        with self.assertRaises(ValueError):
            self.resolver.resolve(p.name, "sap")
        self.assertResolved(self.resolver.resolve(bank_desc(bank_name(p.name), 3), "bank"), p, "one")
        self.assertEqual(db_state(self.conn), before)


# --------------------------------------------------------------------------- exact names
class TestExactNames(ResolverCase):
    def test_exact_tally_names_resolve_with_confidence_one(self):
        """Every SAP name, written exactly, resolves to its own party with confidence 1.0, including parties that differ only by suffix."""
        for p in self.parties:
            with self.subTest(party=p.name):
                self.assertResolved(self.resolver.resolve(p.name, "tally"), p, "one")

    def test_exact_bank_names_resolve_with_confidence_one(self):
        """The full name in bank upper case, in every description shape, resolves with confidence 1.0."""
        for n, p in enumerate(self.parties):
            if "&" in p.name:
                continue
            desc = bank_desc(bank_name(p.name), n)
            with self.subTest(party=p.name, text=desc):
                self.assertResolved(self.resolver.resolve(desc, "bank"), p, "one")

    def test_exact_is_strictly_better_than_a_variant(self):
        """Mutation: dropping the legal suffix lowers the confidence below the exact name's 1.0."""
        for p in self.parties:
            if p.pair or not p.suffix:
                continue
            with self.subTest(party=p.name):
                exact = self.resolver.resolve(p.name, "tally")
                variant = self.resolver.resolve(p.core, "tally")
                self.assertEqual(exact["confidence"], 1.0)
                self.assertLess(variant["confidence"], 1.0)
                self.assertGreater(variant["confidence"], 0.0)
                self.assertEqual(variant["party_id"], exact["party_id"])

    def test_different_names_give_different_parties(self):
        """Mutation: every party's exact name yields a different party_id."""
        ids = {self.resolver.resolve(p.name, "tally")["party_id"] for p in self.parties}
        self.assertEqual(len(ids), len(self.parties))


# --------------------------------------------------------------------------- the eight variant classes
class TestVariantClasses(ResolverCase):
    def run_class(self, name):
        items = class_items(self.parties, CLASS_PIPELINES[name], allow_pair=(name == "case_space"))
        self.assertGreater(len(items), 0)
        self.check_variants(items)

    def test_class_1_case_and_whitespace_give_confidence_one(self):
        """Case and repeated or padded spaces only: same party, confidence exactly 1.0 (both sources)."""
        self.run_class("case_space")

    def test_class_1_stray_punctuation(self):
        """Commas, periods and parentheses around a name still resolve to that party."""
        self.run_class("punctuation")

    def test_class_2_legal_suffix_dropped_or_changed(self):
        """Pvt Ltd / Private Limited / Ltd / Limited / LLP dropped or swapped still resolves to the same party."""
        self.run_class("suffix")

    def test_class_3_ampersand_versus_and(self):
        """'&' written as 'and' and 'and' written as '&' resolve to the same party."""
        self.run_class("ampersand")

    def test_class_4_trailing_descriptor_words_dropped(self):
        """A trailing descriptor word (Stores, Supplies, Works, Hire, Equipment) dropped, with or without the suffix, still resolves."""
        self.run_class("trailing")

    def test_class_5_honorific_present_absent_or_moved_to_brackets(self):
        """Sri/Shri added, removed, or moved to the end in brackets still resolves to the same party."""
        self.run_class("honorific")

    def test_class_6_abbreviated_truncated_and_related_word_forms(self):
        """Dev., Edu, Labs, Sanitary, Painters, Fabricators and similar forms resolve to the party with the full word."""
        self.run_class("abbreviation")

    def test_class_7_acronym_of_consecutive_words(self):
        """RMC, OA, RWA, CSF in place of the words they abbreviate resolve to the right party (the first word keeps the head)."""
        self.run_class("acronym")

    def test_class_8_middle_word_dropped(self):
        """A middle descriptor word dropped (with or without an abbreviation of the last word) still resolves."""
        self.run_class("middle")

    def test_class_3b_trailing_ampersand_phrase_dropped(self):
        """'Sorwick Earthmovers' for 'Sorwick Earthmovers & Equipment Hire Pvt Ltd': the part before '&' alone, alone or with case, dropped suffix or changed suffix."""
        self.run_class("amp_trailing")

    def test_class_3c_middle_ampersand_phrase_dropped(self):
        """'Orsino Glass Works' for 'Orsino Glass & Aluminium Works Pvt Ltd': the '& Word' phrase in the middle dropped, with case, dropped suffix or changed suffix."""
        self.run_class("amp_middle")

    def test_class_3d_ampersand_swapped_to_and_with_a_dropped_descriptor(self):
        """'Brandel and Voss Consultants' for 'Brandel & Voss Structural Consultants Pvt Ltd': '&' as 'and' plus a dropped middle descriptor, with case, dropped suffix or changed suffix."""
        self.run_class("amp_swap_desc")

    def test_class_3e_honorific_together_with_ampersand_swapped(self):
        """'Maldor Sand and Aggregates' for 'Sri Maldor Sand & Aggregates Pvt Ltd': honorific dropped or bracketed plus '&' as 'and', with case, dropped suffix or changed suffix."""
        self.run_class("amp_honorific")

    def test_ampersand_shape_examples_from_real_ledgers(self):
        """Ledger names built like the real ones (first part only, '& Word' dropped, 'and' for '&') resolve to the full SAP name, in both sources."""
        cases = [("Sorwick Earthmovers", "Sorwick Earthmovers & Equipment Hire Pvt Ltd"),
                 ("Gaspern Fabrication", "Gaspern Fabrication & Welding Ltd"),
                 ("Dekhrin Paints", "Dekhrin Paints & Coatings LLP"),
                 ("Nordhaven Tiles", "Nordhaven Tiles & Sanitary Ware Private Limited"),
                 ("Orsino Glass Works", "Orsino Glass & Aluminium Works Pvt Ltd"),
                 ("Verlund Timber Works Ltd", "Verlund Timber & Plywood Works Limited"),
                 ("Maxtrel Ceramic Equipment", "Maxtrel Ceramic & Glass Equipment LLP"),
                 ("Fiskerton Cable Supplies", "Fiskerton Cable & Wire Supplies Pvt Ltd"),
                 ("Brandel and Voss Consultants", "Brandel & Voss Structural Consultants Pvt Ltd"),
                 ("Halden and Pryce Surveyors", "Halden & Pryce Chartered Surveyors LLP"),
                 ("Rowntek and Sadler Engineers", "Rowntek & Sadler Marine Engineers Ltd"),
                 ("Ormsby and Telk Advisors", "Ormsby & Telk Legal Advisors Private Limited"),
                 ("Maldor Sand and Aggregates", "Sri Maldor Sand & Aggregates Pvt Ltd"),
                 ("Aldricke Bricks and Blocks", "Shri Aldricke Bricks & Blocks LLP"),
                 ("Lorimund Rice and Pulses", "Sri Lorimund Rice & Pulses Private Limited"),
                 ("Tormund Salt and Spices", "Shri Tormund Salt & Spices Limited")]
        for n, (text, name) in enumerate(cases):
            p = party_by_name(self.parties, name)
            for source in ("tally", "bank"):
                payload = render(text, source, n)
                with self.subTest(source=source, text=payload):
                    self.assertResolved(self.resolver.resolve(payload, source), p, "lt1")

    def test_ampersand_parties_sharing_a_first_word_do_not_mix(self):
        """A first word shared with another party never sends the shortened name to the wrong party, and swapping the second word swaps the party."""
        pairs = [("Sorwick Earthmovers & Equipment Hire Pvt Ltd", "Sorwick Stationers Pvt Ltd"),
                 ("Gaspern Fabrication & Welding Ltd", "Gaspern Logistics Ltd"),
                 ("Dekhrin Paints & Coatings LLP", "Dekhrin Foods LLP"),
                 ("Nordhaven Tiles & Sanitary Ware Private Limited", "Nordhaven Agro Private Limited")]
        for n, (aname, bname) in enumerate(pairs):
            a, b = party_by_name(self.parties, aname), party_by_name(self.parties, bname)
            a_text = "%s %s" % (a.head, a.words[0])
            for source in ("tally", "bank"):
                ra = self.resolver.resolve(render(a_text, source, n), source)
                rb = self.resolver.resolve(render(b.core, source, n), source)
                with self.subTest(source=source, a=a_text, b=b.core):
                    self.assertResolved(ra, a, "lt1")
                    self.assertResolved(rb, b, "lt1")
                    self.assertNotEqual(ra["party_id"], rb["party_id"])
                    for variant in (a_text.upper(), a_text.lower(), "%s and %s" % (a_text, " ".join(a.words[2:]))):
                        rv = self.resolver.resolve(render(variant, source, n + 1), source)
                        self.assertNotEqual(rv["party_id"], b.id)

    def test_unknown_head_with_an_ampersand_phrase_resolves_to_nothing(self):
        """Negative twins: an unknown first word followed by '& Equipment Hire' or another real '& Word' phrase resolves to no party."""
        texts = ["Qwertyl & Equipment Hire", "Grindlow & Equipment Hire Pvt Ltd", "Mopstead and Equipment Hire",
                 "Yuvelka Gadgets & Equipment Hire", "Frondish & Aluminium Works", "Qwertyl and Voss Consultants",
                 "Grindlow & Welding Ltd", "Mopstead & Coatings", "Yuvelka and Sanitary Ware"]
        for n, text in enumerate(texts):
            for source in ("tally", "bank"):
                payload = render(text, source, n)
                with self.subTest(source=source, text=payload):
                    res = self.resolver.resolve(payload, source)
                    self.check_shape(res)
                    self.assertIsNone(res["party_id"])

    def test_combined_classes(self):
        """Variants that combine two or three classes (suffix + case, honorific + abbreviation, acronym + suffix, ...) still resolve."""
        items = class_items(self.parties, COMBINED)
        self.assertGreater(len(items), 100)
        self.check_variants(items)

    def test_shared_first_word_parties_resolve_to_their_own(self):
        """Parties that share a first word resolve by their other words, in several variant forms, in both sources."""
        cases = [
            ("Zephran Paints & Coatings Pvt Ltd", ["Zephran Paints and Coatings", "ZEPHRAN PAINTS & COATINGS PVT LTD",
                                                   "Zephran Paints And Coatings Private Limited"]),
            ("Zephran Logistics Parks Pvt Ltd", ["Zephran Logistics Parks", "zephran logistics parks private limited",
                                                 "Zephran Logistics Parks Pvt. Ltd."]),
            ("Lindmark Textiles Pvt Ltd", ["Lindmark Textiles", "LINDMARK TEXTILES LTD", "lindmark textiles"]),
            ("Lindmark Foods Pvt Ltd", ["Lindmark Foods", "LINDMARK FOODS PRIVATE LIMITED", "Lindmark  Foods"]),
            ("Lindmark Marine Hire LLP", ["Lindmark Marine", "Lindmark Marine Hire", "LINDMARK MARINE HIRE LLP"]),
        ]
        items = []
        for name, texts in cases:
            p = party_by_name(self.parties, name)
            for t in texts:
                items.append((p, t))
        self.assertEqual(len(items), 15)
        for n, (p, t) in enumerate(items):
            for source in ("tally", "bank"):
                payload = render(t, source, n)
                with self.subTest(party=p.name, source=source, text=payload):
                    res = self.resolver.resolve(payload, source)
                    self.check_shape(res)
                    self.assertEqual(res["party_id"], p.id)
                    self.assertIs(res["ambiguous"], False)
                    self.assertGreater(res["confidence"], 0.0)
                    self.assertLessEqual(res["confidence"], 1.0)

    def test_shared_first_word_changing_the_second_word_changes_the_party(self):
        """Mutation: swapping the discriminating word moves the result to the other party with the same first word."""
        pairs = [("Lindmark Textiles", "Lindmark Foods"), ("Zephran Paints and Coatings", "Zephran Logistics Parks"),
                 ("Lindmark Foods", "Lindmark Marine")]
        for source in ("tally", "bank"):
            for a, b in pairs:
                ra = self.resolver.resolve(render(a, source, 1), source)
                rb = self.resolver.resolve(render(b, source, 1), source)
                with self.subTest(source=source, a=a, b=b):
                    self.check_shape(ra)
                    self.check_shape(rb)
                    self.assertIsNotNone(ra["party_id"])
                    self.assertIsNotNone(rb["party_id"])
                    self.assertNotEqual(ra["party_id"], rb["party_id"])

    def test_parties_differing_only_by_legal_suffix_keep_their_own_suffix(self):
        """When the suffix is written, it decides: LLP goes to the LLP party, Private Limited / Pvt Ltd to the company."""
        cases = [("Norvale Builders LLP", "Norvale Builders LLP", "one"),
                 ("NORVALE BUILDERS LLP", "Norvale Builders LLP", "one"),
                 ("norvale builders llp", "Norvale Builders LLP", "one"),
                 ("Norvale Builders Pvt Ltd", "Norvale Builders Pvt Ltd", "one"),
                 ("Norvale Builders Private Limited", "Norvale Builders Pvt Ltd", "norm"),
                 ("NORVALE BUILDERS PVT. LTD.", "Norvale Builders Pvt Ltd", "norm"),
                 ("Calderin Motors LLP", "Calderin Motors LLP", "one"),
                 ("Calderin Motors Private Limited", "Calderin Motors Private Limited", "one"),
                 ("Calderin Motors Pvt Ltd", "Calderin Motors Private Limited", "norm"),
                 ("CALDERIN MOTORS PRIVATE LIMITED", "Calderin Motors Private Limited", "one")]
        for n, (text, name, mode) in enumerate(cases):
            p = party_by_name(self.parties, name)
            for source in ("tally", "bank"):
                payload = render(text, source, n)
                with self.subTest(source=source, text=payload):
                    self.assertResolved(self.resolver.resolve(payload, source), p, mode)

    def test_near_misses_that_share_only_a_suffix_do_not_resolve(self):
        """Negative twins: an unknown first word with only the legal suffix in common is a non-party."""
        for head in UNKNOWN_HEADS:
            for suffix in ("Pvt Ltd", "Private Limited", "LLP", "Ltd"):
                text = "%s Industries %s" % (head, suffix)
                for source in ("tally", "bank"):
                    payload = render(text, source, 4)
                    with self.subTest(source=source, text=payload):
                        self.assertNonParty(self.resolver.resolve(payload, source))

    def test_near_misses_that_share_only_one_generic_word_do_not_resolve(self):
        """Negative twins for every class: an unknown first word plus a descriptor, honorific, acronym, abbreviation or 'and' never resolves to a party."""
        texts = ["Qwertyl Stores", "Grindlow Works", "Mopstead Hire", "Yuvelka Equipment", "Frondish Supplies",
                 "Sri Qwertyl", "Shri Grindlow", "Mopstead RMC", "Yuvelka OA", "Qwertyl Dev.",
                 "Grindlow Labs", "Frondish Edu", "Qwertyl and Sons", "Mopstead & Co", "Yuvelka Sanitary",
                 "Frondish Painters", "Qwertyl RWA", "Grindlow CSF", "Mopstead Tech", "Yuvelka Pharma"]
        for n, text in enumerate(texts):
            for source in ("tally", "bank"):
                payload = render(text, source, n)
                with self.subTest(source=source, text=payload):
                    res = self.resolver.resolve(payload, source)
                    self.check_shape(res)
                    self.assertIsNone(res["party_id"])

    def test_acronym_needs_the_right_head(self):
        """Mutation: each acronym with its own head resolves to that party; the acronym with another head never resolves to an RMC party."""
        pairs = [("Holmveld RMC", "Holmveld Ready Mix Concrete Pvt Ltd"), ("Irvando RMC", "Irvando Ready Mix Concrete Ltd"),
                 ("Jandrel RMC", "Jandrel Ready Mix Concrete LLP"), ("Kestrin OA", "Kestrin Owners Association"),
                 ("Lumbrey OA", "Lumbrey Owners Association")]
        seen = set()
        for text, name in pairs:
            p = party_by_name(self.parties, name)
            res = self.resolver.resolve(text, "tally")
            with self.subTest(text=text):
                self.assertResolved(res, p, "lt1")
            seen.add(res["party_id"])
        self.assertEqual(len(seen), len(pairs))
        rmc_ids = {party_by_name(self.parties, n).id for _, n in pairs[:3]}
        for text in ("Kestrin RMC", "Lumbrey RMC", "Qwertyl RMC", "Zorvane RMC"):
            with self.subTest(text=text):
                res = self.resolver.resolve(text, "tally")
                self.assertNotIn(res["party_id"], rmc_ids)

    def test_acronym_alone_does_not_pick_a_party_when_the_head_party_is_missing(self):
        """Negative: with Holmveld removed from SAP, 'Holmveld RMC' must not resolve to the other RMC parties."""
        conn = init_db(":memory:")
        self.addCleanup(conn.close)
        others = [p for p in self.parties if p.head != "Holmveld"]
        insert_parties(conn, others)
        resolver = PartyResolver(conn)
        rmc_ids = {p.id for p in others if p.words[-3:] == ["Ready", "Mix", "Concrete"]}
        self.assertEqual(len(rmc_ids), 3)
        for source in ("tally", "bank"):
            res = resolver.resolve(render("Holmveld RMC", source, 2), source)
            with self.subTest(source=source):
                self.assertIsNone(res["party_id"])

    def test_variant_with_another_partys_head_does_not_resolve_to_the_first_party(self):
        """Mutation: an abbreviation of party A's word attached to party B's head must not resolve to A."""
        cases = [("Garvelin Painters", "Belvario Painting Pvt Ltd"), ("Belvario Printers", "Garvelin Printing Pvt Ltd"),
                 ("Zimbrow Dev.", "Xylbert Developers Pvt Ltd"), ("Xylbert Labs", "Zimbrow Laboratories Pvt Ltd"),
                 ("Jorstan Tech", "Dravenko Technologies Pvt Ltd"), ("Dravenko Chem", "Jorstan Chemicals Limited")]
        for text, wrong in cases:
            wrong_id = party_by_name(self.parties, wrong).id
            for source in ("tally", "bank"):
                res = self.resolver.resolve(render(text, source, 5), source)
                with self.subTest(text=text, source=source):
                    self.check_shape(res)
                    self.assertNotEqual(res["party_id"], wrong_id)


# --------------------------------------------------------------------------- spacing differences
class TestSpacing(ResolverCase):
    def run_class(self, name):
        items = class_items(self.parties, CLASS_PIPELINES[name])
        self.assertGreater(len(items), 50)
        self.check_variants(items)

    def assertLoose(self, res, party):
        """Resolved to this party, not ambiguous, confidence above 0 and at most 1."""
        self.check_shape(res)
        self.assertEqual(res["party_id"], party.id)
        self.assertIs(res["ambiguous"], False)
        self.assertGreater(res["confidence"], 0.0)
        self.assertLessEqual(res["confidence"], 1.0)

    def test_two_adjacent_words_written_as_one(self):
        """'Sand Blasting' written 'Sandblasting' (alone and with case, dropped or changed suffix, '&' for 'and', dropped trailing descriptor) resolves to the same party."""
        self.run_class("sp_merge")

    def test_compound_word_split_in_two(self):
        """'Earthworks' written 'Earth Works' (alone and combined as above) resolves to the same party."""
        self.run_class("sp_split")

    def test_two_word_head_written_as_one_word(self):
        """SAP head 'Maa Tara' with ledger 'Maatara', alone and combined with a split compound, case, suffix, '&' and a dropped descriptor."""
        self.run_class("sp_head_merge")

    def test_one_word_head_written_as_two_words(self):
        """SAP head 'Hariom' with ledger 'Hari Om', alone and combined with a split compound, case, suffix, '&' and a dropped descriptor."""
        self.run_class("sp_head_split")

    def test_spacing_variants_with_truncated_bank_names(self):
        """A spacing variant cut at 18, 22 or 26 characters in a bank NAME (at a word boundary or mid-word) still resolves to its party."""
        count = 0
        for cls in ("sp_merge", "sp_split", "sp_head_merge", "sp_head_split"):
            for p in self.parties:
                for steps in CLASS_PIPELINES[cls][:4]:
                    v = build_variant(p, steps)
                    if v is None:
                        continue
                    full = bank_name(v[0])
                    for length in (18, 22, 26):
                        cut = full[:length].rstrip()
                        shape = SHAPES[count % len(SHAPES)]
                        ref = REFS[count % len(REFS)] if (count % 4 == 0 and shape not in ("CHQ PAID", "CLG CR")) else None
                        desc = bank_desc(cut, count, shape, ref)
                        count += 1
                        with self.subTest(party=p.name, text=desc):
                            self.assertLoose(self.resolver.resolve(desc, "bank"), p)
        self.assertGreater(count, 400)

    def test_spacing_examples(self):
        """Ledger names that differ from the SAP name only in the spaces (merged, split, head merged, head split, combined) resolve to it, in both sources."""
        cases = [("Maatara Waterproofing", "Maa Tara Waterproofing Ltd"),
                 ("Maatara Water Proofing", "Maa Tara Waterproofing Ltd"),
                 ("Maa Tara Water Proofing", "Maa Tara Waterproofing Ltd"),
                 ("Hari Om Earthworks", "Hariom Earthworks Pvt Ltd"),
                 ("Hariom Earth Works", "Hariom Earthworks Pvt Ltd"),
                 ("Hari Om Earth Works", "Hariom Earthworks Pvt Ltd"),
                 ("HARI OM EARTH WORKS PRIVATE LIMITED", "Hariom Earthworks Pvt Ltd"),
                 ("Ardenwick Sandblasting", "Ardenwick Sand Blasting Pvt Ltd"),
                 ("Garrowby Waterproofing Hire", "Garrowby Water Proofing Hire Ltd"),
                 ("Marnoth Earth Works", "Marnoth Earthworks Pvt Ltd"),
                 ("Pennaroo Roadways", "Pennaroo Road Ways Ltd"),
                 ("Berrington Borewell Supplies", "Berrington Bore Well Supplies Private Limited"),
                 ("Jaibhavani Hard Board", "Jai Bhavani Hardboard Stores Pvt Ltd"),
                 ("Guru Kripa Water Proofing", "Gurukripa Waterproofing Hire Ltd"),
                 ("Shyam Sundar Sand Stone Ltd", "Shyamsundar Sandstone LLP"),
                 ("Rajkamal Wood Craft and Joinery", "Raj Kamal Woodcraft & Joinery LLP")]
        for n, (text, name) in enumerate(cases):
            p = party_by_name(self.parties, name)
            for source in ("tally", "bank"):
                payload = render(text, source, n)
                with self.subTest(source=source, text=payload):
                    self.assertLoose(self.resolver.resolve(payload, source), p)

    def test_head_variants_do_not_go_to_a_sibling_that_shares_the_head(self):
        """A spacing variant of 'Maa Tara Waterproofing' goes to it and not to 'Maa Tara Foods', and the sibling's own spacing variant goes to the sibling."""
        pairs = [("Maa Tara Waterproofing Ltd", "Maa Tara Foods Ltd", "head_merge"),
                 ("Om Sakthi Sandstone LLP", "Om Sakthi Agro LLP", "head_merge"),
                 ("Jai Bhavani Hardboard Stores Pvt Ltd", "Jai Bhavani Motors Pvt Ltd", "head_merge"),
                 ("Nav Durga Greenhouse Supplies Private Limited", "Nav Durga Cables Private Limited", "head_merge"),
                 ("Hariom Earthworks Pvt Ltd", "Hariom Traders Pvt Ltd", "head_split"),
                 ("Gurukripa Waterproofing Hire Ltd", "Gurukripa Textiles Ltd", "head_split")]
        for n, (main_name, sib_name, kind) in enumerate(pairs):
            main, sib = party_by_name(self.parties, main_name), party_by_name(self.parties, sib_name)
            head_step = "sp_head_merge" if kind == "head_merge" else "sp_head_split"
            main_text = build_variant(main, [head_step, "sp_split", "drop_suffix"])[0]
            sib_text = "%s %s" % (main.head_alt, sib.words[0])
            for source in ("tally", "bank"):
                rm = self.resolver.resolve(render(main_text, source, n), source)
                rs = self.resolver.resolve(render(sib_text, source, n), source)
                with self.subTest(source=source, main=main_text, sibling=sib_text):
                    self.assertLoose(rm, main)
                    self.assertLoose(rs, sib)
                    self.assertNotEqual(rm["party_id"], rs["party_id"])

    def test_spacing_plus_an_unrelated_word_does_not_resolve(self):
        """A name that differs from the SAP name by spacing and by an unrelated word (the second half of a compound replaced) resolves to no party."""
        count = 0
        for p in self.parties:
            if not p.spacing:
                continue
            head = p.head_alt or p.head
            part = None
            for i, w in enumerate(p.words):
                if w in SPLITS:
                    part = SPLITS[w][0]
                    break
                if i + 1 < len(p.words) and (w, p.words[i + 1]) in MERGES:
                    part = w
                    break
            self.assertIsNotNone(part, p.name)
            text = "%s %s %s" % (head, part, UNRELATED_SPACING[count % len(UNRELATED_SPACING)])
            count += 1
            for source in ("tally", "bank"):
                with self.subTest(source=source, text=text, party=p.name):
                    res = self.resolver.resolve(render(text, source, count), source)
                    self.check_shape(res)
                    self.assertIsNone(res["party_id"])
        self.assertGreater(count, 30)


# --------------------------------------------------------------------------- first word only
def first_word_pool(parties):
    return [p for p in parties
            if not (p.pair or p.shared or p.honorific) and " " not in p.head and 2 <= 1 + len(p.words) <= 4]


def unrelated_inputs(p, i):
    a, b, c = UNRELATED[i % len(UNRELATED)]
    out = ["%s %s" % (p.head, a), "%s %s Rent Jul" % (p.head, a), "%s %s %s" % (p.head, b, c)]
    out.append("%s %s %s" % (p.head, c, p.suffix) if p.suffix else "%s %s" % (p.head, c))
    return out


class TestFirstWordOnly(ResolverCase):
    def assertLoose(self, res, party):
        self.check_shape(res)
        self.assertEqual(res["party_id"], party.id)
        self.assertIs(res["ambiguous"], False)
        self.assertGreater(res["confidence"], 0.0)
        self.assertLessEqual(res["confidence"], 1.0)

    def test_unrelated_words_after_the_first_word_give_no_party(self):
        """A ledger or bank NAME that shares only its first word with a SAP party (other words unrelated, with or without 'Rent Jul' or the suffix) is a non-party."""
        pool = first_word_pool(self.parties)
        self.assertGreaterEqual(len(pool), 15)
        count = 0
        for i, p in enumerate(pool):
            for text in unrelated_inputs(p, i):
                for source in ("tally", "bank"):
                    payload = render(text, source, count)
                    count += 1
                    with self.subTest(party=p.name, source=source, text=payload):
                        self.assertNonParty(self.resolver.resolve(payload, source))

    def test_the_documented_bank_shape_with_a_rent_note(self):
        """'NEFT DR-ICIC0002231-<HEAD> PROPERTIES RENT JUL' behind a normal prefix is a non-party, and the same prefix with the real second word resolves."""
        for i, p in enumerate(first_word_pool(self.parties)[:20]):
            bad = "NEFT DR-ICIC0002231-%s PROPERTIES RENT JUL" % p.head.upper()
            good = "NEFT DR-ICIC0002231-%s %s" % (p.head.upper(), bank_name(p.words[0]))
            with self.subTest(party=p.name):
                self.assertNonParty(self.resolver.resolve(bad, "bank"))
                self.assertLoose(self.resolver.resolve(good, "bank"), p)

    def test_the_real_second_word_resolves_the_party_again(self):
        """Mutation: replacing the unrelated word by the party's real second word resolves to the party, in both sources."""
        count = 0
        for i, p in enumerate(first_word_pool(self.parties)):
            twin = "%s %s" % (p.head, UNRELATED[i % len(UNRELATED)][0])
            real = "%s %s" % (p.head, p.words[0])
            for source in ("tally", "bank"):
                with self.subTest(party=p.name, source=source, real=real):
                    self.assertNonParty(self.resolver.resolve(render(twin, source, count), source))
                    self.assertLoose(self.resolver.resolve(render(real, source, count), source), p)
                count += 1

    def test_abbreviation_acronym_and_stem_of_the_real_word_resolve_the_party_again(self):
        """Mutation: replacing the unrelated word by an abbreviation, acronym or stem of the party's word resolves to the party; the unrelated word does not."""
        pipelines = [[("abbr", 0), "drop_suffix"], [("abbr", 1), "drop_suffix"], ["acro", "drop_suffix"]]
        count = 0
        for p in self.parties:
            if p.shared or p.pair or p.honorific or " " in p.head:
                continue
            for k, steps in enumerate(pipelines):
                v = build_variant(p, steps)
                if v is None:
                    continue
                twin = "%s %s" % (p.head, UNRELATED[count % len(UNRELATED)][0])
                for source in ("tally", "bank"):
                    with self.subTest(party=p.name, source=source, text=v[0]):
                        self.assertLoose(self.resolver.resolve(render(v[0], source, count), source), p)
                        self.assertNonParty(self.resolver.resolve(render(twin, source, count), source))
                count += 1
        self.assertGreater(count, 20)

    def test_a_truncated_last_word_still_resolves(self):
        """A NAME whose last word is cut after two letters ('LAKSHMI SAND AN' style) still resolves; the same NAME with an unrelated third word does not."""
        count = 0
        for i, p in enumerate(first_word_pool(self.parties)):
            tokens = bank_name(p.name).split()
            if len(tokens) < 3:
                continue
            cut = " ".join(tokens[:2]) + " " + tokens[2][:2]
            other = " ".join(tokens[:1]) + " " + UNRELATED[i % len(UNRELATED)][0].upper()
            for source in ("tally", "bank"):
                with self.subTest(party=p.name, source=source, text=cut):
                    self.assertLoose(self.resolver.resolve(render(cut, source, count), source), p)
                    self.assertNonParty(self.resolver.resolve(render(other, source, count), source))
                count += 1
        self.assertGreater(count, 60)

    def test_parties_that_share_a_first_word_keep_working(self):
        """Parties that share a first word with each other still resolve by their other words, and an unrelated second word gives no party."""
        groups = [("Lindmark", ["Lindmark Textiles Pvt Ltd", "Lindmark Foods Pvt Ltd", "Lindmark Marine Hire LLP"], "Textiles Foods Marine"),
                  ("Sorwick", ["Sorwick Earthmovers & Equipment Hire Pvt Ltd", "Sorwick Stationers Pvt Ltd"], "Earthmovers Stationers"),
                  ("Zephran", ["Zephran Paints & Coatings Pvt Ltd", "Zephran Logistics Parks Pvt Ltd"], "Paints Logistics")]
        for head, names, _ in groups:
            parties = [party_by_name(self.parties, n) for n in names]
            for source in ("tally", "bank"):
                ids = set()
                for n, p in enumerate(parties):
                    res = self.resolver.resolve(render("%s %s" % (head, p.words[0]), source, n), source)
                    with self.subTest(source=source, party=p.name):
                        self.assertLoose(res, p)
                    ids.add(res["party_id"])
                self.assertEqual(len(ids), len(parties))
                for n, word in enumerate(("Properties", "Holidays", "Orchards")):
                    with self.subTest(source=source, head=head, word=word):
                        self.assertNonParty(self.resolver.resolve(render("%s %s" % (head, word), source, n), source))


# --------------------------------------------------------------------------- reference tail of a bank description
class TestReferenceTail(ResolverCase):
    def tail_cases(self):
        longs = [p for p in self.parties if not p.pair and len(bank_name(p.name)) > 22][::7]
        shorts = [p for p in self.parties if not p.pair and len(bank_name(p.name)) <= 22][::2]
        self.assertGreaterEqual(len(longs), 12)
        self.assertGreaterEqual(len(shorts), 8)
        return longs + shorts

    def test_tail_does_not_change_the_party_or_the_confidence(self):
        """For every tail shape, the same NAME (cut at 22 characters or shorter) with and without the tail gives the same party and the same confidence."""
        count = 0
        for p in self.tail_cases():
            name = bank_name(p.name)[:22].rstrip()
            for fi, fixture in enumerate(TAIL_FIXTURES):
                for ti, build in enumerate(TAIL_BUILDERS):
                    shape = SHAPES[(count + ti) % len(SHAPES)]
                    base_desc = bank_desc(name, count + ti, shape)
                    tail_desc = base_desc + " " + build(*fixture)
                    count += 1
                    with self.subTest(party=p.name, text=tail_desc):
                        base = self.resolver.resolve(base_desc, "bank")
                        with_tail = self.resolver.resolve(tail_desc, "bank")
                        self.check_shape(with_tail)
                        self.assertEqual(base["party_id"], p.id)
                        self.assertEqual(with_tail["party_id"], base["party_id"])
                        self.assertEqual(with_tail["party_name"], base["party_name"])
                        self.assertEqual(with_tail["ambiguous"], base["ambiguous"])
                        self.assertAlmostEqual(with_tail["confidence"], base["confidence"], places=9)
        self.assertGreater(count, 1000)

    def test_tail_does_not_lower_the_confidence_of_an_exact_name(self):
        """An exact full name followed by any tail shape keeps confidence 1.0."""
        exact = [p for p in self.parties if not p.pair and "&" not in p.name and len(bank_name(p.name)) <= 40][::9]
        self.assertGreaterEqual(len(exact), 8)
        for n, p in enumerate(exact):
            for ti, build in enumerate(TAIL_BUILDERS):
                desc = bank_desc(bank_name(p.name), n + ti) + " " + build(*TAIL_FIXTURES[ti % len(TAIL_FIXTURES)])
                with self.subTest(party=p.name, text=desc):
                    self.assertResolved(self.resolver.resolve(desc, "bank"), p, "one")

    def test_a_tail_does_not_rescue_a_non_party(self):
        """An unknown NAME followed by any tail shape is still a non-party."""
        count = 0
        for name in UNMATCHED_BANK_NAMES:
            for fixture in TAIL_FIXTURES:
                for ti, build in enumerate(TAIL_BUILDERS):
                    desc = bank_desc(name, count + ti) + " " + build(*fixture)
                    count += 1
                    with self.subTest(text=desc):
                        self.assertNonParty(self.resolver.resolve(desc, "bank"))

    def test_changing_the_name_still_changes_the_party_with_a_tail(self):
        """Mutation: with the same tail, another party's NAME gives that other party."""
        pool = [p for p in self.parties if not p.pair]
        for i in range(0, len(pool) - 1, 9):
            a, b = pool[i], pool[i + 1]
            tail = TAIL_BUILDERS[i % len(TAIL_BUILDERS)](*TAIL_FIXTURES[i % len(TAIL_FIXTURES)])
            ra = self.resolver.resolve(bank_desc(bank_name(a.name)[:22].rstrip(), i) + " " + tail, "bank")
            rb = self.resolver.resolve(bank_desc(bank_name(b.name)[:22].rstrip(), i) + " " + tail, "bank")
            with self.subTest(a=a.name, b=b.name):
                self.assertEqual(ra["party_id"], a.id)
                self.assertEqual(rb["party_id"], b.id)


# --------------------------------------------------------------------------- bank descriptions
class TestBankDescriptions(ResolverCase):
    def test_names_cut_between_18_and_26_characters_resolve(self):
        """NAME cut at 18..26 characters (at a word boundary or mid-word), in upper case, with different modes, codes and references, resolves to its party."""
        cases = truncations(self.parties)
        self.assertGreater(len(cases), 450)
        for n, (p, length, cut, mode, full) in enumerate(cases):
            shape = SHAPES[n % len(SHAPES)]
            ref = REFS[n % len(REFS)] if (n % 4 == 0 and shape not in ("CHQ PAID", "CLG CR")) else None
            desc = bank_desc(cut, n, shape, ref)
            with self.subTest(party=p.name, length=length, text=desc):
                self.assertResolved(self.resolver.resolve(desc, "bank"), p, mode)

    def test_cut_names_without_the_legal_suffix_resolve(self):
        """The name written without its legal suffix, then cut at 18..26 characters, still resolves to its party."""
        cases = truncations(self.parties, core_only=True)
        self.assertGreater(len(cases), 350)
        for n, (p, length, cut, mode, full) in enumerate(cases):
            shape = SHAPES[(n + 1) % len(SHAPES)]
            ref = REFS[n % len(REFS)] if (n % 5 == 0 and shape not in ("CHQ PAID", "CLG CR")) else None
            desc = bank_desc(cut, n + 1, shape, ref)
            with self.subTest(party=p.name, length=length, text=desc):
                self.assertResolved(self.resolver.resolve(desc, "bank"), p, "lt1")

    def test_names_ending_in_and_or_private_resolve(self):
        """A NAME cut so that it ends with AND or PRIVATE resolves to the right party."""
        cases = [("Ravindel Fasteners & Tools Pvt Ltd", "RAVINDEL FASTENERS AND"),
                 ("Sunvero Cement Private Limited", "SUNVERO CEMENT PRIVATE"),
                 ("Zephran Paints & Coatings Pvt Ltd", "ZEPHRAN PAINTS AND"),
                 ("Zephran Logistics Parks Pvt Ltd", "ZEPHRAN LOGISTICS PARKS PRIVATE"),
                 ("Tolmack Steel and Tubes Ltd", "TOLMACK STEEL AND"),
                 ("Ulverno Nuts & Bolts Private Limited", "ULVERNO NUTS AND BOLTS PRIVATE"),
                 ("Wandora Fruits and Vegetables Pvt Ltd", "WANDORA FRUITS AND")]
        for n, (name, cut) in enumerate(cases):
            p = party_by_name(self.parties, name)
            self.assertTrue(cut.endswith(" AND") or cut.endswith(" PRIVATE"))
            for shape in SHAPES:
                desc = bank_desc(cut, n, shape)
                with self.subTest(name=name, text=desc):
                    self.assertResolved(self.resolver.resolve(desc, "bank"), p, "lt1")

    def test_mode_direction_code_cheque_number_and_reference_do_not_change_the_party(self):
        """Mutation: the same NAME with another mode, direction, code, cheque number or trailing reference gives the same party."""
        picks = [self.parties[i] for i in (0, 1, 2, 4, 8, 12, 20, 28, 31, 45)]
        for p in picks:
            name = bank_name(p.name)[:22].rstrip()
            base = self.resolver.resolve(bank_desc(name, 0, "NEFT CR"), "bank")
            self.assertEqual(base["party_id"], p.id)
            variants = []
            for n in range(1, 13):
                for shape in SHAPES:
                    variants.append(bank_desc(name, n, shape))
                    if shape not in ("CHQ PAID", "CLG CR"):
                        variants.append(bank_desc(name, n, shape, REFS[n % len(REFS)]))
            for desc in variants:
                with self.subTest(party=p.name, text=desc):
                    res = self.resolver.resolve(desc, "bank")
                    self.check_shape(res)
                    self.assertEqual(res["party_id"], base["party_id"])
                    self.assertEqual(res["party_name"], base["party_name"])
                    self.assertIs(res["ambiguous"], False)
                    self.assertAlmostEqual(res["confidence"], base["confidence"], places=9)

    def test_changing_the_name_changes_the_party(self):
        """Mutation: with the same prefix, code and reference, another party's NAME gives that other party."""
        pool = [p for p in self.parties if not p.pair]
        for i in range(0, len(pool) - 1, 2):
            a, b = pool[i], pool[i + 1]
            code_part = bank_code("NEFT CR", 9)
            ra = self.resolver.resolve("NEFT CR-%s-%s VST-710" % (code_part, bank_name(a.name)[:22].rstrip()), "bank")
            rb = self.resolver.resolve("NEFT CR-%s-%s VST-710" % (code_part, bank_name(b.name)[:22].rstrip()), "bank")
            with self.subTest(a=a.name, b=b.name):
                self.assertEqual(ra["party_id"], a.id)
                self.assertEqual(rb["party_id"], b.id)
                self.assertNotEqual(ra["party_id"], rb["party_id"])

    def test_non_party_descriptions_give_nothing(self):
        """Charges, taxes, EMI, EPFO, GST, salary, sweep, SMS and returned-ECS descriptions are non-parties."""
        for n in range(12):
            for desc in bank_nonparty_descriptions(n):
                with self.subTest(text=desc):
                    self.assertNonParty(self.resolver.resolve(desc, "bank"))

    def test_party_prefix_with_an_unmatched_name_is_a_non_party(self):
        """The same mode/direction/code prefix in front of a NAME that matches no SAP party is a non-party; in front of a SAP name it resolves."""
        for n, name in enumerate(UNMATCHED_BANK_NAMES * 2):
            for shape in SHAPES:
                desc = bank_desc(name, n, shape)
                with self.subTest(text=desc):
                    self.assertNonParty(self.resolver.resolve(desc, "bank"))
                if shape not in ("CHQ PAID", "CLG CR"):
                    with self.subTest(text=desc + " VST-710"):
                        self.assertNonParty(self.resolver.resolve(desc + " VST-710", "bank"))
        for n, p in enumerate(self.parties[:12]):
            desc = bank_desc(bank_name(p.name), n)
            with self.subTest(text=desc):
                self.assertEqual(self.resolver.resolve(desc, "bank")["party_id"], p.id)


# --------------------------------------------------------------------------- non-parties (tally)
class TestNonParties(ResolverCase):
    def test_ledger_names_that_are_not_parties_give_nothing(self):
        """Staff, telephone, interest, rent and similar ledger names resolve to no party (no word list: there is simply no close SAP name)."""
        for name in NON_PARTY_LEDGERS:
            for text in (name, name.upper(), "  " + name.lower() + "  "):
                with self.subTest(text=text):
                    self.assertNonParty(self.resolver.resolve(text, "tally"))

    def test_inserting_a_close_sap_party_makes_the_name_resolve_and_deleting_it_reverts(self):
        """Mutation: add a SAP party named like a non-party ledger, a new resolver resolves it; delete it, a new resolver says non-party again."""
        for i, ledger in enumerate(NON_PARTY_LEDGERS):
            pid = "NP%02d" % i
            sap_name = ledger + " Pvt Ltd"
            names = dict(self.names)
            names[pid] = sap_name
            fake = Party(pid, ledger.split(" ")[0], ledger.split(" ")[1:], "Pvt Ltd")
            fake_name = fake.name
            self.assertEqual(fake_name, sap_name)
            with self.subTest(ledger=ledger):
                before = PartyResolver(self.conn)
                self.assertNonParty(before.resolve(ledger, "tally"))
                insert_parties(self.conn, [fake])
                after_insert = PartyResolver(self.conn)
                res = after_insert.resolve(ledger, "tally")
                self.assertResolved(res, fake, "lt1", names)
                self.assertResolved(after_insert.resolve(sap_name, "tally"), fake, "one", names)
                if "-" not in ledger:
                    bank = after_insert.resolve(bank_desc(bank_name(ledger), i), "bank")
                    self.assertEqual(bank["party_id"], pid)
                self.assertNonParty(before.resolve(ledger, "tally"))
                self.conn.execute("DELETE FROM sap_invoices WHERE party_id = ?", (pid,))
                self.conn.commit()
                after_delete = PartyResolver(self.conn)
                self.assertNonParty(after_delete.resolve(ledger, "tally"))
                if "-" not in ledger:
                    self.assertNonParty(after_delete.resolve(bank_desc(bank_name(ledger), i), "bank"))
                self.assertEqual(after_insert.resolve(ledger, "tally")["party_id"], pid)

    def test_non_party_result_has_every_field_filled_as_documented(self):
        """A non-party gives party_id None, party_name None, confidence 0.0, ambiguous False and candidates []."""
        res = self.resolver.resolve("Telephone Expense", "tally")
        self.assertEqual(res, {"party_id": None, "party_name": None, "confidence": 0.0,
                               "ambiguous": False, "candidates": []})
        self.assertIsInstance(res["confidence"], float)


# --------------------------------------------------------------------------- ambiguity
class AmbiguityWorld(ResolverCase):
    def world(self, parties):
        conn = init_db(":memory:")
        self.addCleanup(conn.close)
        insert_parties(conn, parties)
        return conn, PartyResolver(conn), {p.id: p.name for p in parties}


NEIGHBOURS = [("Kwenfor", ["Hardware", "Stores"], "Ltd"), ("Lathrop", ["Cables", "Works"], "Pvt Ltd"),
              ("Moxbury", ["Textiles"], "LLP")]
SUFFIX_PAIRS = [("Ixbrel", "Fabrics", "Pvt Ltd", "LLP"), ("Mondrake", "Agro", "Limited", "LLP"),
                ("Pyrelle", "Plastics", "Ltd", "LLP"), ("Sevrano", "Tiles", "Private Limited", "LLP")]
WORD_PAIRS = [("Gelvorn", "Glass", "Stores", "Works"), ("Halvexa", "Paper", "Supplies", "Hire"),
              ("Ibsworth", "Rubber", "Equipment", "Stores"), ("Jelmaro", "Bricks", "Works", "Supplies")]


def pair_parties(kind, spec):
    if kind == "suffix":
        head, core, s1, s2 = spec
        a, b = Party("A1", head, [core], s1, pair=True), Party("B1", head, [core], s2, pair=True)
        stem = "%s %s" % (head, core)
    else:
        head, core, t1, t2 = spec
        a, b = Party("A1", head, [core, t1], "Pvt Ltd", pair=True), Party("B1", head, [core, t2], "Pvt Ltd", pair=True)
        stem = "%s %s" % (head, core)
    others = [Party("N%d" % i, h, w, s) for i, (h, w, s) in enumerate(NEIGHBOURS)]
    return a, b, stem, others


class TestAmbiguity(AmbiguityWorld):
    def test_names_differing_only_by_suffix_or_trailing_word_are_ambiguous_without_the_difference(self):
        """Without the differing suffix/word the input is ambiguous: no party, both parties as candidates, in tally and bank, any case or spacing."""
        for kind, specs in (("suffix", SUFFIX_PAIRS), ("word", WORD_PAIRS)):
            for spec in specs:
                a, b, stem, others = pair_parties(kind, spec)
                conn, resolver, names = self.world([a, b] + others)
                for n, text in enumerate((stem, stem.upper(), "  " + stem.lower().replace(" ", "   ") + " ")):
                    for source in ("tally", "bank"):
                        payload = render(text, source, n)
                        with self.subTest(kind=kind, stem=stem, source=source, text=payload):
                            self.assertAmbiguous(resolver.resolve(payload, source), ["A1", "B1"], names)

    def test_contrast_the_difference_written_resolves_without_ambiguity(self):
        """Each pair's contrast: with the suffix/word written the input resolves to exactly that party."""
        for kind, specs in (("suffix", SUFFIX_PAIRS), ("word", WORD_PAIRS)):
            for spec in specs:
                a, b, stem, others = pair_parties(kind, spec)
                conn, resolver, names = self.world([a, b] + others)
                for n, (party, other) in enumerate(((a, b), (b, a))):
                    if kind == "suffix":
                        texts = [(party.name, "one"), (party.name.upper(), "one"), (party.name.lower(), "one")]
                    else:
                        texts = [(party.name, "one"), (party.name.upper(), "one"),
                                 (party.core, "lt1"), (party.core.upper(), "lt1")]
                    for text, mode in texts:
                        for source in ("tally", "bank"):
                            payload = render(text, source, n)
                            with self.subTest(kind=kind, party=party.name, source=source, text=payload):
                                res = resolver.resolve(payload, source)
                                self.assertEqual(res["party_id"], party.id)
                                self.assertIsNot(res["ambiguous"], True)
                                self.assertNotEqual(res["party_id"], other.id)
                                self.assertResolved(res, party, mode, names)

    def test_removing_one_party_removes_the_ambiguity(self):
        """Mutation: delete one of the two parties and a new resolver resolves the shortened name to the remaining party; adding it back makes it ambiguous again."""
        for kind, specs in (("suffix", SUFFIX_PAIRS), ("word", WORD_PAIRS)):
            for spec in specs:
                a, b, stem, others = pair_parties(kind, spec)
                conn, resolver, names = self.world([a, b] + others)
                self.assertAmbiguous(resolver.resolve(stem, "tally"), ["A1", "B1"], names)
                conn.execute("DELETE FROM sap_invoices WHERE party_id = 'B1'")
                conn.commit()
                only_a = PartyResolver(conn)
                with self.subTest(kind=kind, stem=stem):
                    self.assertResolved(only_a.resolve(stem, "tally"), a, "lt1", names)
                    self.assertResolved(only_a.resolve(render(stem, "bank", 1), "bank"), a, "lt1", names)
                    self.assertAmbiguous(resolver.resolve(stem, "tally"), ["A1", "B1"], names)
                insert_parties(conn, [b])
                self.assertAmbiguous(PartyResolver(conn).resolve(stem, "tally"), ["A1", "B1"], names)

    def test_row_counts_do_not_decide_the_ambiguity(self):
        """Several SAP rows for one party and a single row for the other do not make the first one 'closest'."""
        for kind, specs in (("suffix", SUFFIX_PAIRS), ("word", WORD_PAIRS)):
            for spec in specs:
                a, b, stem, others = pair_parties(kind, spec)
                conn = init_db(":memory:")
                self.addCleanup(conn.close)
                insert_parties(conn, [a, b] + others, counts={"A1": 7, "B1": 1})
                resolver = PartyResolver(conn)
                names = {p.id: p.name for p in [a, b] + others}
                with self.subTest(kind=kind, stem=stem):
                    res = resolver.resolve(stem, "tally")
                    self.assertAmbiguous(res, ["A1", "B1"], names)
                    self.assertEqual(len(res["candidates"]), len({c["party_id"] for c in res["candidates"]}))

    def test_four_way_tie_lists_at_most_three_candidates(self):
        """Four parties that differ only by their last word make the shared name ambiguous with at most 3 candidates, all from the family."""
        tails = ["Stores", "Supplies", "Works", "Hire"]
        fam = [Party("F%d" % i, "Quendel", ["Foods", t], "Pvt Ltd", pair=True) for i, t in enumerate(tails)]
        others = [Party("N%d" % i, h, w, s) for i, (h, w, s) in enumerate(NEIGHBOURS)]
        conn, resolver, names = self.world(fam + others)
        ids = [p.id for p in fam]
        for source in ("tally", "bank"):
            with self.subTest(source=source):
                self.assertAmbiguous(resolver.resolve(render("Quendel Foods", source, 2), source), ids, names)
        for i, p in enumerate(fam):
            with self.subTest(party=p.name):
                self.assertResolved(resolver.resolve(p.core, "tally"), p, "lt1", names)
                self.assertResolved(resolver.resolve(p.name, "tally"), p, "one", names)
        conn.execute("DELETE FROM sap_invoices WHERE party_id IN ('F2', 'F3')")
        conn.commit()
        two = PartyResolver(conn)
        self.assertAmbiguous(two.resolve("Quendel Foods", "tally"), ["F0", "F1"], names)
        conn.execute("DELETE FROM sap_invoices WHERE party_id = 'F1'")
        conn.commit()
        self.assertResolved(PartyResolver(conn).resolve("Quendel Foods", "tally"), fam[0], "lt1", names)

    def test_ambiguity_inside_the_large_universe(self):
        """In the large SAP fixture (more than 60 parties) the same ambiguity holds for the planted pairs and the four-way family."""
        by = {p.name: p for p in self.parties}
        cases = [("Norvale Builders", ["Norvale Builders Pvt Ltd", "Norvale Builders LLP"]),
                 ("Calderin Motors", ["Calderin Motors Private Limited", "Calderin Motors LLP"]),
                 ("Fostrel Hardware", ["Fostrel Hardware Stores Pvt Ltd", "Fostrel Hardware Supplies Pvt Ltd"]),
                 ("Quendel Foods", ["Quendel Foods Stores Pvt Ltd", "Quendel Foods Supplies Pvt Ltd",
                                    "Quendel Foods Works Pvt Ltd", "Quendel Foods Hire Pvt Ltd"])]
        resolver, names = self.resolver, self.names
        for n, (text, members) in enumerate(cases):
            ids = [by[m].id for m in members]
            for source in ("tally", "bank"):
                with self.subTest(text=text, source=source):
                    self.assertAmbiguous(resolver.resolve(render(text, source, n), source), ids, names)
        self.assertResolved(resolver.resolve("Fostrel Hardware Supplies", "tally"),
                            by["Fostrel Hardware Supplies Pvt Ltd"], "lt1", names)

    def test_a_clear_winner_is_not_ambiguous(self):
        """When one party is clearly closer (the full name is given), the result is not ambiguous even though the sibling is close."""
        for kind, specs in (("suffix", SUFFIX_PAIRS), ("word", WORD_PAIRS)):
            for spec in specs:
                a, b, stem, others = pair_parties(kind, spec)
                conn, resolver, names = self.world([a, b] + others)
                for party in (a, b):
                    res = resolver.resolve(party.name, "tally")
                    with self.subTest(party=party.name):
                        self.assertResolved(res, party, "one", names)


# --------------------------------------------------------------------------- misspellings of non-head words
MISSPELL_KINDS = ("sub", "del", "ins", "swap")
MISSPELL_POSITIONS = ("second", "middle", "last")
VOWEL_SUB = {"a": "e", "e": "o", "i": "a", "o": "u", "u": "e"}
CONSONANT_CYCLE = "bcdfghjklmnpqrstvwxz"
SAME_LENGTH_UNRELATED = {
    7: ["Pottery", "Gallery", "Studios", "Florist", "Laundry", "Rentals"],
    8: ["Holidays", "Orchards", "Boutique"],
    9: ["Tailoring", "Greetings", "Gardening"],
    10: ["Properties", "Playground", "Restaurant"],
    11: ["Photography", "Hairdresser"],
    12: ["Conservatory", "Hairdressers"],
    13: ["Entertainment", "Photographers"],
    15: ["Conservatoriums"],
}
# head, word A, word B (one edit apart), input word (one edit from both, equal to neither)
SIBLING_NEAR = [("Zelkirk", "Plastics", "Plastiks", "Plastiqs"),
                ("Yondermoor", "Textiles", "Textilez", "Textilem"),
                ("Wrenhallow", "Hardware", "Hardwore", "Hardwere"),
                ("Vexholm", "Equipment", "Equipmant", "Equipmint"),
                ("Ulmbrook", "Earthworks", "Earthwurks", "Earthwirks"),
                ("Tarnstone", "Fabrication", "Fabrications", "Fabricationz"),
                ("Sedgemoor", "Stationers", "Stationery", "Stationerx")]
# head, word A, word B (three or more edits apart)
SIBLING_FAR = [("Orrinwick", "Hardware", "Hardwood"), ("Kelsterne", "Textiles", "Textures"),
               ("Quarterby", "Earthworks", "Earthmover"), ("Rushmere", "Fabrication", "Fabricator"),
               ("Sandhurst", "Plastics", "Plasters"), ("Marlowen", "Equipment", "Equipping")]
SPACING_STEPS = {"merge": ["sp_merge"], "split": ["sp_split"],
                 "head_merge": ["sp_head_merge", "sp_split"], "head_split": ["sp_head_split", "sp_split"]}


def sub_letter(ch):
    low = ch.lower()
    if low in VOWEL_SUB:
        new = VOWEL_SUB[low]
    elif low in CONSONANT_CYCLE:
        new = CONSONANT_CYCLE[(CONSONANT_CYCLE.index(low) + 1) % len(CONSONANT_CYCLE)]
    else:
        new = "x"
    return new.upper() if ch.isupper() else new


def misspell(word, kind, pos):
    """One edit that never touches the first letter: a substituted letter, a deleted letter, an inserted or doubled
    letter, or two adjacent letters swapped, at the second letter, the middle or the last letter."""
    n = len(word)
    i = {"second": 1, "middle": n // 2, "last": n - 1}[pos]
    if kind == "sub":
        return word[:i] + sub_letter(word[i]) + word[i + 1:]
    if kind == "del":
        return word[:i] + word[i + 1:]
    if kind == "ins":
        if pos == "second":
            return word[:1] + ("e" if word[1].lower() != "e" else "a") + word[1:]
        return word[:i + 1] + word[i] + word[i + 1:]
    j = n - 2 if pos == "last" else i
    if word[j].lower() == word[j + 1].lower():
        return None
    return word[:j] + word[j + 1] + word[j] + word[j + 2:]


def heavy(word):
    """Three substituted letters (second, middle, last): three edits from the word."""
    n = len(word)
    chars = list(word)
    for i in (1, n // 2, n - 1):
        chars[i] = sub_letter(chars[i])
    return "".join(chars)


def osa(a, b):
    """Edit distance counting a substitution, deletion, insertion or adjacent swap as one edit."""
    a, b = a.lower(), b.lower()
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def long_words(p):
    """Non-head words of 7 or more letters (the only words these tests misspell)."""
    return [w for w in p.words if len(w) >= 7 and w not in ("&", "and")]


def fair_edit(p, parties, word, new):
    """The edit is one edit, keeps the first letter, and is not within one edit of a word of a party that shares the head."""
    if new is None or new == word or new[0] != word[0] or osa(word, new) != 1:
        return False
    for q in parties:
        if q.id != p.id and q.head == p.head:
            for w in q.words:
                if osa(new, w) <= 1:
                    return False
    return True


def name_with(p, replacements, style="kept"):
    """The party's name with some words replaced; style 'kept' (suffix kept), 'dropped' (suffix dropped) or 'upper'."""
    core = " ".join(replacements.get(t, t) for t in p.core_tokens)
    full = core + (" " + p.suffix if p.suffix else "")
    return {"kept": full, "dropped": core, "upper": full.upper()}[style]


def single_edit_items(parties):
    """(party, word, misspelled word, kind, position): two fair one-edit misspellings per party with a long word."""
    items = []
    k = 0
    for p in parties:
        if p.pair or not long_words(p):
            continue
        word = long_words(p)[0]
        for ki in (0, 2):
            kind = MISSPELL_KINDS[(k + ki) % 4]
            for shift in range(3):
                pos = MISSPELL_POSITIONS[((k // 4) + shift) % 3]
                new = misspell(word, kind, pos)
                if fair_edit(p, parties, word, new):
                    items.append((p, word, new, kind, pos))
                    break
        k += 1
    return items


def one_word_parties(parties):
    return [p for p in parties if not p.pair and not p.shared and len(p.words) == 1 and len(p.words[0]) >= 7]


def two_word_parties(parties):
    return [p for p in parties if not p.pair and not p.shared and len(p.words) == 2
            and all(len(w) >= 7 for w in p.words)]


def unrelated_same_length(word, k):
    pool = SAME_LENGTH_UNRELATED.get(len(word))
    return pool[k % len(pool)] if pool else None




# --------------------------------------------------------------------------- other behaviour
def battery(parties):
    out = []
    classes = sorted(CLASS_PIPELINES)
    for i, p in enumerate(parties):
        if i % 2:
            continue
        out.append((p.name, "tally"))
        for j, cls in enumerate(classes):
            pipelines = CLASS_PIPELINES[cls]
            v = build_variant(p, pipelines[(i + j) % len(pipelines)])
            if v is not None:
                out.append((v[0], "tally"))
                if (i + j) % 3 == 0:
                    out.append((bank_desc(bank_name(v[0]), i + j), "bank"))
    for n, (p, length, cut, mode, full) in enumerate(truncations(parties)):
        if n % 17 == 0:
            out.append((bank_desc(cut, n), "bank"))
    out += [("Norvale Builders", "tally"), ("Fostrel Hardware", "tally"), ("Quendel Foods", "tally"),
            ("Calderin Motors", "tally"), (bank_desc("NORVALE BUILDERS", 1), "bank"),
            (bank_desc("QUENDEL FOODS", 2), "bank")]
    out += [(name, "tally") for name in NON_PARTY_LEDGERS]
    for n in range(3):
        out += [(d, "bank") for d in bank_nonparty_descriptions(n)]
    return out


class TestResolverBehaviour(ResolverCase):
    def test_result_does_not_depend_on_sap_row_order(self):
        """Inserting the same SAP rows in different orders gives the same results for names, variants, truncations, ambiguous and non-party inputs."""
        items = battery(self.parties)
        self.assertGreater(len(items), 200)
        expected = [self.resolver.resolve(t, s) for t, s in items]
        for seed in (1, 2, 3):
            conn = init_db(":memory:")
            self.addCleanup(conn.close)
            insert_parties(conn, self.parties, order_seed=seed)
            resolver = PartyResolver(conn)
            for (text, source), want in zip(items, expected):
                with self.subTest(seed=seed, source=source, text=text):
                    self.assertSameResult(resolver.resolve(text, source), want)

    def test_several_rows_of_one_party_count_as_one_party(self):
        """Five invoices per party give the same results as one, and a candidate list never repeats a party."""
        items = battery(self.parties)
        expected = [self.resolver.resolve(t, s) for t, s in items]
        conn = init_db(":memory:")
        self.addCleanup(conn.close)
        insert_parties(conn, self.parties, rows_per_party=5, order_seed=9)
        resolver = PartyResolver(conn)
        for (text, source), want in zip(items, expected):
            with self.subTest(source=source, text=text):
                got = resolver.resolve(text, source)
                self.assertSameResult(got, want)
                ids = [c["party_id"] for c in got["candidates"]]
                self.assertEqual(len(ids), len(set(ids)))

    def test_resolve_never_modifies_the_database(self):
        """After many resolves (including ambiguous, non-party and failing calls) every table and the change counter are unchanged."""
        before = db_state(self.conn)
        for text, source in battery(self.parties):
            self.resolver.resolve(text, source)
        for text in BLANK_TEXTS:
            with self.assertRaises(ValueError):
                self.resolver.resolve(text, "bank")
        with self.assertRaises(ValueError):
            self.resolver.resolve("Tavrik Steel Works", "sap")
        self.assertEqual(db_state(self.conn), before)

    def test_same_input_gives_equal_results(self):
        """Two calls with the same input return equal dicts, for resolved, ambiguous and non-party inputs."""
        for text, source in battery(self.parties):
            with self.subTest(source=source, text=text):
                self.assertEqual(self.resolver.resolve(text, source), self.resolver.resolve(text, source))

    def test_resolver_on_empty_sap_resolves_everything_to_nothing(self):
        """With no SAP rows every name, variant and bank description is a non-party; blank input still raises."""
        conn = init_db(":memory:")
        self.addCleanup(conn.close)
        resolver = PartyResolver(conn)
        for text, source in battery(self.parties):
            with self.subTest(source=source, text=text):
                self.assertNonParty(resolver.resolve(text, source), {})
        for text in BLANK_TEXTS:
            with self.assertRaises(ValueError):
                resolver.resolve(text, "tally")
        with self.assertRaises(ValueError):
            resolver.resolve("Tavrik Steel Works", "sap")

    def test_resolver_reads_sap_at_construction(self):
        """A resolver built before a SAP change keeps its old answers; a new resolver sees the new SAP."""
        newcomer = Party("PT900", "Evandrel", ["Anchorage", "Rigging"], "Pvt Ltd")
        names = dict(self.names)
        names[newcomer.id] = newcomer.name
        old = PartyResolver(self.conn)
        self.assertNonParty(old.resolve(newcomer.name, "tally"))
        insert_parties(self.conn, [newcomer])
        self.assertNonParty(old.resolve(newcomer.name, "tally"))
        self.assertNonParty(old.resolve(bank_desc(bank_name(newcomer.name), 1), "bank"))
        new = PartyResolver(self.conn)
        self.assertResolved(new.resolve(newcomer.name, "tally"), newcomer, "one", names)
        self.assertResolved(new.resolve(newcomer.core, "tally"), newcomer, "lt1", names)
        self.assertResolved(new.resolve(bank_desc(bank_name(newcomer.name), 1), "bank"), newcomer, "one", names)
        victim = party_by_name(self.parties, "Xylbert Developers Pvt Ltd")
        self.conn.execute("DELETE FROM sap_invoices WHERE party_id = ?", (victim.id,))
        self.conn.commit()
        self.assertResolved(old.resolve(victim.name, "tally"), victim, "one")
        self.assertResolved(new.resolve(victim.name, "tally"), victim, "one", names)
        newer = PartyResolver(self.conn)
        self.assertNonParty(newer.resolve(victim.name, "tally"), names)
        self.assertNonParty(newer.resolve(victim.core, "tally"), names)

    def test_a_different_sap_gives_different_answers(self):
        """Mutation: renaming a party in SAP moves the old name to non-party and the new name to that party (new resolver)."""
        victim = self.parties[3]
        new_name = "Orvendel Marine Works LLP"
        self.conn.execute("UPDATE sap_invoices SET party_name = ? WHERE party_id = ?", (new_name, victim.id))
        self.conn.commit()
        names = dict(self.names)
        names[victim.id] = new_name
        renamed = Party(victim.id, "Orvendel", ["Marine", "Works"], "LLP")
        resolver = PartyResolver(self.conn)
        self.assertResolved(resolver.resolve(new_name, "tally"), renamed, "one", names)
        self.assertNonParty(resolver.resolve(victim.name, "tally"), names)
        self.assertEqual(self.resolver.resolve(victim.name, "tally")["party_id"], victim.id)


if __name__ == "__main__":
    unittest.main()
