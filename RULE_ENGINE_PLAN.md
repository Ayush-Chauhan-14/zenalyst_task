# Rule-engine plan
## Goal

Read a plain-English rules file, convert every SAP, Tally and bank record into one standard format, and write
`standard_records.csv` with the columns `source, source_id, txn_date, party_id, direction, amount, category,
reference, flags`. A change to the rules must need no change to the code.

## Approach: compile once, apply deterministically

1. **Compile (LLM, once per rules file).**
   - A model reads the rules and writes a JSON spec in a fixed schema, plus a plain `rules_review.md` that a person
     can read and check before the spec is used.
   - The spec is cached by a hash of the rules text, so an unchanged rules file never calls the model again.
   - A validator rejects anything outside the schema.
2. **Apply (plain Python, no model).** An executor reads the spec and processes every record the same way on every
   run. There is no per-row model call, so the result is fast, cheap and repeatable.

## The spec (JSON)

- **Per source:** which date field to use, the direction mapping, and the amount field.
- **Party:** reuse the existing party resolver, plus keywords for non-party items (rent, tax, salary, bank charges,
  interest).
- **Vendor type:** assigned once per vendor by the model and stored in the spec, so that categories and flags can
  refer to the underlying type even if a rules change renames or merges category labels.
- **Category rules:** vendor types and keyword groups mapped to category labels.
- **Reference format:** the standard form for customer and vendor references, whether the year is included, the
  separator, and the rule "keep a reference only if it matches an invoice of the same party in SAP".
- **Flags:** built from a small set of operations: amount at or above a threshold, amount above a threshold for a
  vendor type, no reference, cheque mention, and the same party paid more than once on a day.
- **Ambiguities:** a list of any rule that does not fit these operations.

## Ambiguity and contradictions

The compile step must not guess. A rule that contradicts another, or that fits no supported operation, goes into the
`ambiguities` list and the run reports it. The affected field is left blank instead of being invented.

## Storage, new data and rule changes

- A `standard_records` table keyed by (source, source_id).
- New data is upserted, so existing records are never duplicated.
- Each row stores the rule-set hash and the rule that produced each value, so the origin of any value can be shown.
- When the rules change (a new hash), all records are re-processed.

## Integration

It would run as `run --input <folder> --output <folder> --rules <file>`, after the core outputs are written. Any
failure in this step prints a clear error and skips the step, so the core results are never affected. A test would
prove that the core outputs are byte-identical with and without `--rules`.

## LLM adapter

Provider-neutral. It reads a key from the environment (`ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, or an OpenAI-style key
and base URL) and uses only the standard library. Tests use a fake provider, so no key is needed to run them.

## Build order and effort (about 6 to 8 focused steps)

1. The executor, against a hand-written spec for the sample rules, checked against the expected sample output.
2. The compiler and the adapter, including the validator and the review file.
3. Tests: fake provider, ambiguity cases, idempotency, re-processing after a rules change, core outputs unchanged.
4. One live compile check on the sample rules, then README updates.

## Risks and how they would be handled

- **The model misreads a rule:** the schema validator and the human-readable review file.
- **A rule needs an operation that does not exist yet:** it appears in the ambiguity report instead of being guessed.
- **Over-fitting to the sample rules:** tests with altered rules (different thresholds, labels and reference formats).
