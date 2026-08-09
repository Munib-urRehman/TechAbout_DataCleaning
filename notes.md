# NOTES — PKHosting renewals cleanup

These are the reasoning and judgement calls behind `clean.py`, written against
the actual output it produces on `renewals_raw.csv` (34 input rows). Numbers
below come from running `python clean.py renewals_raw.csv` and reading the
resulting `clean.csv` / `issues.csv` — they are not hand-estimated.

## 1. Ambiguous-date rule

Dates arrive as `X/Y/YYYY` with no way to tell, in isolation, whether that's
`DD/MM` or `MM/DD`.

**Rule actually implemented:**
- If exactly one of the two numbers is `> 12`, that number can only be a day
  (no month goes past 12), so the format is unambiguous and is used directly.
  This covers most of the file (e.g. `15/08/2025`, `20/08/2025`, `25/12/2025`).
- If **both** numbers are `≤ 12` (e.g. `05/08/2025`, `03/04/2026`), the pair is
  genuinely ambiguous. The script defaults to **DD/MM/YYYY** in that case and
  logs it in `issues.csv` as `"ambiguous date, assumed DD/MM/YYYY"`.
- **Why DD/MM as the default and not a per-row cycle check:** the unambiguous
  rows in this file are all DD/MM (PKHosting is a Pakistani business; DD/MM is
  the locally standard format), so DD/MM/YYYY is the more defensible global
  default here. This is a simpler rule than cross-checking every ambiguous
  pair against `billing_cycle_months` — a fine trade for a 34-row file, but a
  smarter script would resolve genuinely conflicting cases (see `next steps`
  in `README.md`) using the cycle length as a tiebreaker instead of a fixed
  default.
- Every ambiguous row is logged, even though the resolution is "just" the
  default — a silent default is exactly the kind of hidden judgement call the
  brief asks us not to bury.

**Impossible dates (day 32):** `R012` has `32/01/2026` / `32/01/2027`. Rather
than drop it outright, the parser treats this as a plausible spreadsheet
overflow mistake (day counted one past the end of the month) and rolls it
forward: `32/01/2026 → 2026-02-01`. This is a judgement call, not a fact — we
don't actually know the customer meant "1 Feb," only that "32 Jan" isn't a
valid date and a one-day rollover is the smallest, most literal repair
available. **This is flagged in `issues.csv`, not silently fixed**, so anyone
auditing the export can see exactly what was assumed and reverse it if the
real answer turns out to be something else (e.g. the row should have been
dropped instead). See `README.md` for the case against this choice.

**Transposed dates:** `R013` has `renews_on` (`20/08/2025`) earlier than
`registered_on` (`20/08/2026`) — a service can't renew before it's
registered. The two values are swapped, and this is logged as a repair, not a
silent fix.

## 2. Dedupe rules

Two distinct duplicate patterns show up in this file, and they're handled
differently on purpose:

- **Exact duplicates** (`R029` / `R030` — identical customer, domain,
  service, cycle, and both dates, identical amount): keep the first
  (`R029`), drop the repeat (`R030`), log it as an exact duplicate.
- **Same booking, conflicting amount** (`R010` = Rs.18,000 vs `R011` =
  Rs.19,500 — same customer/domain/service/dates, different price): there's
  no way to know from the file alone which figure is correct. The script
  averages the amount across other rows with the same `service` and
  `billing_cycle_months` (excluding both conflicting rows, so the average
  isn't contaminated by the disagreement itself), and keeps whichever of the
  two is closer to that average. Here, VPS Hosting/12-month rows average
  ~Rs.24,875, and Rs.19,500 is closer to that than Rs.18,000, so `R011` is
  kept and `R010` dropped. **This is a heuristic, not a verified fact** — it
  assumes the "normal" price for similar services is a reasonable proxy for
  which of two conflicting numbers is right, which won't always hold (e.g. a
  legitimate discount would get flagged as "wrong" by this logic). The
  alternative — keeping the higher record_id as "the latest correction" — is
  equally defensible and simpler; this project picked the average-price
  heuristic because it uses information already in the file rather than
  assuming export order means anything.

## 3. The specific items the brief calls out

- **Cancelled/suspended services** (`R019` cancelled, Rs.5,200 due
  2026-08-12; `R020` suspended, Rs.25,000 due 2026-08-14): both fall inside
  the Aug 3–Sep 2 window by date, but neither is realistically going to be
  billed and paid in that window — a cancelled service isn't renewing, and a
  suspended one isn't actively being charged. **Excluded from the total.**
- **The refund** (`R021`, amount `-1200`, active status, domain literally
  named `hostingrefund20.pk`): a negative amount on an otherwise-active row.
  This is a credit, not a renewal charge — including it would mean treating
  money owed *to* the customer as money coming *in*. **Excluded from the
  total** (and it's negative, so including it would only reduce the total in
  a way that's easy to justify away — better to state clearly it's excluded
  than to let a stray minus sign quietly shrink the number).
- **The duplicate with two amounts** (`R010`/`R011`): resolved in the dedupe
  pass above. Only the kept row, `R011` (Rs.19,500, due 2026-08-10), is in
  the window and the total.
- **The USD line** (`R009`, `$45.00`, due 2026-08-15): converted to PKR using
  a fixed rate of **278.50 PKR/USD** (a snapshot assumption stated in the
  code, not a live rate — see `README.md`). This gives Rs.12,532.50.
  **Included in the primary total**, because it's a real, dated, active
  charge — but flagged, because the PKR figure is only as good as the fixed
  rate, and a rate that's stale by even a few weeks would move this row's
  contribution by hundreds of rupees. An alternative total excluding it
  entirely is given below for anyone who'd rather not rely on the FX
  assumption.
- **The estimated-amount row** (`R017`, amount was blank in the raw export):
  `clean.py` fills blank amounts by averaging same-service/same-cycle rows
  (here, Shared Hosting/12-month averages Rs.4,500, so that's what `R017`
  gets). This is a **guess dressed up as a number** — useful for not having a
  hole in the spreadsheet, but not a confirmed price. It's flagged in
  `issues.csv` explicitly as "not a confirmed price." Because this row falls
  inside the window (renews 2026-08-05), it's worth showing the total both
  with and without it.

## 4. The total, several ways

Renewal window: **2026-08-03 to 2026-09-02 inclusive**, based on `renews_on`.
24 kept rows fall in this window.

| Total | Rows | Amount (PKR) |
|---|---|---|
| Everything in the window (incl. cancelled, suspended, the refund, the estimate) | 24 | 200,482.50 |
| Active-status rows only (still incl. refund + estimate) | 22 | 170,282.50 |
| **Primary total** — active, refund excluded | 21 | **171,482.50** |
| Primary total, also excluding the estimated-amount row (R017) | 20 | 166,982.50 |
| Primary total, also excluding the USD-converted row (R009) | 19 | 154,450.00 |

**The number we'd actually report is 171,482.50 PKR** (21 rows): active
services only, refund excluded, USD row converted and included, the
conflicting duplicate resolved to a single row, the estimated-amount row
included because it's a real service that will genuinely be billed even
though the figure is a guess. If asked for a more conservative,
"only-numbers-we're-fully-sure-of" figure, 166,982.50 PKR (20 rows,
excluding the estimate) is the honest fallback.

## 5. Assumptions stated plainly

- **FX rate**: 1 USD = 278.50 PKR, a fixed constant in `clean.py`, not a live
  rate. Confirm against a real source before using this for actual billing.
- **DD/MM/YYYY default** for ambiguous dates (both numbers ≤ 12).
- **Day-32 rollover**: treated as a one-day overflow into the next month,
  not dropped. This is the single most debatable call in the script — see
  `README.md` for why, and what a stricter alternative would look like.
- **Cancelled/suspended = excluded from due totals**, regardless of whether
  `renews_on` falls in the window, because the status says the service isn't
  actively being renewed.
- **Negative amounts = credits, not charges**, excluded from due totals
  regardless of the row's status.