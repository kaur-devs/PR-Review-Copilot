from __future__ import annotations

from dataclasses import dataclass

PULL_REQUEST_EVENT = "pull_request"

# The four that mean new code exists; "synchronize" is a push.
ACTIONS_WE_REVIEW = frozenset(
    {"opened", "synchronize", "reopened", "ready_for_review"}
)


def is_actionable(event: str | None, action: str | None) -> bool:
    """True if this event means there is code to review."""
    return event == PULL_REQUEST_EVENT and action in ACTIONS_WE_REVIEW


@dataclass(frozen=True)
class PullRequestEvent:
    # GitHub's unique id for this delivery. Used to spot the same message twice.
    delivery_id: str

    action: str

    # Needed to get permission to read the code.
    installation_id: int

    # Keyed on the id, not the name: a repository can be renamed.
    repo_id: int

    repo_full_name: str

    pr_number: int

    # The newest commit: the code we review.
    head_sha: str

    base_sha: str

    @classmethod
    def from_payload(cls, delivery_id: str, payload: dict) -> "PullRequestEvent":
        pull_request = payload["pull_request"]
        return cls(
            delivery_id=delivery_id,
            action=payload["action"],
            installation_id=payload["installation"]["id"],
            repo_id=payload["repository"]["id"],
            repo_full_name=payload["repository"]["full_name"],
            pr_number=payload["number"],
            head_sha=pull_request["head"]["sha"],
            base_sha=pull_request["base"]["sha"],
        )
