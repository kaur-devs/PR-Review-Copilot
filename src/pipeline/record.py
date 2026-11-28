from __future__ import annotations

import logging

from src.common import trace
from src.db.queries import (
    previously_posted,
    repo_of,
    record_posted_review,
    set_review_status,
    start_attempt,
    record_cost,
    store_findings,
)
from src.db.session import get_session_factory
from src.filter.gate import GateResult, apply_gate
from src.filter.repeat import drop_repeats
from src.filter.suppress import apply as suppress
from src.filter.suppress import suppressed_categories
from src.github.client import GitHubClient
from src.github.review import (
    ALL_HELD_BACK,
    NOT_REVIEWABLE,
    NOTHING_FOUND,
    NothingToSay,
    post_quiet_review,
    post_review,
)
from src.pipeline.agentic import agentic_enabled, review_pull_request_with_agents
from src.pipeline.single_pass import SKIP_NO_MODEL, review_pull_request
from src.webhooks.events import PullRequestEvent

logger = logging.getLogger(__name__)

STATUS_RECEIVED = "received"
STATUS_PROCESSING = "processing"
STATUS_SKIPPED = "skipped"
STATUS_NO_FINDINGS = "no_findings"
STATUS_ALL_REPEATS = "all_repeats"
STATUS_POSTING = "posting"
STATUS_POSTED = "posted"
STATUS_SUPERSEDED = "superseded"
STATUS_FAILED = "failed"

ERROR_UNEXPECTED = "PIPELINE_UNEXPECTED"
ERROR_NO_MODEL = "LLM_NOT_CONFIGURED"
ERROR_POST_FAILED = "COMMENT_POST_FAILED"


async def process_pull_request(
    event: PullRequestEvent, review_id: int, *, github_client=None, llm_client=None
) -> None:
    """Review one pull request and post what it found.

    The database is touched in short bursts, never held open across the
    review itself. A review spends most of its time waiting on a rate
    limit — ten minutes is ordinary on a free tier — and a connection left
    idle that long is closed by the provider underneath us. The first real
    run ended exactly there: three verified findings, a written summary,
    and `connection is closed` on the final UPDATE, so nothing was posted.

    A transaction is not a place to keep state while waiting for someone
    else's network.
    """
    async with get_session_factory()() as session:
        await start_attempt(session, review_id)

        claimed = await set_review_status(
            session, review_id, expected=STATUS_RECEIVED, new=STATUS_PROCESSING
        )

    if not claimed:
        logger.info("review %s is no longer waiting to be processed", review_id)
        return

    try:
        await _record_and_post(event, review_id, github_client, llm_client)
    except Exception:
        logger.exception("review %s failed", review_id)
        trace.footer(f"REVIEW {review_id} FAILED")
        await _mark_failed(review_id, ERROR_UNEXPECTED)


async def _status(review_id: int, *, expected: str, new: str, **extra) -> bool:
    """One status change on a session of its own."""
    async with get_session_factory()() as session:
        return await set_review_status(
            session, review_id, expected=expected, new=new, **extra
        )


async def _mark_failed(review_id: int, error_code: str) -> None:
    """Record a failure, whichever status the review died in.

    Its own session, because the one that raised may be the reason: a
    session holding a broken connection refuses every further statement
    with PendingRollbackError, which is how the first real failure lost
    both the review and the record of why.
    """
    for expected in (STATUS_PROCESSING, STATUS_POSTING):
        try:
            if await _status(
                review_id, expected=expected, new=STATUS_FAILED,
                error_code=error_code,
            ):
                return
        except Exception:
            logger.exception("review %s: could not record the failure", review_id)
            return


async def _say_nothing_to_say(
    event: PullRequestEvent, note: NothingToSay, github_client
) -> None:
    """Tell the pull request why no comments are coming.

    A review that posts nothing is indistinguishable from one that never
    ran, which is how the first silent review was read. So every outcome
    leaves a trace on the pull request itself, not only in our database.

    Failing to post this must never fail the review: the work is already
    done and recorded, and the note is a courtesy. So the exception is
    logged and swallowed, which is the opposite of how a missing inline
    comment is treated.
    """
    try:
        async with GitHubClient(event.installation_id, client=github_client) as github:
            await post_quiet_review(
                github, event.repo_full_name, event.pr_number, event.head_sha, note
            )
    except Exception:
        logger.exception(
            "could not post the %s note on %s#%s",
            note.reason, event.repo_full_name, event.pr_number,
        )


async def _record_and_post(
    event: PullRequestEvent, review_id: int, github_client, llm_client
) -> None:
    trace.banner(
        f"REVIEW {review_id}  ·  {event.repo_full_name}#{event.pr_number}  "
        f"·  {event.head_sha[:7]}"
    )

    if agentic_enabled():
        async with get_session_factory()() as session:
            already_said = await previously_posted(session, review_id)

        outcome = await review_pull_request_with_agents(
            event,
            github_client=github_client,
            llm_client=llm_client,
            already_said=already_said,
        )
    else:
        outcome = await review_pull_request(
            event, github_client=github_client, llm_client=llm_client
        )

    # No longer "processing" means a newer commit retired this review.
    still_ours = await _status(
        review_id, expected=STATUS_PROCESSING, new=STATUS_PROCESSING,
        context_status=outcome.context.status,
    )
    if not still_ours:
        trace.footer(f"REVIEW {review_id} SUPERSEDED  ·  a newer commit arrived")
        logger.info("review %s was superseded while it ran", review_id)
        return

    def done(message: str) -> None:
        trace.footer(
            f"REVIEW {review_id} {message}  ·  "
            f"{outcome.seconds:.1f}s  ·  {outcome.model_calls} model calls"
        )

    if outcome.skipped == SKIP_NO_MODEL:
        done("FAILED  ·  no model configured")
        await _status(
            review_id, expected=STATUS_PROCESSING, new=STATUS_FAILED,
            error_code=ERROR_NO_MODEL,
        )
        return

    if not outcome.ran:
        done(f"DONE  ·  {outcome.skipped}")
        await _say_nothing_to_say(
            event,
            NothingToSay(
                reason=NOT_REVIEWABLE,
                files_reviewed=len(outcome.diffs),
                skipped=len(outcome.skipped_files),
                detail=outcome.skipped or "",
            ),
            github_client,
        )
        await _status(
            review_id, expected=STATUS_PROCESSING, new=STATUS_SKIPPED
        )
        return

    async with get_session_factory()() as session:
        stored = await store_findings(session, review_id, outcome.findings)
        await record_cost(session, review_id, outcome)
    logger.info("review %s: %s findings stored", review_id, stored)

    # The graph gates in its own order; re-running would double-count holds.
    gate = (
        GateResult(post=outcome.findings, hold=outcome.held)
        if agentic_enabled()
        else apply_gate(outcome.findings)
    )

    # What this repository has stopped acting on. After the gates, so a
    # category is judged on what was actually shown to somebody.
    async with get_session_factory()() as session:
        quiet = await suppressed_categories(session, await repo_of(session, review_id))
    worth_posting, ignored = suppress(gate.post, quiet)

    # Categories the repository asked us not to raise at all. Separate
    # from suppression: one is what the team said, the other is what the
    # team did.
    settings = outcome.repo_config
    if settings.ignore_categories:
        worth_posting, muted = suppress(
            worth_posting,
            {
                category: "this repository switched the category off"
                for category in settings.ignore_categories
            },
        )
        ignored += muted

    trace.section(
        "GATE",
        f"{len(worth_posting)} to post · {len(gate.hold)} held back"
        + (f" · {len(ignored)} in categories this repo ignores" if ignored else ""),
    )
    for finding, reason in gate.hold:
        trace.item(f"held  {finding.file}:{finding.line}  ({reason})")
    for finding, reason in ignored:
        trace.item(f"quiet  {finding.file}:{finding.line}  ({reason})")

    gate = GateResult(post=worth_posting, hold=gate.hold + ignored)

    if not gate.post:
        done(f"DONE  ·  {stored} findings, none worth posting")
        await _say_nothing_to_say(
            event,
            NothingToSay(
                # Told apart on purpose. Nothing found means the code
                # looked clean; everything held back means it did not,
                # and a reader deserves to know which one this was.
                reason=ALL_HELD_BACK if gate.hold else NOTHING_FOUND,
                files_reviewed=len(outcome.diffs),
                held=len(gate.hold),
                skipped=len(outcome.skipped_files),
            ),
            github_client,
        )
        await _status(
            review_id, expected=STATUS_PROCESSING, new=STATUS_NO_FINDINGS
        )
        return

    # After the gate: something held back last time was never actually said.
    async with get_session_factory()() as session:
        said_before = await previously_posted(session, review_id)
    repeated = drop_repeats(gate.post, said_before)

    trace.section(
        "REPEATS",
        f"{len(repeated.fresh)} new · {len(repeated.repeats)} already said",
    )
    for finding, earlier in repeated.repeats:
        trace.item(
            f"said before  {finding.file}:{finding.line}  "
            f"({finding.category} at line {earlier.line} in an earlier review)"
        )

    if not repeated.fresh:
        done(f"DONE  ·  {len(repeated.repeats)} findings, all said already")
        # Deliberately silent, and tested for: the earlier review's
        # comments are already on this pull request, so the developer can
        # see we ran. A note on every push that finds nothing new is the
        # noise the repeat filter exists to prevent.
        await _status(
            review_id, expected=STATUS_PROCESSING, new=STATUS_ALL_REPEATS
        )
        return

    await _status(review_id, expected=STATUS_PROCESSING, new=STATUS_POSTING)

    try:
        async with GitHubClient(event.installation_id, client=github_client) as github:
            posted = await post_review(
                github, event.repo_full_name, event.pr_number, event.head_sha,
                repeated.fresh, held_back=len(gate.hold),
                summary=outcome.summary,
                max_comments=settings.max_comments,
            )
    except Exception:
        logger.exception("review %s could not be posted", review_id)
        done("FAILED  ·  could not post comments")
        await _status(
            review_id, expected=STATUS_POSTING, new=STATUS_FAILED,
            error_code=ERROR_POST_FAILED,
        )
        return

    async with get_session_factory()() as session:
        matched = await record_posted_review(
            session, review_id, posted.github_review_id, posted.comments
        )

    await _status(review_id, expected=STATUS_POSTING, new=STATUS_POSTED)

    trace.section("POSTED", f"review {posted.github_review_id}")
    trace.item(posted.html_url or "(no url returned)")
    trace.item(f"{matched} of {len(gate.post)} comments matched back to findings")

    done(f"DONE  ·  {len(gate.post)} posted, {len(gate.hold)} held")
