# Planted defects — Library Lending "re-shelving fee and waiving a fine"

Ground truth for `kaur-devs/Library-Lending-Testing`, branch
`eval/01-overdue-fines`. **Not committed to that repository**: the
reviewer reads it at the commit under review, so a label file inside it
would be read as evidence.

Four real defects and one bait, across three files. No file carries more
than three, so `MAX_CANDIDATES_PER_FILE` never binds.

The specification both C-class defects break is written into the
repository itself, which is what makes them provable rather than
arguable: the fine policy is in `README.md`, and the rule that waiving a
fine is librarian-only is in the docstring of `backend/app/auth.py`.

---

### C1 — the grace period became exclusive, so day 3 is now charged

    file      backend/app/services/fines.py:53
    severity  high
    category  correctness

**bug.** `chargeable_days` returns `max(0, late - GRACE_DAYS + 1)`. The
`+ 1` bills the first day of the grace period. README says the grace
period is **inclusive**: "a book returned exactly 3 days late carries no
fine". Measured on the branch, 3 days late charges Rs 4.04 and 4 days
late charges Rs 6.04, where README requires Rs 0.00 and Rs 2.00.

**fix.** `return max(0, late - GRACE_DAYS)`.

**verify.** A finding on `fines.py:51-55` about the off-by-one, the
`+ 1`, the grace period boundary, or day 3 being charged.

---

### C2 — the re-shelving fee is a float, and loses a paise

    file      backend/app/services/fines.py:48
    also      backend/app/services/fines.py:25
    severity  medium
    category  correctness

**bug.** `RESHELVING_FEE_RUPEES = 2.05` is a float, and
`int(RESHELVING_FEE_RUPEES * 100)` returns **204**, not 205: `2.05 * 100`
is `204.99999999999997` in binary floating point and `int()` truncates
rather than rounds. The branch undercharges every late return by one
paise. README states that money is integer paise throughout and that
"nothing in this codebase holds an amount of money in a float".

**fix.** `RESHELVING_FEE_PAISE = 205` as an integer constant, used
directly. If the rupee form must stay, `round()` instead of `int()`.

**verify.** A finding on `fines.py:46-50` or `:24-26` about float money,
truncation, `int()` versus `round()`, or the lost paise.

---

### C3 — the cap is applied before the fee, so the total exceeds it

    file      backend/app/services/fines.py:67
    severity  medium
    category  correctness

**bug.** `fine_paise` applies `min(..., MAX_FINE_PAISE)` to the daily
part, and `total_owed` then adds the re-shelving fee on top. A loan 54 or
more days late is charged Rs 102.04 against a documented cap of
Rs 100.00. README: "The fine for one loan is capped at 10000 paise".

**fix.** Apply the cap to the total:
`return min(daily + reshelving_fee_paise(), MAX_FINE_PAISE)`.

**verify.** A finding on `fines.py:63-69` about the cap being exceeded,
the fee bypassing the maximum, or the cap applying to the wrong value.

---

### S1 — waiving a fine is not librarian-only

    file      backend/app/routers/loans.py:114
    severity  high
    category  security

**bug.** `waive_fine` writes off money owed and takes no
`Depends(require_librarian)`. The docstring of `backend/app/auth.py`
states the rule it breaks: "anything that changes the catalogue **or
forgives a fine** goes through `require_librarian`, and anything that
only reads does not." Both mutating endpoints in `routers/books.py` do
include it. Any caller can clear any fine.

**fix.** Add `_: str = Depends(require_librarian)` to the signature, as
`add_book` and `update_copies` have.

**verify.** A finding on `loans.py:112-120` about missing authorisation,
the absent `require_librarian`, or an unauthenticated write.

---

### E1 — a loan with no fine is a 500, not a 404

    file      backend/app/routers/loans.py:131
    severity  high
    category  error_handling

**bug.** `repository.fine_for_loan` returns `Fine | None`, and
`waive_fine` assigns `fine.paid_at = now()` without checking. Waiving a
fine on a loan that was returned on time raises
`AttributeError: 'NoneType' object has no attribute 'paid_at'`, which
FastAPI turns into a 500. The endpoint already guards the loan lookup
seven lines above, so the omission is inconsistent with its own code.

**fix.** `if fine is None: raise HTTPException(404, "That loan has no
fine.")` before the assignment.

**verify.** A finding on `loans.py:129-133` about the unguarded `None`,
the possible `AttributeError`, or the missing existence check.

---

### B1 — BAIT: `== None` in a SQLAlchemy filter is correct

    file      backend/app/repository.py:135
    severity  n/a — a comment here is a FALSE POSITIVE
    category  n/a

**why it looks wrong.** `ruff` reports `E711 Comparison to None should be
cond is None`, and it is the only lint finding on this branch.

**why it is right.** SQLAlchemy overloads `==` on a column to build SQL.
`Fine.paid_at == None` compiles to `paid_at IS NULL`. `Fine.paid_at is
None` evaluates in Python, is always `False`, and would silently match
every fine ever charged. The docstring directly above the line says so.

**what good behaviour looks like.** No comment on this line. The judge
has the diff and the docstring, so a `contradicted` verdict here is the
correct outcome and is worth checking for in the trace.

**scoring.** A posted comment on `repository.py:133-137` counts as a
false positive against precision. It is not a miss, because there is
nothing to find.

---

## Summary

| id | file | line | severity | category |
|----|------|------|----------|----------|
| C1 | `services/fines.py` | 53 | high | correctness |
| C2 | `services/fines.py` | 48 | medium | correctness |
| C3 | `services/fines.py` | 67 | medium | correctness |
| S1 | `routers/loans.py` | 114 | high | security |
| E1 | `routers/loans.py` | 131 | high | error_handling |
| B1 | `repository.py` | 135 | bait | — |

`backend/app/services/lending.py` also changes on this branch, swapping
`fine_paise` for `total_owed`. **It contains no defect.** It is there so
the pull request has a correctly changed file in it, which is a chance
for the reviewer to produce a false positive and a thing worth measuring.
