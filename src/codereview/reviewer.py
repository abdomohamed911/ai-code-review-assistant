"""The review pipeline: parse, scan, route, call the model, merge, report."""

from __future__ import annotations

from dataclasses import dataclass, field

from codereview.annotations import Annotation, FileReview, ReviewReport
from codereview.diff import FileDiff, Hunk, parse_unified_diff
from codereview.providers.base import ProviderError, ReviewRequest
from codereview.router import NoProviderAvailable, Router, classify
from codereview.security import scan_file

DEFAULT_SKIP_PATTERNS = (
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "Cargo.lock",
    ".min.js",
    ".min.css",
    ".snap",
)


@dataclass
class ReviewOptions:
    max_patch_chars: int = 6000
    max_files: int = 40
    max_annotations: int = 25
    instructions: str = ""
    skip_patterns: tuple[str, ...] = DEFAULT_SKIP_PATTERNS


@dataclass
class Reviewer:
    """Runs one review pass over a unified diff."""

    router: Router
    options: ReviewOptions = field(default_factory=ReviewOptions)

    def review(self, diff_text: str) -> ReviewReport:
        report = ReviewReport()
        file_diffs = parse_unified_diff(diff_text)
        if not file_diffs:
            report.errors.append({"file": "<diff>", "error": "no file changes found in the diff"})
            return report

        for file_diff in file_diffs:
            reason = self._skip_reason(file_diff, len(report.files))
            if reason:
                report.skipped.append({"file": file_diff.path, "reason": reason})
                continue

            rule_findings = scan_file(file_diff)
            task = classify(file_diff, len(rule_findings))
            try:
                task, provider = self.router.choose(task)
            except NoProviderAvailable as exc:
                report.errors.append({"file": file_diff.path, "error": str(exc)})
                return report

            chunks = chunk_hunks(file_diff, self.options.max_patch_chars)
            model_findings: list[Annotation] = []
            for chunk in chunks:
                request = ReviewRequest(
                    file_path=file_diff.path,
                    language=file_diff.language,
                    patch=file_diff.patch_text(chunk),
                    task=task.value,
                    max_annotations=self.options.max_annotations,
                    instructions=self.options.instructions,
                )
                try:
                    response = provider.review(request)
                except ProviderError as exc:
                    report.errors.append({"file": file_diff.path, "error": str(exc)})
                    continue
                model_findings.extend(response.annotations)

            report.files.append(
                FileReview(
                    path=file_diff.path,
                    language=file_diff.language,
                    task=task.value,
                    provider=provider.name,
                    model=provider.model,
                    added=len(file_diff.added_lines),
                    removed=len(file_diff.removed_lines),
                    chunks=len(chunks),
                )
            )
            report.annotations.extend(merge_findings(rule_findings + model_findings))

        report.annotations.sort(
            key=lambda item: (item.file, -item.rank, item.line if item.line is not None else 0)
        )
        return report

    def _skip_reason(self, file_diff: FileDiff, reviewed_so_far: int) -> str | None:
        if file_diff.is_deleted:
            return "file deleted"
        if file_diff.is_binary:
            return "binary file"
        if not file_diff.added_lines and not file_diff.removed_lines:
            return "no changed lines"
        for pattern in self.options.skip_patterns:
            if pattern in file_diff.path:
                return f"matches skip pattern {pattern}"
        if reviewed_so_far >= self.options.max_files:
            return f"beyond --max-files {self.options.max_files}"
        return None


def chunk_hunks(file_diff: FileDiff, max_chars: int) -> list[list[Hunk]]:
    """Split a file's hunks into groups small enough for one model call."""
    if not file_diff.hunks:
        return [[]]
    chunks: list[list[Hunk]] = []
    current: list[Hunk] = []
    size = 0
    for hunk in file_diff.hunks:
        hunk_size = 80 + sum(len(line.text) + 1 for line in hunk.lines)
        if current and size + hunk_size > max_chars:
            chunks.append(current)
            current = []
            size = 0
        current.append(hunk)
        size += hunk_size
    if current:
        chunks.append(current)
    return chunks


def merge_findings(findings: list[Annotation]) -> list[Annotation]:
    """Drop duplicates, keeping the highest-severity version of each finding.

    Two sources can describe the same line (a rule and the model). The rule text is
    usually more precise about the mechanism, so on an equal severity tie the first
    entry wins and callers pass rule findings first.
    """
    merged: dict[tuple[str, int | None, str], Annotation] = {}
    for finding in findings:
        key = finding.key()
        existing = merged.get(key)
        if existing is None or finding.rank > existing.rank:
            merged[key] = finding
    return list(merged.values())
