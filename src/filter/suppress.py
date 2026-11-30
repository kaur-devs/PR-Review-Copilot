from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import Finding, Outcome, Review

logger = logging.getLogger(__name__)

# Below this many posted findings a category has told us nothing.
MINIMUM_POSTED = 10

# Resolve rate under this, with enough evidence, means stop saying it.
ACCEPTANCE_FLOOR = 0.2

# How many resolved threads a repository must have, across every category,
# before its silence counts as evidence of anything. Deliberately the
# weakest possible form of the guard: one resolution anywhere is enough to
# show the habit exists. Raise it to demand more before falling silent.
MINIMUM_OUTCOMES = 1


async def acceptance_by_category(
    session: AsyncSession, repo_id: int
) -> dict[str, tuple[int, int]]:
    """For each category: how many were posted, how many were resolved."""
    posted = (
        select(Finding.category, func.count().label("n"))
        .join(Review, Review.id == Finding.review_id)
        .where(Review.repo_id == repo_id, Finding.posted.is_(True))
        .group_by(Finding.category)
    )
    accepted = (
        select(Outcome.category, func.count().label("n"))
        .where(Outcome.repo_id == repo_id)
        .group_by(Outcome.category)
    )

    resolved = {row.category: row.n for row in await session.execute(accepted)}
    return {
        row.category: (row.n, resolved.get(row.category, 0))
        for row in await session.execute(posted)
    }


async def outcomes_recorded(session: AsyncSession, repo_id: int) -> int:
    """How many threads anyone in this repository has ever resolved."""
    return (
        await session.execute(
            select(func.count()).select_from(Outcome).where(Outcome.repo_id == repo_id)
        )
    ).scalar_one()


async def suppressed_categories(
    session: AsyncSession, repo_id: int
) -> dict[str, str]:
    """Categories this repository has earned the right not to hear about.

    Returns the reason alongside each, because a reviewer that goes quiet
    without being able to say why is indistinguishable from a broken one.
    """
    resolved_anywhere = await outcomes_recorded(session, repo_id)
    if resolved_anywhere < MINIMUM_OUTCOMES:
        logger.info(
            "suppressing nothing in repo %s: %s threads resolved in total, so "
            "an acceptance rate here would be measuring our own silence",
            repo_id,
            resolved_anywhere,
        )
        return {}

    quiet: dict[str, str] = {}

    for category, (posted, resolved) in (
        await acceptance_by_category(session, repo_id)
    ).items():
        if posted < MINIMUM_POSTED:
            continue
        rate = resolved / posted
        if rate < ACCEPTANCE_FLOOR:
            quiet[category] = (
                f"{resolved} of {posted} {category} findings were acted on "
                f"in this repository ({rate:.0%})"
            )

    if quiet:
        logger.info("suppressing %s in repo %s", ", ".join(quiet), repo_id)
    return quiet


def apply(findings, quiet: dict[str, str]):
    """Split findings into those still worth posting and those held.

    Held, not deleted: the finding is still stored, so turning the
    threshold back down recovers it without re-running the reviewer.
    """
    if not quiet:
        return list(findings), []

    keep, held = [], []
    for finding in findings:
        reason = quiet.get(finding.category)
        if reason is None:
            keep.append(finding)
        else:
            held.append((finding, reason))
    return keep, held
