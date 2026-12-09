"""Anthropic provider: structured annotations through a forced tool use block."""

from __future__ import annotations

import os
from typing import Any

from codereview.annotations import ANNOTATION_TOOL
from codereview.providers.base import (
    SYSTEM_PROMPT,
    ModelProvider,
    ProviderError,
    ProviderResponse,
    ReviewRequest,
    build_user_prompt,
)

TOOL_SPEC = {
    "name": ANNOTATION_TOOL["name"],
    "description": ANNOTATION_TOOL["description"],
    "input_schema": ANNOTATION_TOOL["parameters"],
}
TOOL_CHOICE = {"type": "tool", "name": ANNOTATION_TOOL["name"]}


class AnthropicProvider(ModelProvider):
    name = "anthropic"

    def __init__(self, model: str | None = None, api_key: str | None = None, client: Any = None) -> None:
        super().__init__(
            model or os.environ.get("CODEREVIEW_ANTHROPIC_MODEL") or "claude-3-5-sonnet-20241022"
        )
        self._api_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        self._client = client

    def available(self) -> bool:
        return self._client is not None or bool(self._api_key)

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self._api_key:
            raise ProviderError("ANTHROPIC_API_KEY is not set")
        from anthropic import Anthropic  # imported lazily so tests never need the SDK

        return Anthropic(api_key=self._api_key)

    def review(self, request: ReviewRequest) -> ProviderResponse:
        client = self._get_client()
        try:
            response = client.messages.create(
                model=self.model,
                max_tokens=2048,
                temperature=0,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": build_user_prompt(request)}],
                tools=[TOOL_SPEC],
                tool_choice=TOOL_CHOICE,
            )
        except Exception as exc:
            raise ProviderError(f"Anthropic request failed: {exc}") from exc

        payload: dict[str, Any] | None = None
        for block in getattr(response, "content", None) or []:
            if getattr(block, "type", None) == "tool_use" and getattr(block, "name", "") == ANNOTATION_TOOL["name"]:
                payload = block.input
                break
        if not isinstance(payload, dict):
            raise ProviderError("Anthropic did not call report_annotations")

        annotations, warnings = self.parse_payload(payload, request.file_path)
        usage = getattr(response, "usage", None)
        summary = payload.get("summary") if isinstance(payload.get("summary"), str) else ""
        return ProviderResponse(
            annotations=annotations,
            model=self.model,
            summary=summary,
            input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
            warnings=warnings,
        )
