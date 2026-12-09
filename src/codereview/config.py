"""Runtime configuration, read from the environment with sane defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_ANTHROPIC_MODEL = "claude-3-5-sonnet-20241022"


@dataclass(frozen=True)
class Settings:
    """Everything the CLI needs to know that is not a command-line flag."""

    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    openai_model: str = DEFAULT_OPENAI_MODEL
    anthropic_model: str = DEFAULT_ANTHROPIC_MODEL
    provider: str = "auto"
    fail_on: str = "none"
    max_patch_chars: int = 6000
    max_files: int = 40
    max_annotations: int = 25

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings":
        source = os.environ if env is None else env
        return cls(
            openai_api_key=source.get("OPENAI_API_KEY") or None,
            anthropic_api_key=source.get("ANTHROPIC_API_KEY") or None,
            openai_model=source.get("CODEREVIEW_OPENAI_MODEL", DEFAULT_OPENAI_MODEL),
            anthropic_model=source.get("CODEREVIEW_ANTHROPIC_MODEL", DEFAULT_ANTHROPIC_MODEL),
            provider=source.get("CODEREVIEW_PROVIDER", "auto"),
            fail_on=source.get("CODEREVIEW_FAIL_ON", "none"),
            max_patch_chars=int(source.get("CODEREVIEW_MAX_PATCH_CHARS", "6000")),
            max_files=int(source.get("CODEREVIEW_MAX_FILES", "40")),
            max_annotations=int(source.get("CODEREVIEW_MAX_ANNOTATIONS", "25")),
        )

    def with_overrides(self, **overrides: object) -> "Settings":
        from dataclasses import replace

        clean = {key: value for key, value in overrides.items() if value is not None}
        return replace(self, **clean)  # type: ignore[arg-type]
