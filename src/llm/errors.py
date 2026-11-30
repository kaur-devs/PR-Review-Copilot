from __future__ import annotations

import re

class LLMError(Exception):
    pass


class LLMNotConfigured(LLMError):
    pass


class RateLimited(LLMError):
    pass


class DailyQuotaExhausted(LLMError):
    """The day's tokens are gone for this model.
   
    """


class InvalidResponse(LLMError):
    pass


class UnknownTool(LLMError):
    """The model called a tool that was not offered to it.

    
    """

    def __init__(self, message: str, *, name: str = "") -> None:
        super().__init__(message)
        self.name = name


class BadToolArguments(LLMError):
    """The model called a real tool with arguments the schema refuses.


    """

    def __init__(self, message: str, *, name: str = "", detail: str = "") -> None:
        super().__init__(message)
        self.name = name
        self.detail = detail


# What the provider calls a rejected tool name, and how it is wrapped.
TOOL_USE_FAILED = "tool_use_failed"
UNKNOWN_TOOL_PATTERN = re.compile(r"attempted to call tool '([^']+)'")
BAD_ARGUMENTS_PATTERN = re.compile(
    r"parameters for tool '?([\w.-]+)'? did not match schema:?\s*([^\"\n]*)"
)


def _unknown_tool(body: str) -> UnknownTool | None:
    
    if TOOL_USE_FAILED not in body:
        return None

    match = UNKNOWN_TOOL_PATTERN.search(body)
    if match is None:
        return None

    name = match.group(1)
    return UnknownTool(
        f"the model called a tool that does not exist: {name!r}", name=name
    )


def _bad_tool_arguments(body: str) -> BadToolArguments | None:
    if TOOL_USE_FAILED not in body:
        return None

    match = BAD_ARGUMENTS_PATTERN.search(body)
    if match is None:
        return None

    name, detail = match.group(1), match.group(2).strip()
    return BadToolArguments(
        f"the model called {name!r} with arguments the schema refuses: {detail}",
        name=name,
        detail=detail,
    )
