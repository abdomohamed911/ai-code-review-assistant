"""AI code review assistant.

A small review pipeline that parses a unified diff, routes each changed file to
the model provider that fits the kind of review it needs, asks the model for
structured annotations through tool calling, merges those with deterministic
security rules, and renders a report.
"""

from codereview.annotations import Annotation, ReviewReport
from codereview.diff import FileDiff, parse_unified_diff
from codereview.reviewer import Reviewer, ReviewOptions
from codereview.router import Router, TaskType, classify

__all__ = [
    "Annotation",
    "ReviewReport",
    "FileDiff",
    "parse_unified_diff",
    "Reviewer",
    "ReviewOptions",
    "Router",
    "TaskType",
    "classify",
]

__version__ = "0.1.0"
