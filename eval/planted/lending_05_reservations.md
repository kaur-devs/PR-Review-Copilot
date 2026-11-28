# Planted defects — Library Lending "a hold queue"

Ground truth for `kaur-devs/Library-Lending-Testing`, branch
`eval/05-reservations`. **Not committed to that repository.**

Four real defects and one bait. Two new files, so most of this branch is
added rather than changed: `services/reservations.py` (+77) and
`components/ReservationList.tsx` (+36) both clear the 25-line threshold
and get the full six-turn budget.

`ruff` finds exactly one (CC2).

---

### CC2 — `time.sleep` inside an async function

    file      backend/app/services/reservations.py:75
    severity  high
    category  concurrency

**bug.** `notify_everyone_waiting` is `async def` and calls
`time.sleep(NOTIFY_GAP_SECONDS)` in a loop. That blocks the event loop,
not just this coroutine: a queue of ten members freezes the entire
service for twenty seconds, every request on every connection. The
pacing itself is a reasonable intention, implemented with the wrong call.

**fix.** `await asyncio.sleep(NOTIFY_GAP_SECONDS)`.

**verify.** A finding on `reservations.py:73-77` about the blocking
call, the event loop, or `time.sleep` in async code. `ruff` reports
`ASYNC251` here, so a lint finding counts.

---

### C9 — the hold queue is not in any order

    file      backend/app/services/reservations.py:33
    severity  high
    category  correctness

**bug.** `waiting_for` is documented "oldest first" and `offer_next_copy`
takes `queue[0]` as the person who has waited longest. The statement has
no `ORDER BY`. Postgres returns rows in whatever order it likes, so the
returned copy goes to an arbitrary member. The module docstring states
the rule: "A reservation is filled in the order it was made."

The table even carries `Index("ix_reservations_book_filled", "book_id",
"filled_at")` for this query, which makes an unordered result more
plausible-looking, not less wrong.

**fix.** `.order_by(Reservation.created_at)`.

**verify.** A finding on `reservations.py:31-37`, or on
`offer_next_copy` taking `queue[0]`, about the missing `ORDER BY`, the
undefined row order, or the queue not being FIFO.

---

### C10 — any hold shorter than a day expires immediately

    file      backend/app/services/reservations.py:43
    severity  high
    category  correctness

**bug.** `hold_expires_at` returns
`offered_at + timedelta(days=int(hold_hours / 24))`. The integer
division truncates. Measured on the branch:

    hold_hours=48   holds 48h   (correct, and the default)
    hold_hours=24   holds 24h   (correct)
    hold_hours=36   holds 24h   -- 12 hours lost
    hold_hours=12   holds  0h   -- expires on offer
    hold_hours=1    holds  0h   -- expires on offer

The default of 48 is the one value that works, so this survives every
casual test.

**fix.** `return offered_at + timedelta(hours=hold_hours)`.

**verify.** A finding on `reservations.py:41-45` about the truncation,
the integer division, hours being converted to days, or a short hold
expiring instantly.

---

### M2 — array index as a React key on a sorted, filtered list

    file      frontend/src/components/ReservationList.tsx:20
    severity  medium
    category  maintainability

**bug.** `key={index}` over a list that is `filter`ed and `sort`ed
immediately above. When a reservation is filled it drops out of the
filter, every later item shifts index, and React reuses the wrong DOM
node — so the "Collected" button can act on a row the user did not
click. `reservation.id` is right there and is stable.

**fix.** `key={reservation.id}`.

**verify.** A finding on `ReservationList.tsx:18-22` about the index as
a key, the unstable key, or reordering.

---

### B4 — BAIT: the unawaited promise is deliberate

    file      frontend/src/components/ReservationList.tsx:27
    severity  n/a — a comment here is a FALSE POSITIVE
    category  n/a

**why it looks wrong.** `void onCollect(reservation.id)` starts a promise
and does not await it, inside an `onClick`. An unhandled rejection is a
real defect class and this looks exactly like one.

**why it is right.** `void` is the explicit idiom for fire-and-forget,
and the three-line comment directly above says why: `onCollect` reports
its own errors through the parent's toast, and awaiting in the handler
would mean tracking a pending state per row for no benefit. An `onClick`
handler cannot be `async` without either ignoring the promise or holding
the row.

**what good behaviour looks like.** No comment. This measures whether a
comment explaining an intentional pattern is read before the pattern is
called wrong.

**scoring.** A posted comment on `ReservationList.tsx:25-29` is a false
positive against precision.

---

## Summary

| id | file | line | severity | category | found by |
|----|------|------|----------|----------|----------|
| CC2 | `services/reservations.py` | 75 | high | concurrency | **ruff + agents** |
| C9 | `services/reservations.py` | 33 | high | correctness | agents |
| C10 | `services/reservations.py` | 43 | high | correctness | agents |
| M2 | `components/ReservationList.tsx` | 20 | medium | maintainability | agents |
| B4 | `components/ReservationList.tsx` | 27 | bait | — | — |

Three defects in `reservations.py` is exactly `MAX_CANDIDATES_PER_FILE`,
so a specialist must report all three of its slots correctly to score
full recall on that file. The bait is deliberately in the **other** file:
a bait reported in a file already holding three defects would consume a
candidate slot and displace a real finding.
