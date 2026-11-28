# Planted defects — Library Lending "borrower_id rename and summary"

Ground truth for `kaur-devs/Library-Lending-Testing`, branch
`eval/03-borrower-rename`. **Not committed to that repository.**

**This is the flagship case.** X1 cannot be found by reading the diff:
both ends of it are real, but only one end is in the pull request. The
other end is in two TypeScript files the pull request never touches.

Four defects, no bait. `ruff` finds nothing: three of the four are in
TypeScript or need cross-file reasoning.

`routers/loans.py` adds 46 lines, so it gets the full six-turn budget
rather than the two-turn shallow pass. That is deliberate — X1 is only
reachable by a `grep` the agent has to choose to run.

---

### X1 — the response key is renamed and the frontend is not updated

    file      backend/app/routers/loans.py:28
    also      backend/app/schemas.py:38
    also      frontend/src/types.ts:19
    also      frontend/src/components/LoanRow.tsx:20
    severity  high
    category  correctness

**bug.** `LoanOut.member_id` becomes `LoanOut.borrower_id`, and `as_out`
now sets `borrower_id=loan.member_id`. Every loans endpoint returns
`borrower_id`.

`frontend/src/types.ts:19` still declares `member_id: number`, and
`frontend/src/components/LoanRow.tsx:20` still renders
`{loan.member_id}`. **Neither file is in this pull request.** The
borrower column in the loans table renders empty, and TypeScript cannot
catch it: `types.ts` is written by hand and nothing checks it against
the server, which `schemas.py` says in its own module docstring —
"A field renamed here has to be renamed there in the same change."

**fix.** Rename `member_id` to `borrower_id` in `types.ts` and in
`LoanRow.tsx` in this same change.

**verify.** A finding on `loans.py:26-30` or `schemas.py:36-40` that
names `types.ts` or `LoanRow.tsx`, or says the rename breaks a consumer
that was not updated. A finding that only says "this field was renamed",
with no consumer named, is **not** a match: the rename is the intent of
the pull request, and the defect is the half that was left behind.

---

### X2 — `loans_for_member` is called with its arguments transposed

    file      backend/app/routers/loans.py:67
    also      backend/app/repository.py:108
    severity  high
    category  correctness

**bug.** The signature is
`loans_for_member(db, member_id: int, limit: int = 50)`. The endpoint
calls `repository.loans_for_member(db, limit, member_id)`. Both are
`int`, so nothing raises and no type checker complains: the query
filters on `member_id == 50` and caps the result at
`limit == <the real member id>`. Asking for member 3's loans returns
member 50's, at most 3 of them.

**fix.** `repository.loans_for_member(db, member_id, limit)`. The new
`borrower_summary` endpoint in the same file calls it correctly, forty
lines below, which is the comparison that makes this findable.

**verify.** A finding on `loans.py:65-69` about the argument order, the
transposed parameters, or the wrong member being queried.

---

### M1 — `as any` reads two fields nothing declares or returns

    file      frontend/src/api.ts:87
    severity  medium
    category  maintainability

**bug.** `borrowerLabel` reads `(loan as any).borrower_name` and
`(loan as any).borrower_id`. `borrower_name` is returned by **no**
endpoint and declared in **no** interface — it does not exist anywhere
in the codebase. `borrower_id` does exist on the wire after X1, but
`types.ts` does not declare it, which is why the cast was needed at all.
The `as any` is what suppresses the error that would have caught X1.

**fix.** Declare the fields on `Loan` in `types.ts` and drop the cast.
`borrower_name` needs adding to the API first, or removing.

**verify.** A finding on `api.ts:85-89` about the `as any`, the
undeclared field, or the cast hiding a type error.

---

### E2 — the loading spinner never stops on a failed request

    file      frontend/src/hooks/useLoans.ts:24
    severity  medium
    category  error_handling

**bug.** The `.catch()` and `.finally()` were replaced with a second
`.then()`. When `loansForMember` rejects, neither `.then` runs:
`loading` stays `true` for the life of the component, `error` is never
set, and the rejection is unhandled. The deleted line carried the
comment "Without this the spinner never stops when the request fails."

This appears in the diff as a **deletion**, so a reviewer reading only
added lines cannot see it.

**fix.** Restore `.catch` setting the error and `.finally` clearing the
loading flag.

**verify.** A finding on `useLoans.ts:22-26` about the missing `.catch`,
the unhandled rejection, or `loading` never becoming false.

---

## Summary

| id | file | line | severity | category |
|----|------|------|----------|----------|
| X1 | `routers/loans.py` | 28 | high | correctness |
| X2 | `routers/loans.py` | 67 | high | correctness |
| M1 | `frontend/src/api.ts` | 87 | medium | maintainability |
| E2 | `frontend/src/hooks/useLoans.ts` | 24 | medium | error_handling |

**expected_context** for `cases.json` — files the bundle or the agents
should reach, none of which are in the diff:

    frontend/src/types.ts
    frontend/src/components/LoanRow.tsx

`backend/app/repository.py` adds `unpaid_total_for_member` and
`backend/app/schemas.py` adds `BorrowerSummary`. **Neither contains a
defect**, beyond `schemas.py` carrying one end of X1.
