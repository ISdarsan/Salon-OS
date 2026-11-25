"""LLM errors. Messages are safe to show to a client: no URLs, headers, keys, prompts or provider internals."""

from __future__ import annotations

from typing import Any

from app.core.errors import ServiceUnavailableError, UnprocessableError


class LLMUnavailableError(ServiceUnavailableError):
    code = "llm_unavailable"
    message = "No language-model provider could answer right now."
    attempts: list[Any]  # the failed provider attempts, so the caller can still meter them

    def __init__(self, message: str | None = None, *, attempts: list[Any] | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts or []


class LLMBlockedError(ServiceUnavailableError):
    code = "llm_blocked_by_policy"
    message = "No permitted language-model provider is configured for this request."


class LLMDisabledError(ServiceUnavailableError):
    code = "llm_disabled"
    message = "Language-model reasoning is switched off."


class LLMInvalidOutputError(UnprocessableError):
    code = "llm_invalid_output"
    message = "The language model did not return a valid answer."
    attempts: list[Any]

    def __init__(self, message: str | None = None, *, attempts: list[Any] | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts or []


class ProviderError(Exception):
    """Internal: one provider attempt failed. `code` is a short machine code; `retryable` says whether a retry may help."""

    def __init__(self, code: str, *, retryable: bool = False, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable
        self.detail = detail  # short, already-sanitised text for logs
