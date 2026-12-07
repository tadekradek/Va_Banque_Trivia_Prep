from types import SimpleNamespace

from features.study_assistant.context import build_context
from services.ai import create_response, response_statistics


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
    }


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
        "output_tokens": None,
    }
