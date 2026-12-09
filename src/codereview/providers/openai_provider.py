"""OpenAI provider: structured annotations through a forced function call."""

from __future__ import annotations

import json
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

TOOL_SPEC = {"type": "function", "function": ANNOTATION_TOOL}
TOOL_CHOICE = {"type": "function", "function": {"name": ANNOTATION_TOOL["name"]}}


class OpenAIProvider(ModelProvider):
    name = "openai"

    def __init__(self, model: str | None = None, api_key: str | None = None, client: Any = None) -> None:
        super().__init__(model or os.environ.get("CODEREVIEW_OPENAI_MODEL") or "gpt-4o-mini")
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY")
        self._client = client

    def available(self) -> bool:
        return self._client is not None or bool(self._api_key)

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self._api_key:
            raise ProviderError("OPENAI_API_KEY is not set")
        from openai import OpenAI  # imported lazily so tests never need the SDK

        return OpenAI(api_key=self._api_key)

    def review(self, request: ReviewRequest) -> ProviderResponse:
        client = self._get_client()
        try:
            response = client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": build_user_prompt(request)},
                ],
                tools=[TOOL_SPEC],
                tool_choice=TOOL_CHOICE,
                temperature=0,
            )
        except Exception as exc:  # network, auth, rate limit, schema rejection
            raise ProviderError(f"OpenAI request failed: {exc}") from exc

        message = response.choices[0].message
        payload: dict[str, Any] | None = None
        for call in getattr(message, "tool_calls", None) or []:
            if call.function.name != ANNOTATION_TOOL["name"]:
                continue
            try:
                payload = json.loads(call.function.arguments)
            except json.JSONDecodeError as exc:
                raise ProviderError(f"OpenAI returned invalid JSON arguments: {exc}") from exc
            break
        if payload is None:
            raise ProviderError("OpenAI did not call report_annotations")

        annotations, warnings = self.parse_payload(payload, request.file_path)
        usage = getattr(response, "usage", None)
        summary = payload.get("summary") if isinstance(payload.get("summary"), str) else ""
        return ProviderResponse(
            annotations=annotations,
            model=self.model,
            summary=summary,
            input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
            warnings=warnings,
        )
