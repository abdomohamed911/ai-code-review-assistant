import json
from types import SimpleNamespace

import pytest

from codereview.providers.base import ProviderError, ReviewRequest
from codereview.providers.anthropic_provider import AnthropicProvider
from codereview.providers.openai_provider import OpenAIProvider

PAYLOAD = {
    "annotations": [
        {
            "line": 4,
            "severity": "high",
            "category": "security",
            "title": "SQL built by concatenation",
            "detail": "The value is concatenated into the statement.",
            "suggestion": "Bind the value as a parameter.",
        },
        {"title": "no detail"},  # malformed: dropped with a warning
    ],
    "summary": "Adds a query helper.",
}

REQUEST = ReviewRequest(
    file_path="api/reports.py",
    language="python",
    patch="--- a/api/reports.py\n+++ b/api/reports.py\n@@ -1 +1 @@\n-x = 1\n+x = 2",
    task="security",
)


def fake_openai(payload):
    calls = {}

    def create(**kwargs):
        calls.update(kwargs)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="",
                        tool_calls=[
                            SimpleNamespace(
                                function=SimpleNamespace(
                                    name="report_annotations", arguments=json.dumps(payload)
                                )
                            )
                        ],
                    )
                )
            ],
            usage=SimpleNamespace(prompt_tokens=120, completion_tokens=45),
        )

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return client, calls


def test_openai_parses_tool_call():
    client, calls = fake_openai(PAYLOAD)
    provider = OpenAIProvider(client=client)
    response = provider.review(REQUEST)
    assert response.model == "gpt-4o-mini"
    assert len(response.annotations) == 1
    assert response.annotations[0].severity == "high"
    assert response.annotations[0].source == "model:openai"
    assert response.summary == "Adds a query helper."
    assert response.input_tokens == 120 and response.output_tokens == 45
    assert len(response.warnings) == 1
    assert calls["tool_choice"]["function"]["name"] == "report_annotations"
    assert calls["temperature"] == 0


def test_openai_requires_a_tool_call():
    client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **kwargs: SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content="looks fine", tool_calls=[]))]
                )
            )
        )
    )
    with pytest.raises(ProviderError, match="did not call report_annotations"):
        OpenAIProvider(client=client).review(REQUEST)


def test_openai_invalid_json_arguments():
    client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **kwargs: SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            message=SimpleNamespace(
                                content="",
                                tool_calls=[
                                    SimpleNamespace(
                                        function=SimpleNamespace(
                                            name="report_annotations", arguments="{not json"
                                        )
                                    )
                                ],
                            )
                        )
                    ]
                )
            )
        )
    )
    with pytest.raises(ProviderError, match="invalid JSON"):
        OpenAIProvider(client=client).review(REQUEST)


def test_openai_availability():
    assert OpenAIProvider(api_key="sk-test").available() is True
    assert OpenAIProvider(api_key=None).available() is False


def fake_anthropic(payload):
    calls = {}

    def create(**kwargs):
        calls.update(kwargs)
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="text", text="Reviewing."),
                SimpleNamespace(type="tool_use", name="report_annotations", input=payload),
            ],
            usage=SimpleNamespace(input_tokens=200, output_tokens=60),
        )

    return SimpleNamespace(messages=SimpleNamespace(create=create)), calls


def test_anthropic_parses_tool_use_block():
    client, calls = fake_anthropic(PAYLOAD)
    provider = AnthropicProvider(client=client)
    response = provider.review(REQUEST)
    assert response.model == "claude-3-5-sonnet-20241022"
    assert len(response.annotations) == 1
    assert response.annotations[0].file == "api/reports.py"
    assert response.input_tokens == 200
    assert calls["tool_choice"] == {"type": "tool", "name": "report_annotations"}
    assert calls["tools"][0]["input_schema"]["required"] == ["annotations", "summary"]


def test_anthropic_without_tool_use_raises():
    client = SimpleNamespace(
        messages=SimpleNamespace(
            create=lambda **kwargs: SimpleNamespace(
                content=[SimpleNamespace(type="text", text="Nothing to report.")],
                usage=SimpleNamespace(input_tokens=1, output_tokens=1),
            )
        )
    )
    with pytest.raises(ProviderError, match="did not call report_annotations"):
        AnthropicProvider(client=client).review(REQUEST)


def test_anthropic_availability():
    assert AnthropicProvider(api_key="sk-ant-test").available() is True
    assert AnthropicProvider(api_key=None).available() is False
