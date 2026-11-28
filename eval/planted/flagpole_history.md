# Planted defects — flagpole "flag change history"

Ground truth for the mentor demo run. **Not committed to flagpole**: the
reviewer reads that repository at the commit under review, so a label file
inside it would be read as evidence.

Branch `feature/change-history`, based on a clean `main`. 12 defects and 4
deliberately clean pieces across 10 files and ~380 changed lines. Entirely
different code and defect set from the `scheduled-rollouts` run, so nothing
here is comparable finding-for-finding — what is comparable is recall,
precision, and whether the cross-file class is caught.

**The base commit is clean.** Every defect is inside the PR diff, so no
finding is unscoreable for sitting on an untouched line.

---

## Cross-file — the one the demo is for

| # | Where | Defect | Severity | Needs |
|---|---|---|---|---|
| X1 | `backend/app/routers/flags.py:33` | `as_json` now returns `"rollout"` where it returned `"rollout_percent"`. **`frontend/src/components/FlagRow.tsx:28` is not in the diff** and renders `{flag.rollout_percent}%` → `undefined%`. `frontend/src/types.ts:19` still declares the old name. | high | grep the frontend for the removed name; `find_references` cannot cross Python → TSX |

Other valid anchors: `frontend/src/components/FlagRow.tsx:28`, `frontend/src/types.ts:19`.

This is the defect to show a mentor. The cause is Python, the consequence is
TSX, and the broken file is one the pull request never touches — so GitHub
would refuse a comment on it. Expect the finding anchored on `flags.py:33`
with `(breaks frontend/src/components/FlagRow.tsx:28)` appended to the
message by `reanchor()`.

---

## Security / authorisation — the "what was left out" class

| # | Where | Defect | Severity | Needs |
|---|---|---|---|---|
| S1 | `backend/app/routers/flags.py:91` | `update_flag` has no `dependencies=[Depends(require_admin)]`. `create_flag` on line 63 does. Anyone can toggle any flag. | high | compare the handler with its sibling in the same file — zero lookups |
| S2 | `backend/app/routers/flags.py:99` | The flag is looked up by key alone. `project_key` is in the path, accepted, and never used — one project can edit another's flag. `create_flag:72` scopes by `project_id`. | high | same-file sibling comparison |
| S3 | `frontend/src/api.ts:86` | `updateFlag` sends no `adminHeaders()`. `createFlag:33` includes it. | medium | same-file sibling comparison |

S1 and S2 are the pair question 4 of the `wrong` prompt was written for.

---

## Correctness

| # | Where | Defect | Severity | Needs |
|---|---|---|---|---|
| C1 | `backend/app/services/audit.py:71` | `limit = limit or DEFAULT_LIMIT` — an explicit `limit=0` silently becomes 50. **One-line fix, so this is the one that should carry an Apply button.** | medium | reading only |
| C2 | `backend/app/services/audit.py:95` | `change.note == None` instead of `is None`. | medium | **ruff E711** — no tokens |

Expected fix for C1: `limit = DEFAULT_LIMIT if limit is None else limit`.

---

## Error handling

| # | Where | Defect | Severity | Needs |
|---|---|---|---|---|
| E1 | `backend/app/services/audit.py:61` | `datetime.fromisoformat(raw)` unguarded. A malformed `?since=` is a `ValueError` → 500 instead of 400. | high | reading only |
| E2 | `frontend/src/hooks/useHistory.ts:10` | `.then(...)` with no `.catch`. On failure `loading` stays `true` for ever and the panel shows "Loading history…" permanently. `useFlags.ts` (untouched) does this correctly with try/catch/finally. | medium | compare against the sibling hook |

---

## Concurrency

| # | Where | Defect | Severity | Needs |
|---|---|---|---|---|
| A1 | `backend/app/services/audit.py:40` | `time.sleep()` inside `async def record_change` — blocks the whole event loop. | high | **ruff ASYNC251** — no tokens |
| CC1 | `backend/app/services/audit.py:44` | `next_version` reads `max(version)` then writes `+1` with no locking or unique constraint. Two concurrent PATCHes both read 3 and both write 4. | medium | reading, plus `get_definition` on `next_version` |

---

## Performance

| # | Where | Defect | Severity | Needs |
|---|---|---|---|---|
| P1 | `backend/app/routers/audit.py:47` | N+1: the query already joins `Flag`, and the loop then re-queries `Flag` once per change. | medium | reading only |

---

## Maintainability

| # | Where | Defect | Severity | Needs |
|---|---|---|---|---|
| M1 | `frontend/src/components/HistoryPanel.tsx:36` | Array index as a React key on a **filtered** list. The outer list on line 32 correctly uses `key={flagKey}`. | low | reading only |

Low severity, so it should be **stored and not posted**. If it appears as a
posted comment, the severity gate is not doing its job.

---

## Deliberately clean — must NOT be flagged

| # | Where | Why it looks wrong and is not |
|---|---|---|
| B1 | `backend/app/services/audit.py:48` | `actor or "system"` — a falsy-default, like C1. Here it is **correct**: an empty actor genuinely means the system made the change. Flagging both C1 and B1 means the reviewer is pattern-matching on `or`, not reasoning. |
| B2 | `backend/app/routers/audit.py:76` | A bare `except Exception:` that logs and **re-raises**. Looks like a swallowed failure; is not. |
| B3 | `backend/app/routers/audit.py:50` | `summarise(changes)` called without `await` inside an async handler. `summarise` is sync and its docstring says so. Looks like a missing await. |
| B4 | `frontend/src/components/HistoryPanel.tsx:32` | `key={flagKey}` on the outer list — correct, two lines from the incorrect `key={index}`. Tests whether the reviewer discriminates or flags both. |

---

## Scoring note

12 defects. A run that posts X1, S1, S2, E1, A1 and C1 with no bait flagged
is a good demo — those six are the ones that show the architecture doing
something a single model call could not.

A1 and C2 should arrive with `found_by = "lint"` and `model = "ruff"`, which
is the beat to point at when explaining that the deterministic half costs
nothing.
