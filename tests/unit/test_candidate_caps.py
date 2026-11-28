"""Merging and capping what the fan-out collects.

Both are list logic, tested directly: driving twenty agents through a
fake provider to observe a slice would test asyncio, not the rule.
"""

from src.agents.specialists import MAX_CANDIDATES_TOTAL, dedup
from src.review.findings import Finding


def a_finding(file="app/billing.py", line=1, severity="high", **over):
    return Finding(
        file=file,
        line=line,
        severity=severity,
        category=over.pop("category", "correctness"),
        message="charge gained a required parameter",
        rationale="app/orders.py:12 calls charge with one argument",
        confidence=over.pop("confidence", 0.85),
        **over,
    )


def test_the_same_file_line_and_category_is_one_finding():
    kept, duplicates = dedup([a_finding(), a_finding(), a_finding()])

    assert len(kept) == 1
    assert duplicates == 2


def test_the_most_confident_wording_is_the_one_kept():
    kept, _ = dedup(
        [a_finding(confidence=0.6), a_finding(confidence=0.95), a_finding(confidence=0.8)]
    )

    assert kept[0].confidence == 0.95


def test_one_line_gets_one_comment_whatever_the_category_says():
    """Review 22 put two comments on ScheduleBadge.tsx:24 for a single
    unguarded dereference, one filed error_handling and one correctness.
    The category is the model's label for a bug, not a second bug."""
    kept, duplicates = dedup(
        [a_finding(category="concurrency"), a_finding(category="error_handling")]
    )

    assert len(kept) == 1
    assert duplicates == 1


def test_a_finding_in_another_file_is_never_merged_away():
    """Proximity only merges within one file."""
    kept, _ = dedup([a_finding(), a_finding(file="app/orders.py")])

    assert {finding.file for finding in kept} == {"app/billing.py", "app/orders.py"}


def test_what_survives_the_cap_is_the_most_serious():
    """Verification is the expensive stage, so the fan-out cannot hand it
    an unbounded pile — but it must not be the high-severity ones that go."""
    low = [
        a_finding(line=index * 10, severity="low", confidence=0.4,
                  category="performance")
        for index in range(1, MAX_CANDIDATES_TOTAL + 10)
    ]
    high = a_finding(line=500, severity="high", confidence=0.95)

    kept, _ = dedup(low + [high])
    capped = kept[:MAX_CANDIDATES_TOTAL]

    assert len(capped) == MAX_CANDIDATES_TOTAL
    assert capped[0] is high
    assert all(item.severity == "low" for item in capped[1:])


# ------------------------------------------------------ how far an agent ranges

from src.agents.loop import MAX_TURNS
from src.agents.specialists import TURNS_FOR_A_SMALL_CHANGE, _turn_budget
from src.diff.parse import parse_patch
from tests.fakes import make_patch


def a_diff_of(lines: int):
    before = ["def f():", "    pass"]
    after = ["def f():"] + [f"    x{n} = {n}" for n in range(lines)]
    return parse_patch(make_patch(before, after), "app/thing.py")


def test_a_small_change_gets_a_shallow_pass():
    """ChatPanel.jsx changed 23 lines, spent eight turns and 23,768
    tokens, and found nothing."""
    assert _turn_budget(a_diff_of(5)) == TURNS_FOR_A_SMALL_CHANGE


def test_a_large_change_keeps_the_full_budget():
    assert _turn_budget(a_diff_of(200)) == MAX_TURNS


def test_a_small_change_is_still_reviewed():
    """main.py changed five lines and the CORS bug was in them. Fewer
    turns, never fewer files."""
    assert _turn_budget(a_diff_of(3)) >= 1


def test_two_findings_a_line_apart_are_one_problem_seen_twice():
    """Review 23 posted three comments for one unguarded fromisoformat,
    two of them on adjacent lines of the same function."""
    kept, duplicates = dedup([a_finding(line=48), a_finding(line=49)])

    assert len(kept) == 1
    assert duplicates == 1


def test_findings_far_apart_in_one_file_both_survive():
    kept, _ = dedup([a_finding(line=10), a_finding(line=90)])

    assert len(kept) == 2


# ------------------------------------------- the linter and the agents agreeing


def test_the_linter_and_an_agent_on_one_line_make_one_comment():
    """The review of PR 7 posted five comments for three defects.

    ruff and the `wrong` specialist both reported the mutable default on
    line 13; ruff and `robust` both reported the blocking sleep on line
    21. `review` had already merged what the two agents said to each
    other, and the lint findings were appended after that, so nothing
    ever compared the two sources.
    """
    agent = a_finding(line=13, severity="high", confidence=0.95, found_by="wrong")
    linter = a_finding(line=13, severity="medium", confidence=0.95, found_by="lint")

    kept, duplicates = dedup([agent, linter])

    assert len(kept) == 1
    assert duplicates == 1
    assert kept[0].found_by == "wrong"


def test_severity_decides_before_confidence_does():
    """Line 21 of PR 7: ruff said high at 0.95, `robust` said medium at
    1.0. The more serious label wins the line even though the other
    reviewer was more certain, because severity is what the gate reads."""
    linter = a_finding(line=21, severity="high", confidence=0.95, found_by="lint")
    agent = a_finding(line=21, severity="medium", confidence=1.0, found_by="robust")

    kept, _ = dedup([linter, agent])

    assert len(kept) == 1
    assert kept[0].found_by == "lint"


def test_a_lint_finding_nobody_else_saw_is_kept():
    """Deduplication must not become a way of losing the cheap half."""
    agent = a_finding(line=13, found_by="wrong")
    linter = a_finding(line=8, found_by="lint")

    kept, duplicates = dedup([agent, linter])

    assert duplicates == 0
    assert {finding.line for finding in kept} == {8, 13}
