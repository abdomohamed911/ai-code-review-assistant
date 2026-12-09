"""Deterministic offline provider.

It exists for two reasons: the unit tests need a provider with no network and no
API key, and the README demo shows a real report without spending tokens. It is
deliberately simple: it flags over-long lines and TODO/FIXME markers on added
lines. It is never selected automatically, only with `--provider mock`.
"""

from __future__ import annotations

from codereview.annotations import Annotation
from codereview.diff import parse_unified_diff
from codereview.providers.base import ModelProvider, ProviderResponse, ReviewRequest

MAX_LINE_LENGTH = 100


class MockProvider(ModelProvider):
    name = "mock"

    def __init__(self, model: str = "offline-mock-v1") -> None:
        super().__init__(model)

    def available(self) -> bool:
        return True

    def review(self, request: ReviewRequest) -> ProviderResponse:
        annotations: list[Annotation] = []
        for file_diff in parse_unified_diff(request.patch):
            for line in file_diff.added_lines:
                text = line.text
                if len(text) > MAX_LINE_LENGTH:
                    annotations.append(
                        Annotation(
                            file=request.file_path,
                            line=line.new_lineno,
                            severity="low",
                            category="style",
                            title=f"Line longer than {MAX_LINE_LENGTH} characters",
                            detail=f"This added line is {len(text)} characters long, which is hard to read in a split diff.",
                            suggestion="Wrap the expression or extract a named intermediate value.",
                            source="model:mock",
                        )
                    )
                upper = text.upper()
                if "TODO" in upper or "FIXME" in upper:
                    marker = "TODO" if "TODO" in upper else "FIXME"
                    annotations.append(
                        Annotation(
                            file=request.file_path,
                            line=line.new_lineno,
                            severity="medium",
                            category="maintainability",
                            title=f"{marker} marker added to committed code",
                            detail=f"The patch adds a {marker} comment. Unfinished work in a merge request tends to ship.",
                            suggestion="Resolve it now or link a tracked issue in the comment.",
                            source="model:mock",
                        )
                    )
        return ProviderResponse(
            annotations=annotations[: request.max_annotations],
            model=self.model,
            summary="Offline mock review: long lines and unfinished-work markers only.",
        )
