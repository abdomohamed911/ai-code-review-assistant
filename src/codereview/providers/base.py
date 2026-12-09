"""Provider contract shared by the OpenAI, Anthropic and offline mock providers."""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any

from codereview.annotations import Annotation, AnnotationError, annotation_from_payload

SYSTEM_PROMPT = """You are a senior engineer reviewing a pull request.

You receive one file's unified diff. Report only problems that this diff introduces or
makes worse. Do not ask for context you were not given, do not restate the diff, and do
not invent file contents. If the patch is fine, return an empty annotation list.

Severity guide:
- critical: exploitable now, or data loss in a normal code path.
- high: a real security or correctness defect that should block the merge.
- medium: a defect or design problem worth fixing before it spreads.
- low: a small correctness or clarity improvement.
- info: a note, not a defect.

Prefer few high-signal findings over many style nits. Every annotation needs a concrete
suggestion the author can act on. Answer by calling the report_annotations tool once."""

TASK_INSTRUCTIONS = {
    "security": (
        "This change touches authentication, secrets, queries or process execution. "
        "Review it as a security reviewer: injection, authorization gaps, secret handling, "
        "unsafe deserialization, transport settings."
    ),
    "logic": (
        "Review this change for correctness: edge cases, error handling, concurrency, "
        "boundary conditions, resource leaks and regressions in behaviour."
    ),
    "style": (
        "This is a small or cosmetic change. Review it for maintainability and clarity, "
        "and only raise correctness issues that are obvious from the patch."
    ),
    "summary": (
        "Summarise what this change does and call out the riskiest part of it."
    ),
}


class ProviderError(RuntimeError):
    """The provider could not complete a review."""


@dataclass
class ReviewRequest:
    """One unit of work handed to a provider: a file's patch and what to look for."""

    file_path: str
    language: str
    patch: str
    task: str = "logic"
    max_annotations: int = 25
    instructions: str = ""


@dataclass
class ProviderResponse:
    annotations: list[Annotation] = field(default_factory=list)
    model: str = ""
    summary: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    warnings: list[str] = field(default_factory=list)


def build_user_prompt(request: ReviewRequest) -> str:
    task_hint = TASK_INSTRUCTIONS.get(request.task, TASK_INSTRUCTIONS["logic"])
    parts = [
        f"File: {request.file_path}",
        f"Language: {request.language}",
        f"Review focus: {task_hint}",
        f"Return at most {request.max_annotations} annotations, highest severity first.",
    ]
    if request.instructions:
        parts.append(f"Extra instructions from the team: {request.instructions}")
    parts.append("Diff:")
    parts.append("```diff")
    parts.append(request.patch)
    parts.append("```")
    return "\n".join(parts)


class ModelProvider(abc.ABC):
    """A model backend that returns structured annotations for a patch."""

    name: str = "base"

    def __init__(self, model: str = "") -> None:
        self.model = model

    @abc.abstractmethod
    def available(self) -> bool:
        """Whether this provider has what it needs (an API key or an injected client)."""

    @abc.abstractmethod
    def review(self, request: ReviewRequest) -> ProviderResponse:
        """Review one patch and return validated annotations."""

    def parse_payload(self, payload: Any, file_path: str) -> tuple[list[Annotation], list[str]]:
        """Validate the tool-call payload shared by both real providers."""
        if not isinstance(payload, dict):
            raise ProviderError(f"{self.name} returned a non-object tool payload")
        items = payload.get("annotations")
        if not isinstance(items, list):
            raise ProviderError(f"{self.name} tool payload has no annotations list")
        annotations: list[Annotation] = []
        warnings: list[str] = []
        for item in items:
            try:
                annotations.append(
                    annotation_from_payload(item, file=file_path, source=f"model:{self.name}")
                )
            except AnnotationError as exc:
                warnings.append(f"dropped malformed annotation: {exc}")
        return annotations, warnings
