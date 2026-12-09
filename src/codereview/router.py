"""Routing: decide what kind of review a file needs, and which provider does it.

The point of the router is that the two providers are not interchangeable for
every job. Security review benefits from the model that follows long structured
instructions most closely, while high-volume logic and style review is cheaper on
the faster, lower-cost model. The table below is configuration, not magic: it can
be overridden per run and falls back when a provider has no API key.
"""

from __future__ import annotations

from enum import Enum

from codereview.diff import FileDiff
from codereview.providers.base import ModelProvider

SECURITY_KEYWORDS = (
    "auth",
    "token",
    "password",
    "secret",
    "crypto",
    "sql",
    "query",
    "exec",
    "eval",
    "sanitiz",
    "permission",
    "session",
    "jwt",
    "csrf",
    "xss",
    "deserialize",
    "pickle",
    "subprocess",
    "shell",
    "tls",
    "ssl",
    "certificate",
    "encrypt",
    "decrypt",
    "hmac",
)


class TaskType(str, Enum):
    SECURITY = "security"
    LOGIC = "logic"
    STYLE = "style"
    SUMMARY = "summary"


DEFAULT_ROUTING: dict[TaskType, str] = {
    TaskType.SECURITY: "anthropic",
    TaskType.LOGIC: "openai",
    TaskType.STYLE: "openai",
    TaskType.SUMMARY: "anthropic",
}

ROUTING_RATIONALE: dict[TaskType, str] = {
    TaskType.SECURITY: (
        "security review goes to the long-instruction model, which holds the checklist "
        "and produces fewer missed classes of issue"
    ),
    TaskType.LOGIC: "correctness review is high volume, so it goes to the cheaper fast model",
    TaskType.STYLE: "cosmetic review is the cheapest job of all and never needs the larger model",
    TaskType.SUMMARY: "change summaries are written for humans and benefit from the stronger writer",
}


class NoProviderAvailable(RuntimeError):
    """No provider in the router has credentials, so nothing can be reviewed."""


def classify(file_diff: FileDiff, rule_hit_count: int = 0) -> TaskType:
    """Pick the review task for one file.

    A deterministic rule hit is the strongest signal available: if a security rule
    fired, the file needs a security read regardless of how the code looks. After
    that it is keyword density, then the size of the change.
    """
    if rule_hit_count:
        return TaskType.SECURITY
    added = [line.text for line in file_diff.added_lines]
    if not added:
        return TaskType.STYLE
    lowered = " ".join(added).lower()
    keyword_hits = sum(1 for keyword in SECURITY_KEYWORDS if keyword in lowered)
    if keyword_hits >= 2:
        return TaskType.SECURITY
    code_lines = [
        text
        for text in added
        if text.strip() and not text.strip().startswith(("#", "//", "*", "/*"))
    ]
    if len(code_lines) <= 3:
        return TaskType.STYLE
    return TaskType.LOGIC


class Router:
    """Chooses a provider for a task, honouring an explicit preference first."""

    def __init__(
        self,
        providers: dict[str, ModelProvider],
        preference: str = "auto",
        routing: dict[TaskType, str] | None = None,
    ) -> None:
        self.providers = providers
        self.preference = (preference or "auto").lower()
        self.routing = {**DEFAULT_ROUTING, **(routing or {})}

    def available_providers(self) -> list[str]:
        return [name for name, provider in self.providers.items() if provider.available()]

    def choose(self, task: TaskType) -> tuple[TaskType, ModelProvider]:
        if self.preference != "auto":
            preferred = self.providers.get(self.preference)
            if preferred is None:
                raise NoProviderAvailable(f"unknown provider: {self.preference}")
            if preferred.available():
                return task, preferred
            raise NoProviderAvailable(
                f"provider {self.preference!r} was requested but is not configured"
            )

        target = self.routing[task]
        order = [target] + [name for name in self.providers if name != target]
        for name in order:
            provider = self.providers.get(name)
            if provider is not None and provider.available():
                return task, provider
        raise NoProviderAvailable(
            "no provider is configured: set OPENAI_API_KEY or ANTHROPIC_API_KEY "
            "(or pass --provider mock for an offline demo)"
        )

    def describe(self) -> dict[str, str]:
        return {
            task.value: f"{self.routing[task]} ({ROUTING_RATIONALE[task]})"
            for task in DEFAULT_ROUTING
        }
