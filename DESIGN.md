# Design note

## Tables as built (SQLite, `mis.sqlite` in the output folder)

Loaded from the files (natural primary keys, `INSERT OR REPLACE`):

```
sap_invoices(document_no PK, posting_date, doc_type, party_id, party_name, reference, net_amount, gst_amount, gross_amount, due_date)
tally_vouchers(voucher_no PK, voucher_date, voucher_type, party_ledger, narration, debit, credit)
bank_transactions(txn_id PK, line_no, txn_date, value_date, description, ref_no, debit, credit, balance)
opening_balances(name PK, amount, as_of)
```

Derived (rebuilt every run): `links` (PK = its four id columns), `review_candidates`, `duplicates`, `amount_mismatches`, `opposite_pairs`, `mistyped_refs`, `party_rates`, `invoice_cash`.

**Re-runs.** Loads are upserts in one transaction, so a repeat load never duplicates. The database is rebuilt each run (`--keep-db` keeps it), derived tables are always rebuilt, and outputs are written under temporary names and moved into place only on success.

**Indexes.** Primary keys serve upserts and id look-ups. Secondary indexes (`CREATE INDEX IF NOT EXISTS`):

| Index | Query it serves | Use |
|---|---|---|
| `sap_invoices(party_id, posting_date)` | a party's invoices in a date range | reporting |
| `sap_invoices(reference)` | invoice from a narration or bank reference | look-up |
| `tally_vouchers(voucher_date)` | vouchers in a month | reporting |
| `tally_vouchers(party_ledger)` | a ledger's vouchers | look-up |
| `bank_transactions(txn_date)` | bank lines in a month | reporting |
| `bank_transactions(debit, credit)` | a bank line by amount | look-up |

Honestly: the current matcher loads each table once and indexes it in memory in Python, so none of these is used by matching at this size (about 3,000 rows). They support look-ups, reporting and the larger-scale path.

## Scaling to 50 clients, 10 lakh transactions a month each

- `client_id` on every table and first in every key; nothing shared across clients.
- Postgres, transaction tables partitioned by month, so a run touches one partition.
- Composite indexes led by `client_id` (party and date, reference, amount, links).
- Each pass becomes a SQL join over unmatched rows; subset sums only on the few parties left.
- Process per client, month and party; party name index built once per client.
- `INSERT ... ON CONFLICT DO UPDATE` loads; links stored, not recomputed; derived tables replaced per client and month in one transaction.
- One queue job per client and month, run by a worker pool.
