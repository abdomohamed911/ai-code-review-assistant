import pytest

from codereview.diff import parse_unified_diff
from codereview.providers.base import ModelProvider, ProviderResponse
from codereview.router import (
    DEFAULT_ROUTING,
    NoProviderAvailable,
    Router,
    TaskType,
    classify,
)


class StubProvider(ModelProvider):
    def __init__(self, name: str, available: bool = True) -> None:
        super().__init__(model=f"{name}-model")
        self.name = name
        self._available = available

    def available(self) -> bool:
        return self._available

    def review(self, request):  # pragma: no cover - not used here
        return ProviderResponse(model=self.model)


def file_diff(added_lines, path="app.py"):
    body = "".join(f"+{line}\n" for line in added_lines)
    diff = (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        f"@@ -1,0 +1,{len(added_lines)} @@\n"
        f"{body}"
    )
    return parse_unified_diff(diff)[0]


def test_rule_hit_forces_security_review():
    assert classify(file_diff(["x = 1"]), rule_hit_count=1) is TaskType.SECURITY


def test_security_keywords_trigger_security_review():
    diff = file_diff(
        [
            "token = request.headers.get('authorization')",
            "password = body['password']",
            "session['user'] = verify(token, password)",
        ]
    )
    assert classify(diff) is TaskType.SECURITY


def test_tiny_change_is_style_review():
    assert classify(file_diff(["# explain the retry policy"])) is TaskType.STYLE


def test_ordinary_change_is_logic_review():
    diff = file_diff(
        [
            "def total(rows):",
            "    return sum(row['amount'] for row in rows)",
            "",
            "def average(rows):",
            "    return total(rows) / len(rows)",
        ]
    )
    assert classify(diff) is TaskType.LOGIC


def test_routing_table_sends_security_to_anthropic():
    router = Router({"openai": StubProvider("openai"), "anthropic": StubProvider("anthropic")})
    task, provider = router.choose(TaskType.SECURITY)
    assert task is TaskType.SECURITY
    assert provider.name == "anthropic"
    assert router.choose(TaskType.LOGIC)[1].name == "openai"


def test_falls_back_when_preferred_provider_has_no_key():
    router = Router(
        {"openai": StubProvider("openai"), "anthropic": StubProvider("anthropic", available=False)}
    )
    assert router.choose(TaskType.SECURITY)[1].name == "openai"


def test_explicit_preference_wins():
    router = Router(
        {"openai": StubProvider("openai"), "anthropic": StubProvider("anthropic")},
        preference="openai",
    )
    assert router.choose(TaskType.SECURITY)[1].name == "openai"


def test_explicit_preference_that_is_unavailable_is_an_error():
    router = Router(
        {"openai": StubProvider("openai"), "anthropic": StubProvider("anthropic", available=False)},
        preference="anthropic",
    )
    with pytest.raises(NoProviderAvailable):
        router.choose(TaskType.SECURITY)


def test_unknown_preference_is_an_error():
    router = Router({"openai": StubProvider("openai")}, preference="gemini")
    with pytest.raises(NoProviderAvailable):
        router.choose(TaskType.LOGIC)


def test_no_providers_at_all_is_an_error():
    router = Router({"openai": StubProvider("openai", available=False)})
    with pytest.raises(NoProviderAvailable):
        router.choose(TaskType.LOGIC)


def test_custom_routing_overrides_default():
    router = Router(
        {"openai": StubProvider("openai"), "anthropic": StubProvider("anthropic")},
        routing={TaskType.LOGIC: "anthropic"},
    )
    assert router.choose(TaskType.LOGIC)[1].name == "anthropic"


def test_describe_covers_every_task():
    router = Router({"openai": StubProvider("openai"), "anthropic": StubProvider("anthropic")})
    described = router.describe()
    assert set(described) == {task.value for task in DEFAULT_ROUTING}
