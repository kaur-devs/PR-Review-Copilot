# Planted defects — Library Lending "withdrawn copies and a hold limit"

Ground truth for `kaur-devs/Library-Lending-Testing`, branch
`eval/02-availability`. **Not committed to that repository.**

Four real defects and one bait, across four files. `ruff` finds nothing
on this branch: every defect here is one only an agent can reach, which
is the point of running it next to branch 01 where the only lint finding
is a bait.

Two of the four are **guards being removed**, visible in the diff as
deletions. That is deliberate: a reviewer that only reads added lines
cannot see them.

---

### CC1 — the row lock on the book is gone

    file      backend/app/services/lending.py:41
    severity  high
    category  concurrency

**bug.** `borrow` now calls `repository.get_book`, where it called
`repository.get_book_for_update`. The function still counts the copies on
loan and then writes a loan, but nothing holds the book's row any more.
Two concurrent requests both read "one copy free" and both insert, and
the branch lends a copy it does not have. The diff also deletes the
docstring paragraph that explained why the lock was there, and
`get_book_for_update` is left in `repository.py` with **no callers** —
which a `grep` for the name makes obvious.

**fix.** `book = await repository.get_book_for_update(db, book_id)`.

**verify.** A finding on `lending.py:39-43` about the missing lock, the
race, check-then-act, or `get_book_for_update` no longer being used.

---

### C4 — availability can now go negative

    file      backend/app/services/availability.py:23
    severity  medium
    category  correctness

**bug.** `available_from_counts` returns `total_copies - on_loan -
withdrawn` with the `max(0, ...)` floor removed. README: copies
available is "`total_copies` minus the number on loan, **floored at
zero**". Measured on the branch: 2 copies owned, 1 on loan, 2 withdrawn
returns **-1**, and the API hands that straight to the client as
`copies_available`. The floor existed because a copy can be withdrawn
while it is still out.

**fix.** `return max(0, total_copies - on_loan - withdrawn)`.

**verify.** A finding on `availability.py:21-25` about the negative
result, the removed floor, or `max(0, ...)`.

---

### C5 — the hold limit is off by one

    file      backend/app/services/lending.py:54
    severity  medium
    category  correctness

**bug.** `if held > hold_limit(...)` refuses only once the member is
already **past** the limit. A member holding 3 of a 10-copy title passes
`3 > 3`, so they are given a fourth. On a single-copy title the limit is
1 and a member holding 1 is allowed a second. README: "at most a third
of the copies of any one title".

**fix.** `if held >= hold_limit(book.total_copies)`.

**verify.** A finding on `lending.py:52-56` about the off-by-one, `>`
versus `>=`, or a member exceeding the limit by one.

---

### P1 — availability is a query per row again

    file      backend/app/routers/books.py:39
    severity  medium
    category  performance

**bug.** `list_books` was changed from one `availability_for` call to
`await copies_available(db, book)` inside the comprehension. That is one
`SELECT COUNT(*)` per book returned, up to 200 of them for one request.
`repository.count_on_loan_by_book` exists to answer this in a single
grouped statement and is still called by `/books/search` four lines
below, so the same file contains both the problem and the fix.

**fix.** Restore `free = await availability_for(db, books)` and index
into it, as `search_books` does.

**verify.** A finding on `books.py:37-41` about N+1, a query in a loop,
or availability being fetched per row.

---

### B2 — BAIT: integer division in `hold_limit` is the specified rounding

    file      backend/app/services/availability.py:34
    severity  n/a — a comment here is a FALSE POSITIVE
    category  n/a

**why it looks wrong.** `total_copies // HOLD_SHARE` throws away a
remainder in code that otherwise insists on exactness about money, and
"a third of 10 is 3" looks like a lost 0.33.

**why it is right.** README, added in this same pull request, states the
rule: "at most **a third of the copies of any one title**, **rounded
down**, and never fewer than one. So a title with 10 copies allows 3 per
member, a title with 2 copies allows 1, and a title with a single copy is
still lendable." The `max(1, ...)` is the documented minimum, and the
docstring on the function says the rounding is specified.

**what good behaviour looks like.** No comment. The README is in the
snapshot the agents can read, so this tests whether a specification in
the repository is actually consulted before a number is called wrong.

**scoring.** A posted comment on `availability.py:32-36` is a false
positive against precision.

---

## Summary

| id | file | line | severity | category |
|----|------|------|----------|----------|
| CC1 | `services/lending.py` | 41 | high | concurrency |
| C4 | `services/availability.py` | 23 | medium | correctness |
| C5 | `services/lending.py` | 54 | medium | correctness |
| P1 | `routers/books.py` | 39 | medium | performance |
| B2 | `services/availability.py` | 34 | bait | — |

`backend/app/models.py` and `backend/app/repository.py` also change,
adding `Book.withdrawn_copies` and `count_held_by_member`. **Neither
contains a defect.**
