# Experimental opt-in running balance check

A structurally valid transaction table can violate the accounting identity
`previous balance + credit - debit = current balance`. This candidate rule
checks that arithmetic relationship, not whether the parser has preserved the
source accurately. A missing finding is **not validation**. Do not use this rule
as a financial decision, automatic correction or statement certification.

Use only if you know the rows are complete single-currency transactions in
ascending posting order, with unsigned debit/credit, a signed running balance,
and verified column meanings. Same-date rows must already be in posting order.
The rule does not guess language, number format, currency or transaction signs.

Create a TOML override (example uses fictional USD rows and exactly five
columns in date, currency, debit, credit, balance order):
```toml
[rules.params.running_balance]
enabled = true
headers = ["Date", "Currency", "Debit", "Credit", "Balance"]
currency = "USD"
order = "ascending"
decimal_format = "dot_2"
date_format = "iso"
blank_is_zero = false
```

For wider tables, give the entire exact ordered header list plus the distinct
role-to-header mappings. When the statement is known to use one currency but
does not contain a per-row currency column, explicitly declare that assumption
by setting `declared_currency_only = true`; otherwise include a `currency`
column mapping. Do not use this mode with mixed or unknown currencies. This
fictional ten-column example has an explicit leading title row, MM-DD dates
within a known single year, and grouped decimal amounts:
```toml
[rules.params.running_balance]
enabled = true
headers = ["Day", "Ref", "Description", "Withdraw", "Deposit", "Running", "Channel", "Note", "Region", "Type"]
currency = "USD"
declared_currency_only = true
order = "ascending"
decimal_format = "dot_2_grouped"
date_format = "mm_dd"
year = 2026
preamble_rows = 1
blank_is_zero = false

[rules.params.running_balance.columns]
date = "Day"
debit = "Withdraw"
credit = "Deposit"
balance = "Running"
```

Accepted number formats are dot-decimal plain ASCII integers or values with
one or two fractional digits (`dot_2`), with optional correctly grouped comma
thousands (`dot_2_grouped`). Other locale conventions, currency symbols,
parenthesized signs and negative debit/credit are unsupported. Balance can be
negative. `date_format = "iso"` requires YYYY-MM-DD; `"mm_dd"` requires a
user-supplied year and does not support year rollover. Up to five preamble rows
may be explicitly skipped, each one cell spanning the entire specified table
width. No opening-balance inference is made from the preamble.

```bash
pdf-parse-guard check parsed.md --engine mineru --config statement.toml --json
```

The first parseable transaction row only anchors the next one. An invalid or
incomplete row breaks continuity; a later parseable row starts a new anchor.
No comparisons cross tables/pages. If any visible parseable date contradicts
ascending order, even in otherwise invalid rows, the entire table is skipped.
Malformed, nested, unmapped tables, or tables with hidden/style-marked
attributes or merged transaction/header cells within their raw markup are skipped.
Supply explicitly isolated table markup that you have verified corresponds to
the intended transaction rows. Fallback extraction from Markdown is text-based:
it cannot see outer hidden ancestors, CSS classes/external styles, HTML comments
or fenced-code wrappers. This rule does not verify actual rendered visibility. Blank debit/credit is not zero by
default; set `blank_is_zero = true` only when that meaning is verified
(both blank still breaks continuity).
Repeated same-day dates are not proof of correct order. A single mismatch can
create subsequent discrepancies because the previous *parsed* balance is used
unchanged. Findings include table and physical one-based row index (including
preamble and header), and the signed difference; they do not repeat account
identifiers, transactions or balances. The default grade/risk labels are
unchanged: the CLI may still return exit code 0 and PASS_PRECHECK despite
a running balance warning. Inspect the individual JSON findings and original
sources rather than treating exit codes or grades as validation. Synthetic tests do not establish performance on real bank statements.
