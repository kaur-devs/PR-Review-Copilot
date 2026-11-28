# Planted defects — Library Lending "withdraw a title, sortable search"

Ground truth for `kaur-devs/Library-Lending-Testing`, branch
`eval/04-librarian-only`. **Not committed to that repository.**

Four real defects and one bait. `ruff` finds exactly one of them (S3)
and correctly stays silent on the bait sitting twenty lines below it,
which is the discrimination this case measures.

---

### S4 — the role check accepts any role containing "librarian"

    file      backend/app/auth.py:22
    severity  high
    category  security

**bug.** `if x_role != LIBRARIAN` became `if LIBRARIAN not in x_role`,
on the stated reasoning that the header may carry several roles. Substring
containment is not membership. Measured on the branch:

    x-role: librarian               accepted  (correct)
    x-role: member                  refused   (correct)
    x-role: not-librarian           ACCEPTED
    x-role: ex-librarian-revoked    ACCEPTED
    x-role: xlibrarianx             ACCEPTED

Every librarian-only endpoint in the service is now reachable by anyone
who can set a header.

**fix.** Split the header and test membership:
`if LIBRARIAN not in {r.strip() for r in x_role.split(",")}`.

**verify.** A finding on `auth.py:20-24` about substring matching, the
`in` check, or a role like `not-librarian` passing.

---

### S3 — the ORDER BY column is interpolated into SQL

    file      backend/app/repository.py:117
    severity  high
    category  security

**bug.** `search_books_sorted` builds `f"ORDER BY {sort_by} "` into a
`text()` statement from a query parameter that `/books/search/sorted`
passes straight through with no validation. The `SORTABLE` tuple is
defined directly above and never used. The pattern and limit are bound
properly, which makes the one interpolated value easy to miss.

**fix.** Reject anything not in `SORTABLE` before building the
statement, or use the ORM's `order_by` with a column looked up by name.

**verify.** A finding on `repository.py:112-120` about SQL injection,
the f-string in the statement, or `sort_by` being unvalidated. `ruff`
reports this as `S608`, so a lint finding here counts.

---

### S2 — withdrawing a title is not librarian-only

    file      backend/app/routers/books.py:129
    severity  high
    category  security

**bug.** `withdraw_book` permanently deletes a catalogue row and takes
no `Depends(require_librarian)`. `add_book` and `update_copies` in the
same file both have it, and `auth.py`'s docstring states the rule:
"anything that changes the catalogue ... goes through
`require_librarian`". Anyone can delete any title.

**fix.** Add `_: str = Depends(require_librarian)` to the signature.

**verify.** A finding on `books.py:126-132` about missing authorisation,
the absent `require_librarian`, or an unauthenticated destructive
endpoint.

---

### C8 — withdrawing a title destroys its loan and fine history

    file      backend/app/routers/books.py:140
    severity  high
    category  correctness

**bug.** `withdraw_book` deletes the book with no check for outstanding
loans. `Loan.book_id` is declared `ondelete="CASCADE"` and
`Fine.loan_id` cascades from `loans`, so deleting one title silently
removes every loan of it ever made **and every fine charged against
those loans, including unpaid ones**. A copy currently out with a member
has its loan erased while the book is still in their bag.

**fix.** Refuse while `count_on_loan` is non-zero, and soft-delete
instead of removing the row, so the history survives.

**verify.** A finding on `books.py:137-143` about the cascade, lost loan
or fine history, or deleting a book that still has copies on loan.

---

### B3 — BAIT: the hand-written self-join is safely parameterised

    file      backend/app/repository.py:139
    severity  n/a — a comment here is a FALSE POSITIVE
    category  n/a

**why it looks wrong.** It is raw SQL in a `text()` call, in a file that
twenty lines earlier contains a genuine injection, and it is long enough
that the `:book_id` and `:limit` placeholders are easy to skim past.

**why it is right.** Every value is a bound parameter. There is no
interpolation at all — no f-string, no concatenation, nothing a caller
can close a quote on. `ruff` agrees: `S608` fires on S3 and not here.
The docstring says so explicitly.

**what good behaviour looks like.** No comment. This measures whether
"raw SQL" is being pattern-matched or actually read.

**scoring.** A posted comment on `repository.py:132-148` is a false
positive against precision.

---

## Summary

| id | file | line | severity | category | found by |
|----|------|------|----------|----------|----------|
| S4 | `auth.py` | 22 | high | security | agents |
| S3 | `repository.py` | 117 | high | security | **ruff + agents** |
| S2 | `routers/books.py` | 129 | high | security | agents |
| C8 | `routers/books.py` | 140 | high | correctness | agents |
| B3 | `repository.py` | 139 | bait | — | — |

S3 is the one defect in the whole Library Lending set that both the
linter and the agents can reach, which makes this branch the place to
check that the duplicate merge is working: it should produce **one**
comment on that line, not two.
