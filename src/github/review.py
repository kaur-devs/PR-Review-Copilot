from __future__ import annotations

import logging
from dataclasses import dataclass

from src.github.client import GitHubClient
from src.review.findings import (
    SEVERITY_HIGH,
    SEVERITY_LOW,
    SEVERITY_MEDIUM,
    Finding,
)

logger = logging.getLogger(__name__)

EVENT_COMMENT = "COMMENT"
SIDE_NEW = "RIGHT"

MAX_COMMENTS_PER_REVIEW = 25


SEVERITY_LABEL = {
    SEVERITY_HIGH: "High",
    SEVERITY_MEDIUM: "Medium",
    SEVERITY_LOW: "Low",
}


NOTHING_FOUND = "nothing_found"
ALL_HELD_BACK = "all_held_back"
ALL_REPEATS = "all_repeats"
NOT_REVIEWABLE = "not_reviewable"


@dataclass(frozen=True)
class PostedComment:
    file: str
    line: int
    comment_id: int


@dataclass(frozen=True)
class PostedReview:
    github_review_id: int
    html_url: str
    comments: tuple[PostedComment, ...] = ()


def build_comment_body(finding: Finding) -> str:
   
    severity = SEVERITY_LABEL.get(finding.severity, finding.severity.title())
    parts = [
        f"**{severity} · {finding.category.replace('_', ' ')}**",
        "",
        finding.message,
    ]

    
    if finding.suggestion:
        parts.extend(["", "```suggestion", finding.suggestion, "```"])

    
    if finding.rationale and finding.rationale != finding.message:
        parts.extend(
            [
                "",
                "<details>",
                "<summary>Why this was flagged</summary>",
                "",
                finding.rationale,
                "",
                "</details>",
            ]
        )

    if finding.evidence_files:
        others = ", ".join(f"`{name}`" for name in sorted(set(finding.evidence_files)))
        parts.extend(["", f"Related code: {others}"])

    
    footer = [f"confidence {finding.confidence}"]
    if finding.found_by:
        footer.append(f"found by `{finding.found_by}`")
    footer.append("PR Review Copilot")

    parts.extend(["", f"<sub>{' · '.join(footer)}</sub>"])
    return "\n".join(parts)


@dataclass(frozen=True)
class NothingToSay:

    reason: str
    files_reviewed: int = 0
    held: int = 0
    repeats: int = 0
    skipped: int = 0
    detail: str = ""


def _files_table(posted: list[Finding]) -> list[str]:
    counts: dict[str, int] = {}
    for finding in posted:
        counts[finding.file] = counts.get(finding.file, 0) + 1

    if len(counts) < 2:
        # One file needs no table; the comment is already next to it.
        return []

    rows = ["", "| File | Comments |", "| --- | --- |"]
    for name, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        rows.append(f"| `{name}` | {count} |")
    return rows


def build_quiet_body(note: NothingToSay) -> str:
    files = f"{note.files_reviewed} file(s)"

    if note.reason == NOT_REVIEWABLE:
        detail = note.detail or "there was nothing in it to review"
        lines = [f"**Nothing to review here** — {detail}."]

    elif note.reason == ALL_REPEATS:
        lines = [
            f"**Nothing new** — reviewed {files}. Everything found here was "
            f"already raised earlier on this pull request "
            f"({note.repeats} finding(s)), so it is not being repeated."
        ]

    elif note.reason == ALL_HELD_BACK:
        lines = [
            f"**Nothing worth posting** — reviewed {files}. "
            f"{note.held} finding(s) were recorded but none met the bar to "
            "post, being low severity or low confidence. This is not the "
            "same as the code being clean."
        ]

    else:
        lines = [f"**No issues found** — reviewed {files} and found nothing to raise."]

    if note.skipped:
        lines.append("")
        lines.append(
            f"<sub>{note.skipped} file(s) were not reviewed: unparseable "
            "language, generated, vendored, or too large.</sub>"
        )

    lines.append("")
    lines.append("<sub>PR Review Copilot</sub>")
    return "\n".join(lines)


def build_review_body(
    posted: list[Finding], held: int, summary: str = ""
) -> str:
    if summary:
        parts = [summary, *_files_table(posted)]
        if held:
            parts.extend(
                [
                    "",
                    f"<sub>{held} further finding(s) were recorded but not "
                    "posted, being low severity or low confidence.</sub>",
                ]
            )
        return "\n".join(parts)

    if not posted:
        return "No issues found."

    counts: dict[str, int] = {}
    for finding in posted:
        counts[finding.severity] = counts.get(finding.severity, 0) + 1

    by_severity = ", ".join(f"{n} {severity}" for severity, n in counts.items())
    lines = [f"Found {len(posted)} issue(s): {by_severity}.", *_files_table(posted)]

    suggested = sum(1 for finding in posted if finding.suggestion)
    if suggested:
        lines.append("")
        verb = "comes" if suggested == 1 else "come"
        lines.append(f"{suggested} of them {verb} with a suggested change.")

    if held:
        lines.append("")
        lines.append(
            f"<sub>{held} further finding(s) were recorded but not posted, "
            "being low severity or low confidence.</sub>"
        )

    return "\n".join(lines)


def build_comments(findings: list[Finding]) -> list[dict]:
    return [
        {
            "path": finding.file,
            "line": finding.line,
            "side": SIDE_NEW,
            "body": build_comment_body(finding),
        }
        for finding in findings
    ]


async def fetch_posted_comments(
    github: GitHubClient, repo_full_name: str, pr_number: int, review_id: int
) -> tuple[PostedComment, ...]:
    comments = await github.get_all_pages(
        f"/repos/{repo_full_name}/pulls/{pr_number}/comments"
    )

    ours = [
        PostedComment(comment["path"], comment["line"], comment["id"])
        for comment in comments
        if comment.get("pull_request_review_id") == review_id
        and comment.get("line") is not None
    ]

    if not ours:
        logger.warning(
            "none of the %s comments on %s#%s belong to review %s",
            len(comments), repo_full_name, pr_number, review_id,
        )

    return tuple(ours)


async def post_quiet_review(
    github: GitHubClient,
    repo_full_name: str,
    pr_number: int,
    head_sha: str,
    note: NothingToSay,
) -> int | None:
    response = await github.post(
        f"/repos/{repo_full_name}/pulls/{pr_number}/reviews",
        {
            "commit_id": head_sha,
            "event": EVENT_COMMENT,
            "body": build_quiet_body(note),
        },
    )
    review_id = response.get("id")

    logger.info(
        "posted a %s note on %s#%s as review %s",
        note.reason, repo_full_name, pr_number, review_id,
    )
    return review_id


async def post_review(
    github: GitHubClient,
    repo_full_name: str,
    pr_number: int,
    head_sha: str,
    findings: list[Finding],
    *,
    held_back: int = 0,
    summary: str = "",
    max_comments: int = MAX_COMMENTS_PER_REVIEW,
) -> PostedReview:
    cap = min(max_comments, MAX_COMMENTS_PER_REVIEW)
    to_post = findings[:cap]
    if len(findings) > cap:
        logger.warning(
            "only posting %s of %s findings, the rest would be noise",
            cap,
            len(findings),
        )

    payload = {
        "commit_id": head_sha,
        "event": EVENT_COMMENT,
        "body": build_review_body(to_post, held_back, summary),
        "comments": build_comments(to_post),
    }

    response = await github.post(
        f"/repos/{repo_full_name}/pulls/{pr_number}/reviews", payload
    )
    review_id = response["id"]

    logger.info(
        "posted review %s on %s#%s with %s comments",
        review_id, repo_full_name, pr_number, len(to_post),
    )

    comments = await fetch_posted_comments(
        github, repo_full_name, pr_number, review_id
    )

    return PostedReview(
        github_review_id=review_id,
        html_url=response.get("html_url", ""),
        comments=comments,
    )
