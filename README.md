# Mini MIS reconciliation

Reads SAP invoices, Tally bank-book vouchers and a bank statement, links them to each other, flags
exceptions and works out the monthly MIS figures. Python standard library only; no packages to install.

## Run it

```
run --input <folder> --output <folder> [--keep-db]
```

`run` works as `bash run ...` or `./run ...` (Linux, macOS, Git Bash) and `run.cmd ...` (Windows). `python run ...` also works.

**Input folder** must hold these four files (other files and subfolders are ignored):

| File | Key column |
| --- | --- |
| `sap_invoices.csv` | Document No |
| `tally_vouchers.csv` | Voucher No |
| `bank_statement.csv` | Txn ID |
| `opening_balances.json` | |

**Output folder** (created if missing) gets the four deliverables:

- `matches.csv` (match_id, left_source, left_id, right_source, right_id, match_type, confidence, reason)
- `exceptions.csv` (source, record_id, exception_type, note)
- `mis_summary.json` (one entry per month, keyed `YYYY-MM`)
- `dashboard.html` (one self-contained page: month filter, the nine figures, exceptions by type, trend table)

A run also writes `mis.sqlite` into the output folder. It is rebuilt from scratch every run, so a different
dataset never inherits old rows. `--keep-db` keeps the file and adds to it instead (loads are upserts on the
natural keys, so repeating a run never duplicates). Every file is written under a temporary name and moved into
place only when the whole run has succeeded; a missing file or a bad header gives a one-line `error:` message and
leaves the output folder as it was. Months are taken from the dates in the files, so any number of months works.

**Python:** 3.7 or newer is needed (`date.fromisoformat`). It was written without newer syntax, but it has only
been run and tested on Python 3.14.6.

**Tests:** `python -m unittest discover -s tests`. Tests that need the real data pack read its folder from the
environment variable `MIS_DATA_DIR` and skip when it is unset or the folder is missing:

```
set MIS_DATA_DIR=<folder with the four input files>      (Windows)
export MIS_DATA_DIR=<folder with the four input files>   (Linux, macOS, Git Bash)
```

## Design in brief

Modules in `misrecon/`: `ingest` (CSV/JSON to SQLite), `parties` (name resolution), `refs` (reference parsing),
`reconcile` (all links), `exceptions`, `mis`, `dashboard`, `cli`.

1. **Ingest.** Files are validated (exact header names, required cells) and loaded in one transaction, all or
   nothing. Dates become `YYYY-MM-DD` (SAP `dd.mm.yyyy`, bank `dd/mm/yyyy`, Tally `1-Jul-26` and variants); amounts
   with Indian grouping become numbers rounded to 2 decimals.
2. **Party resolution.** The SAP customer/vendor ID is the canonical party. Tally ledger names and bank
   descriptions are mapped to it by word-level closeness: case, punctuation, `&`/`and`, dropped legal suffix,
   `(P)` for Pvt, honorifics, abbreviations (`Dev.`), acronyms (`RMC`), cut-off names and spacing differences
   (`Sai Krupa Earthworks` / `Saikrupa Earth Works`). Two equally close parties give "ambiguous" and no party. A name
   that shares only its first word with a party is not that party. No close SAP name means "not a party" (rent, GST,
   salaries, bank charges...).
3. **Reference parsing.** Invoice references (`Inv 2111`, `INV-2111`) become the bare number; supplier bills keep
   their letters (`SBC/897/26-27`). References are read from Tally narrations (including lists after one cue) and,
   for bank descriptions, from the reference-like tokens at the end of a structured description. Month-year tokens
   such as `JUL26` are not references.

### Reconciliation passes

There are two separate pools: **Tally to bank** and **SAP to Tally**. One voucher can therefore link both to a bank
line and to invoices. Each pass only looks at what the earlier passes left unmatched. The order is
"most certain first", and every link stores the reason it was made.

Tally to bank (a debit in Tally pairs with a bank credit, a credit with a bank debit):

1. **Duplicates.** Same party, side, amount and narration on the same or the next day: the later voucher is a
   duplicate and gets no links. Identical bank lines (same date, description, reference, side, amount): the later
   one is a duplicate. Both are left out of every later pass.
2. **Exact.** Cheque number first (a unique cheque number with the same party may fall up to 30 days after the
   voucher). Then same party, side and amount inside the date window; each voucher and bank line must be the
   other's unique closest candidate. One bank line for several vouchers of one party whose amounts add up to it
   (at most 5 vouchers, 20 candidates).
3. **Journals.** A monthly Journal for bank charges or interest links to every bank charge / interest line of that
   month and side whose amounts add up to it. Charges never match interest.
4. **Non-party vouchers** (rent, TDS, loan EMI, PF/ESI, GST, salaries): same amount, side, window and category to a
   bank line that is not a SAP party. Categories keep rent, TDS, loan and the rest from crossing.
5. **Amounts differ.** Same party and side, one clear candidate in the window, no exact-amount candidate, relative
   difference up to 20%: a fuzzy link with lower confidence. The mismatch is stored and becomes an exception.

SAP to Tally:

6. **By reference.** All references in the narration must belong to that party. The voucher amount must equal the
   invoices' cash due (gross minus TDS). Handles several invoices on one voucher and part payments.
7. **Mistyped references.** Same bill with a different period, or one digit different, accepted only if the
   amount then fits. Fuzzy link, marked in SQLite.
8. **No usable reference.** Party plus amount net of TDS: a single open invoice (any age), else subsets of up to
   5 of the 20 nearest open invoices posted on or before the voucher date. Part payments (see below).

Follow-ups for what is still unmatched: a receipt with exact party and amount may sit 7 days before to 1 day after
the voucher if the candidate is unique; several vouchers against one bank line whose amount is slightly different
(up to 20%) are linked as a group; a voucher booked on the wrong side (see assumptions); first parts in tenths of
the cash due.

**Why this order.** A reference plus amount is the surest evidence, so it goes first. Party plus amount net of TDS
is next, because TDS makes cash lower than the invoice. Fuzzier rules (amount differs, mistyped reference,
tenths) run last and only on leftovers, so they can never take a record that a surer rule could use.

**Date windows (voucher date to bank date).** Payments: 0 to 6 days after. Receipts: 2 days before to 1 day
after. Cheque-clearing bank lines (`CLG`, `CHQ`): up to 30 days after.

**TDS.** Expected cash = gross minus TDS, where TDS = rate x net amount rounded to the rupee, with +/- 1 rupee of
tolerance. The rate is one of 0, 0.1, 1, 2 or 10 percent and is learned per party from vouchers that name exactly
one invoice (the rate must fit every such voucher). A party with no such voucher tries all five rates and is
accepted only if exactly one fits.

**Part payments.** The first-part fractions are learned from vouchers marked "part payment" that carry a
reference, along with the rounding the payer used. The second part must equal the remaining balance. The
allocated amount of each SAP-to-Tally link is stored (net-of-TDS cash basis), and an invoice counts as covered
when its allocations reach its cash due within 1 rupee.

**Ties.** When two or more candidates are equally likely, no firm link is made. The tied pairs are written to
`matches.csv` as `review` (confidence 0.5) and kept in SQLite. A record in a tie with no firm link becomes a
`needs_review` exception.

## MIS figures (as implemented)

A month is any month that has a bank line or a voucher.

- `revenue`: net amount of Sales invoices posted in the month. `expenses`: the same for Purchase invoices.
- `net_cash_flow`: bank credits minus bank debits dated in the month.
- `closing_bank_balance`: balance on the last bank line of the month (file order).
- `receivables_outstanding` / `payables_outstanding`: gross amount of Sales / Purchase invoices posted on or before
  month end that are not fully covered. Covered means the allocations of linked vouchers **dated on or before month
  end** reach the invoice's cash due (gross minus TDS at the rate used when linking) within 1 rupee. A partly paid
  invoice counts at its **full gross**. Invoices posted before the first month are included.
- `top_5_vendors`: Purchase net amount posted in the month by vendor ID, shown under the SAP vendor name,
  highest first, ties by name.
- `unreconciled_count` / `unreconciled_amount`: bank lines dated in the month with no link to a Tally voucher dated
  on or before month end (review rows do not count as links; duplicate bank lines are included). The amount is the
  sum of absolute amounts.

All amounts are rounded to 2 decimals. Only Sales and Purchase document types exist in the data; any other type
would be ignored by these figures.

## Assumptions and decisions

- Every month in the input is processed, not only the first.
- Only `sap`-to-`tally` and `tally`-to-`bank` links exist; there are no SAP-to-bank links.
- Exceptions: one per record, the most specific of duplicate, amount_mismatch, needs_review, unmatched.
  `amount_mismatch` is on the Tally voucher, never the bank line. `duplicate` is on the later copy. An unpaid SAP
  invoice is not an exception and no exception is raised on SAP records. Exceptions use links over the whole period
  (a bank line linked to a later voucher is not "unmatched").
- A Tally voucher with no bank link is "unmatched" (not cleared in the data period); an unbooked bank line is
  "Bank charge not booked in Tally", "FD interest credited by bank, not booked in Tally" or "No entry in Tally".
- A receipt booked on a vendor ledger with a bank debit of the same amount (or a payment on a customer ledger with
  a bank credit) is treated as a payment (receipt) booked the wrong way round: it is linked to that bank line,
  reported as `amount_mismatch`, and matched to invoices on the side the bank shows.
- Identical-amount charge lines cannot be told apart. When a Journal is smaller than the lines available, the
  Journal links to all candidate lines except the unexplained ones; among identical lines the one with the highest
  Txn ID (later in file order) is left out. Several left-out lines of one amount get a note such as "2 of 6
  identical charges of Rs 10.00 each are not booked in Tally; cannot tell which". Only when two different sets of
  amounts of the same size could explain the gap are the candidate lines marked for review.
- The date windows and the cheque, follow-up and tolerance values are as listed above; they are constants at the top
  of `misrecon/reconcile.py`.
- Misspelling tolerance in names beyond spacing, abbreviations, acronyms and truncation is not implemented.
- A second SAP invoice for the same bill under a reformatted reference is not flagged as a duplicate.
- Bank references are read only from structured descriptions (mode, direction, code, name, then tail).

## Validation against the provided July answer key

`tools/score_july.py` compares an output folder with the provided July key. It is the only code that reads the key;
`run` never does.

```
python tools/score_july.py --output <output folder> --key <answer_key_july folder> --input <input folder> [--month 2026-07]
python tools/score_july.py --selftest
```

Links are compared as unordered (left, right) pairs, excluding `review` rows, for links whose voucher (or, for
Tally-to-bank, whose voucher or bank line) is dated in July. Exceptions are compared on (source, record_id,
exception_type) for July-dated records. MIS figures must be within 1 rupee and `top_5_vendors` must have the same
names in the same order. On the provided pack the result is: links precision 1.0, recall 1.0, F1 1.0; exceptions
F1 1.0; MIS 9 of 9 figures. August and September have no key, so they were only reviewed by hand.

## Known limits

- The rule-engine bonus (plain-English rules to `standard_records.csv`) was **not built**.
- The dashboard shows the trend as a table, not a chart.
- Matching uses Python loops over in-memory lists; fine for thousands of records, not for the volumes in
  `DESIGN.md` without the changes described there.
- Receipts booked more than 2 days before the bank date are linked only by the unique-candidate follow-up (7 days);
  anything further stays unmatched and is reported.
- Tested only on Python 3.14.6.
