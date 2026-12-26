from types import SimpleNamespace

import pytest

from features.study_assistant.context import build_context
from services.ai import (
    calculate_token_cost,
    create_response,
    require_api_key,
    response_citations,
    response_statistics,
)


def test_context_contains_only_recent_messages_and_question():
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": str(i)}
        for i in range(24)
    ]
    messages = build_context(history, "New question")
    assert len(messages) == 21
    assert messages[0] == {"role": "user", "content": "4"}
    assert messages[-1] == {"role": "user", "content": "New question"}
    assert len(history) == 24


def test_context_limits_previous_message_length():
    messages = build_context([{"role": "assistant", "content": "x" * 5000}], "Why?")
    assert len(messages[0]["content"]) == 4000


def test_create_response_passes_explicit_configuration(monkeypatch):
    calls = {}

    class FakeResponses:
        def create(self, **kwargs):
            calls.update(kwargs)
            return "response"

    def fake_openai(*, api_key):
        calls["api_key"] = api_key
        return SimpleNamespace(responses=FakeResponses())

    monkeypatch.setattr("services.ai.OpenAI", fake_openai)
    result = create_response(
        api_key="test-key",
        model="test-model",
        instructions="Study",
        input="Question",
        max_output_tokens=500,
    )
    assert result == "response"
    assert calls == {
        "api_key": "test-key",
        "model": "test-model",
        "instructions": "Study",
        "input": "Question",
        "max_output_tokens": 500,
        "reasoning": {"effort": "low"},
        "text": {"verbosity": "low"},
    }


@pytest.mark.parametrize(
    ("prompt_cache_mode", "expected_mode"),
    (("explicit", "explicit"), ("implicit", "implicit")),
)
def test_gpt_6_luna_passes_prompt_cache_mode(
    monkeypatch,
    prompt_cache_mode,
    expected_mode,
):
    calls = {}

    class FakeResponses:
        def create(self, **kwargs):
            calls.update(kwargs)
            return "response"

    monkeypatch.setattr(
        "services.ai.OpenAI",
        lambda *, api_key: SimpleNamespace(responses=FakeResponses()),
    )

    create_response(
        api_key="test-key",
        model="gpt-6-luna",
        instructions="Study",
        input="Question",
        max_output_tokens=500,
        prompt_cache_mode=prompt_cache_mode,
    )

    assert calls["prompt_cache_options"] == {"mode": expected_mode}


def test_gpt_6_luna_prompt_cache_defaults_to_explicit(monkeypatch):
    calls = {}

    class FakeResponses:
        def create(self, **kwargs):
            calls.update(kwargs)
            return "response"

    monkeypatch.setattr(
        "services.ai.OpenAI",
        lambda *, api_key: SimpleNamespace(responses=FakeResponses()),
    )

    create_response(
        api_key="test-key",
        model="gpt-6-luna",
        instructions="Study",
        input="Question",
        max_output_tokens=500,
    )

    assert calls["prompt_cache_options"] == {"mode": "explicit"}


def test_create_response_can_enable_web_search_tools(monkeypatch):
    calls = {}

    class FakeResponses:
        def create(self, **kwargs):
            calls.update(kwargs)
            return "response"

    monkeypatch.setattr(
        "services.ai.OpenAI",
        lambda *, api_key: SimpleNamespace(responses=FakeResponses()),
    )
    tools = [{"type": "web_search"}]

    create_response(
        api_key="test-key",
        model="test-model",
        instructions="Study",
        input="Question",
        max_output_tokens=500,
        tools=tools,
    )

    assert calls["tools"] == tools


def _patch_anthropic(monkeypatch, stop_reason="end_turn"):
    calls = {}
    message = SimpleNamespace(
        content=[SimpleNamespace(type="text", text="Answer")],
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )

    class FakeMessages:
        def create(self, **kwargs):
            calls.update(kwargs)
            return message

    monkeypatch.setattr(
        "services.ai.anthropic.Anthropic",
        lambda *, api_key: SimpleNamespace(messages=FakeMessages()),
    )
    return calls


def test_anthropic_request_maps_haiku_settings(monkeypatch):
    calls = _patch_anthropic(monkeypatch)

    result = create_response(
        api_key="test-key",
        model="claude-haiku-5-5",
        instructions="Be brief",
        input="Question",
        max_output_tokens=1500,
        reasoning_effort="low",
        thinking_enabled=False,
    )

    assert result.output_text == "Answer"
    assert result.status == "completed"
    assert calls == {
        "model": "claude-haiku-5-5",
        "max_tokens": 1500,
        "messages": [{"role": "user", "content": "Question"}],
        "thinking": {"type": "disabled"},
        "output_config": {"effort": "low"},
        "system": "Be brief",
    }


def test_anthropic_thinking_is_adaptive_and_blank_system_is_omitted(monkeypatch):
    calls = _patch_anthropic(monkeypatch)

    create_response(
        api_key="test-key",
        model="claude-haiku-5-5",
        instructions="",
        input="Question",
        max_output_tokens=1500,
        thinking_enabled=True,
    )

    assert calls["thinking"] == {"type": "adaptive"}
    assert "system" not in calls


def test_anthropic_max_tokens_stop_is_reported_as_incomplete(monkeypatch):
    _patch_anthropic(monkeypatch, stop_reason="max_tokens")

    result = create_response(
        api_key="test-key",
        model="claude-haiku-5-5",
        instructions="",
        input="Question",
        max_output_tokens=20,
    )

    assert result.status == "incomplete"
    assert result.incomplete_details.reason == "max_output_tokens"


def test_anthropic_messages_alternate_roles_and_skip_empty_items(monkeypatch):
    calls = _patch_anthropic(monkeypatch)

    create_response(
        api_key="test-key",
        model="claude-haiku-5-5",
        instructions="",
        input=[
            {"role": "user", "content": "A"},
            {"role": "assistant", "content": "  "},
            {"role": "user", "content": "B"},
            {"role": "assistant", "content": "R"},
            {"role": "user", "content": "C"},
        ],
        max_output_tokens=100,
    )

    assert calls["messages"] == [
        {"role": "user", "content": "A\n\nB"},
        {"role": "assistant", "content": "R"},
        {"role": "user", "content": "C"},
    ]


def test_anthropic_rejects_openai_web_search_tools():
    with pytest.raises(ValueError, match="Tools are not supported"):
        create_response(
            api_key="test-key",
            model="claude-haiku-5-5",
            instructions="",
            input="Question",
            max_output_tokens=100,
            tools=[{"type": "web_search"}],
        )


def test_require_api_key_reads_provider_specific_variable(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "openai-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY is missing"):
        require_api_key("claude-haiku-5-5")
    assert require_api_key("gpt-5.5") == "openai-key"


def test_build_context_respects_max_turns():
    history = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": str(i)}
        for i in range(24)
    ]

    messages = build_context(history, "New question", max_turns=2)

    assert [message["content"] for message in messages] == [
        "20",
        "21",
        "22",
        "23",
        "New question",
    ]
    assert build_context(history, "New question", max_turns=0) == [
        {"role": "user", "content": "New question"}
    ]


def test_response_citations_returns_unique_web_links():
    citation = SimpleNamespace(
        type="url_citation",
        title="Museum collection",
        url="https://museum.example/artwork",
    )
    response = SimpleNamespace(
        output=[
            SimpleNamespace(
                content=[
                    SimpleNamespace(annotations=[citation, citation]),
                ]
            )
        ]
    )

    assert response_citations(response) == [
        {
            "title": "Museum collection",
            "url": "https://museum.example/artwork",
        }
    ]


def test_response_statistics_reports_incomplete_and_missing_usage():
    response = SimpleNamespace(
        status="incomplete",
        incomplete_details=SimpleNamespace(reason="max_output_tokens"),
        usage=None,
    )
    assert response_statistics(response) == {
        "status": "incomplete",
        "incomplete_reason": "max_output_tokens",
        "reasoning_tokens": None,
        "input_tokens": None,
        "cached_input_tokens": None,
        "cache_write_tokens": None,
        "output_tokens": None,
    }


def test_gpt_6_luna_token_cost_includes_read_and_default_cache_write_rates():
    cost = calculate_token_cost(
        model="gpt-6-luna",
        input_tokens=1000,
        cached_input_tokens=200,
        cache_write_tokens=300,
        output_tokens=400,
    )

    assert cost is not None
    assert cost.input_usd == pytest.approx(0.00005)
    assert cost.cached_input_usd == pytest.approx(0.000002)
    assert cost.cache_write_usd == pytest.approx(0.0000375)
    assert cost.output_usd == pytest.approx(0.0002)
    assert cost.total_usd == pytest.approx(0.0002895)


def test_gpt_6_luna_token_cost_uses_long_context_rates_above_threshold():
    cost = calculate_token_cost(
        model="gpt-6-luna",
        input_tokens=272001,
        cached_input_tokens=0,
        cache_write_tokens=0,
        output_tokens=1000,
    )

    assert cost is not None
    assert cost.input_usd == pytest.approx(0.0544002)
    assert cost.output_usd == pytest.approx(0.00075)
    assert cost.total_usd == pytest.approx(0.0551502)


def test_response_statistics_includes_cached_input_and_cache_write_counts():
    response = SimpleNamespace(
        status="completed",
        incomplete_details=None,
        usage=SimpleNamespace(
            input_tokens=1000,
            input_tokens_details=SimpleNamespace(
                cached_tokens=300,
                cache_write_tokens=200,
            ),
            output_tokens=100,
            output_tokens_details=None,
        ),
    )

    stats = response_statistics(response)

    assert stats["input_tokens"] == 1000
    assert stats["cached_input_tokens"] == 300
    assert stats["cache_write_tokens"] == 200
    assert stats["output_tokens"] == 100


def test_each_openai_call_uses_that_responses_token_statistics(monkeypatch):
    responses = [
        SimpleNamespace(
            status="completed",
            usage=SimpleNamespace(
                input_tokens=8174,
                output_tokens=68,
                output_tokens_details=None,
            ),
            incomplete_details=None,
        ),
        SimpleNamespace(
            status="completed",
            usage=SimpleNamespace(
                input_tokens=4321,
                output_tokens=29,
                output_tokens_details=None,
            ),
            incomplete_details=None,
        ),
    ]
    calls = []

    class FakeResponses:
        def create(self, **kwargs):
            calls.append(kwargs)
            return responses.pop(0)

    monkeypatch.setattr(
        "services.ai.OpenAI",
        lambda *, api_key: SimpleNamespace(responses=FakeResponses()),
    )
    token_counts = []
    for _ in range(2):
        response = create_response(
            api_key="test-key",
            model="gpt-4o-mini",
            instructions="Study",
            input="Question",
            max_output_tokens=500,
        )
        stats = response_statistics(response)
        token_counts.append((stats["input_tokens"], stats["output_tokens"]))

    assert len(calls) == 2
    assert token_counts == [(8174, 68), (4321, 29)]
