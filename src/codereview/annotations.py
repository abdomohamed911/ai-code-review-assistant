"""Annotation model, the tool schema handed to the models, and report rendering."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

SEVERITY_ORDER = ["info", "low", "medium", "high", "critical"]
SEVERITY_RANK = {name: index for index, name in enumerate(SEVERITY_ORDER)}
CATEGORIES = ["security", "bug", "performance", "maintainability", "style", "test"]


class AnnotationError(ValueError):
    """Raised when a model returns an annotation we cannot use."""


@dataclass
class Annotation:
    """One finding about one file."""

    file: str
    severity: str
    title: str
    detail: str
    line: int | None = None
    category: str = "maintainability"
    suggestion: str = ""
    source: str = "model"

    def __post_init__(self) -> None:
        self.severity = str(self.severity).strip().lower()
        if self.severity not in SEVERITY_RANK:
            self.severity = "medium"
        self.category = str(self.category).strip().lower()
        if self.category not in CATEGORIES:
            self.category = "maintainability"
        if isinstance(self.line, str):
            stripped = self.line.strip()
            self.line = int(stripped) if stripped.isdigit() else None
        elif self.line is not None and not isinstance(self.line, int):
            self.line = None

    @property
    def rank(self) -> int:
        return SEVERITY_RANK[self.severity]

    def key(self) -> tuple[str, int | None, str]:
        return (self.file, self.line, self.title.strip().lower())

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "line": self.line,
            "severity": self.severity,
            "category": self.category,
            "title": self.title,
            "detail": self.detail,
            "suggestion": self.suggestion,
            "source": self.source,
        }


def annotation_from_payload(payload: Any, *, file: str, source: str) -> Annotation:
    """Validate one item from a model's tool call and turn it into an Annotation."""
    if not isinstance(payload, dict):
        raise AnnotationError(f"annotation must be an object, got {type(payload).__name__}")
    title = payload.get("title")
    detail = payload.get("detail")
    if not isinstance(title, str) or not title.strip():
        raise AnnotationError("annotation is missing a title")
    if not isinstance(detail, str) or not detail.strip():
        raise AnnotationError("annotation is missing a detail")
    suggestion = payload.get("suggestion") or ""
    if not isinstance(suggestion, str):
        suggestion = str(suggestion)
    return Annotation(
        file=file,
        line=payload.get("line"),
        severity=payload.get("severity", "medium"),
        category=payload.get("category", "maintainability"),
        title=title.strip(),
        detail=detail.strip(),
        suggestion=suggestion.strip(),
        source=source,
    )


ANNOTATION_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "line": {
            "type": ["integer", "null"],
            "description": "1-based line number in the new version of the file, or null for a file-level finding.",
        },
        "severity": {"type": "string", "enum": SEVERITY_ORDER},
        "category": {"type": "string", "enum": CATEGORIES},
        "title": {"type": "string", "description": "Short headline, at most 80 characters."},
        "detail": {"type": "string", "description": "What is wrong and why it matters."},
        "suggestion": {"type": "string", "description": "A concrete fix or the safer alternative."},
    },
    "required": ["line", "severity", "category", "title", "detail", "suggestion"],
}

ANNOTATION_TOOL: dict[str, Any] = {
    "name": "report_annotations",
    "description": (
        "Return every review finding for the supplied file diff. Call this exactly once. "
        "Only report issues that the diff itself introduces or makes worse; do not invent "
        "context that is not in the patch, and return an empty list when the patch is fine."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "annotations": {"type": "array", "items": ANNOTATION_ITEM_SCHEMA},
            "summary": {
                "type": "string",
                "description": "One or two sentences describing the change and its main risk.",
            },
        },
        "required": ["annotations", "summary"],
    },
}


@dataclass
class FileReview:
    """Bookkeeping for one reviewed file."""

    path: str
    language: str
    task: str
    provider: str
    model: str
    added: int
    removed: int
    chunks: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "language": self.language,
            "task": self.task,
            "provider": self.provider,
            "model": self.model,
            "added": self.added,
            "removed": self.removed,
            "chunks": self.chunks,
        }


@dataclass
class ReviewReport:
    """Everything one review run produced."""

    files: list[FileReview] = field(default_factory=list)
    annotations: list[Annotation] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    generated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    def severity_counts(self) -> dict[str, int]:
        counts = {name: 0 for name in SEVERITY_ORDER}
        for annotation in self.annotations:
            counts[annotation.severity] += 1
        return counts

    def highest_severity(self) -> str | None:
        if not self.annotations:
            return None
        return max(self.annotations, key=lambda item: item.rank).severity

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "files": [item.to_dict() for item in self.files],
            "summary": {"counts": self.severity_counts(), "total": len(self.annotations)},
            "annotations": [item.to_dict() for item in self.annotations],
            "errors": self.errors,
            "skipped": self.skipped,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    def to_text(self) -> str:
        lines: list[str] = []
        counts = self.severity_counts()
        lines.append(
            f"{len(self.files)} file(s) reviewed, {len(self.annotations)} finding(s): "
            + ", ".join(f"{name}={count}" for name, count in counts.items() if count)
            if self.annotations
            else f"{len(self.files)} file(s) reviewed, no findings"
        )
        for review in self.files:
            lines.append(
                f"  - {review.path} ({review.language}) -> {review.task} review via "
                f"{review.provider}/{review.model}, +{review.added}/-{review.removed}"
            )
        if self.annotations:
            lines.append("")
        for annotation in self.annotations:
            where = annotation.file if annotation.line is None else f"{annotation.file}:{annotation.line}"
            lines.append(f"{where} [{annotation.severity.upper()}] {annotation.title}")
            lines.append(f"    {annotation.detail}")
            if annotation.suggestion:
                lines.append(f"    fix: {annotation.suggestion}")
            lines.append(f"    source: {annotation.source} / category: {annotation.category}")
        for error in self.errors:
            lines.append(f"error: {error['file']}: {error['error']}")
        return "\n".join(lines)

    def to_markdown(self) -> str:
        counts = self.severity_counts()
        out: list[str] = ["# AI code review", ""]
        out.append(f"Generated {self.generated_at} by ai-code-review-assistant.")
        out.append("")
        out.append("| Severity | Findings |")
        out.append("| --- | --- |")
        for name in reversed(SEVERITY_ORDER):
            out.append(f"| {name} | {counts[name]} |")
        out.append("")
        if self.files:
            out.append("## Files reviewed")
            out.append("")
            out.append("| File | Language | Review type | Provider | Lines |")
            out.append("| --- | --- | --- | --- | --- |")
            for review in self.files:
                out.append(
                    f"| `{review.path}` | {review.language} | {review.task} | "
                    f"{review.provider}/{review.model} | +{review.added}/-{review.removed} |"
                )
            out.append("")
        if not self.annotations:
            out.append("No findings.")
            out.append("")
        grouped: dict[str, list[Annotation]] = {}
        for annotation in self.annotations:
            grouped.setdefault(annotation.file, []).append(annotation)
        for path, items in grouped.items():
            out.append(f"## `{path}`")
            out.append("")
            for annotation in items:
                location = "file" if annotation.line is None else f"line {annotation.line}"
                out.append(
                    f"- **{annotation.severity}** ({location}, {annotation.category}) "
                    f"{annotation.title}"
                )
                out.append(f"  {annotation.detail}")
                if annotation.suggestion:
                    out.append(f"  Suggested fix: {annotation.suggestion}")
                out.append(f"  <sub>source: {annotation.source}</sub>")
            out.append("")
        if self.errors:
            out.append("## Files that could not be reviewed")
            out.append("")
            for error in self.errors:
                out.append(f"- `{error['file']}`: {error['error']}")
            out.append("")
        if self.skipped:
            out.append("## Skipped")
            out.append("")
            for item in self.skipped:
                out.append(f"- `{item['file']}`: {item['reason']}")
            out.append("")
        return "\n".join(out).rstrip() + "\n"

    def exit_code(self, fail_on: str = "none") -> int:
        """0 when nothing at or above the threshold was found, 1 otherwise."""
        threshold = fail_on.strip().lower()
        if threshold in ("", "none", "off"):
            return 0
        if threshold not in SEVERITY_RANK:
            raise ValueError(f"unknown severity threshold: {fail_on}")
        if not self.annotations:
            return 0
        return 1 if max(item.rank for item in self.annotations) >= SEVERITY_RANK[threshold] else 0
