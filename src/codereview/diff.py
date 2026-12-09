"""Unified diff parsing.

`git diff` output is turned into structured objects the rest of the package can
reason about: which files changed, which lines were added and at what line
number in the new file, and which language each file is written in.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

HUNK_RE = re.compile(
    r"^@@ -(?P<old_start>\d+)(?:,(?P<old_len>\d+))? "
    r"\+(?P<new_start>\d+)(?:,(?P<new_len>\d+))? @@ ?(?P<section>.*)$"
)
GIT_HEADER_RE = re.compile(r"^diff --git a/(?P<old>.+?) b/(?P<new>.+)$")

EXTENSION_LANGUAGES = {
    ".py": "python",
    ".pyi": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".go": "go",
    ".java": "java",
    ".kt": "kotlin",
    ".rb": "ruby",
    ".rs": "rust",
    ".php": "php",
    ".cs": "csharp",
    ".sql": "sql",
    ".sh": "shell",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".json": "json",
    ".tf": "terraform",
}


def language_for_path(path: str) -> str:
    """Best-effort language name for a path, used to pick prompt wording."""
    _, ext = os.path.splitext(path.lower())
    return EXTENSION_LANGUAGES.get(ext, "text")


@dataclass
class Line:
    """One line inside a hunk."""

    kind: str  # "add", "del" or "context"
    text: str
    old_lineno: int | None = None
    new_lineno: int | None = None


@dataclass
class Hunk:
    old_start: int
    old_len: int
    new_start: int
    new_len: int
    section: str = ""
    lines: list[Line] = field(default_factory=list)


@dataclass
class FileDiff:
    """A single file's changes inside a unified diff."""

    path: str
    old_path: str | None = None
    hunks: list[Hunk] = field(default_factory=list)
    is_new: bool = False
    is_deleted: bool = False
    is_binary: bool = False

    @property
    def added_lines(self) -> list[Line]:
        return [line for hunk in self.hunks for line in hunk.lines if line.kind == "add"]

    @property
    def removed_lines(self) -> list[Line]:
        return [line for hunk in self.hunks for line in hunk.lines if line.kind == "del"]

    @property
    def changed_line_count(self) -> int:
        return len(self.added_lines) + len(self.removed_lines)

    @property
    def language(self) -> str:
        return language_for_path(self.path)

    def patch_text(self, hunks: list[Hunk] | None = None) -> str:
        """Render the file back to unified-diff text, optionally for a subset of hunks."""
        selected = self.hunks if hunks is None else hunks
        out = [f"--- a/{self.old_path or self.path}", f"+++ b/{self.path}"]
        for hunk in selected:
            header = (
                f"@@ -{hunk.old_start},{hunk.old_len} "
                f"+{hunk.new_start},{hunk.new_len} @@ {hunk.section}"
            ).rstrip()
            out.append(header)
            for line in hunk.lines:
                prefix = {"add": "+", "del": "-", "context": " "}[line.kind]
                out.append(prefix + line.text)
        return "\n".join(out)


def parse_unified_diff(text: str) -> list[FileDiff]:
    """Parse unified diff text into FileDiff objects.

    Handles `git diff` output with and without the `diff --git` header, new and
    deleted files, binary markers, and the "No newline at end of file" marker.
    """
    files: list[FileDiff] = []
    current: FileDiff | None = None
    hunk: Hunk | None = None
    old_remaining = 0
    new_remaining = 0
    old_no = 0
    new_no = 0

    lines = text.splitlines()
    index = 0
    total = len(lines)

    def start_file(path: str) -> FileDiff:
        file_diff = FileDiff(path=path)
        files.append(file_diff)
        return file_diff

    while index < total:
        raw = lines[index]
        index += 1

        if raw.startswith("diff --git "):
            match = GIT_HEADER_RE.match(raw)
            current = start_file(match.group("new") if match else raw.split()[-1])
            hunk = None
            continue

        if raw.startswith("--- ") and index < total and lines[index].startswith("+++ "):
            old_name = raw[4:].strip()
            new_name = lines[index][4:].strip()
            index += 1
            # A `diff --git` header already opened this file; otherwise this pair starts one.
            if current is None or current.hunks:
                current = start_file(new_name.removeprefix("b/"))
            if old_name == "/dev/null":
                current.is_new = True
            if new_name == "/dev/null":
                current.is_deleted = True
            current.old_path = None if old_name == "/dev/null" else old_name.removeprefix("a/")
            current.path = (
                current.path if new_name == "/dev/null" else new_name.removeprefix("b/")
            )
            continue

        if current is None:
            continue

        if raw.startswith("new file mode"):
            current.is_new = True
            continue
        if raw.startswith("deleted file mode"):
            current.is_deleted = True
            continue
        if raw.startswith("Binary files ") or raw.startswith("GIT binary patch"):
            current.is_binary = True
            continue

        match = HUNK_RE.match(raw)
        if match:
            old_start = int(match.group("old_start"))
            old_len = int(match.group("old_len") or 1)
            new_start = int(match.group("new_start"))
            new_len = int(match.group("new_len") or 1)
            hunk = Hunk(
                old_start=old_start,
                old_len=old_len,
                new_start=new_start,
                new_len=new_len,
                section=match.group("section") or "",
            )
            current.hunks.append(hunk)
            old_remaining, new_remaining = old_len, new_len
            old_no, new_no = old_start, new_start
            continue

        if hunk is None:
            continue

        if raw.startswith("\\"):
            continue

        if old_remaining <= 0 and new_remaining <= 0:
            # Hunk body exhausted; stray text is metadata we do not model.
            continue

        if raw.startswith("+"):
            hunk.lines.append(Line("add", raw[1:], None, new_no))
            new_no += 1
            new_remaining -= 1
        elif raw.startswith("-"):
            hunk.lines.append(Line("del", raw[1:], old_no, None))
            old_no += 1
            old_remaining -= 1
        else:
            text_line = raw[1:] if raw.startswith(" ") else raw
            hunk.lines.append(Line("context", text_line, old_no, new_no))
            old_no += 1
            new_no += 1
            old_remaining -= 1
            new_remaining -= 1

    return [file_diff for file_diff in files if file_diff.path]
