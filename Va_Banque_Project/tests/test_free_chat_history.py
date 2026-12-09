import json

from features.free_chat.history import (
    clear_prompt_history,
    delete_prompt,
    load_prompt_history,
    record_prompt,
    save_prompt_response,
)


def test_prompt_history_saves_response_and_supports_deletion(tmp_path):
    history_path = tmp_path / "free-chat-history.json"

    record = record_prompt("Explain the Pythagorean theorem.", history_path)
    assert load_prompt_history(history_path).prompts == (record,)

    updated = save_prompt_response(
        record.prompt_id,
        "In a right triangle, a² + b² = c².",
        history_path,
    )
    assert updated.prompts[0].response == "In a right triangle, a² + b² = c²."

    deleted = delete_prompt(record.prompt_id, history_path)
    assert deleted.prompts == ()
    assert load_prompt_history(history_path).prompts == ()


def test_prompt_history_preserves_unicode_and_clears_all_records(tmp_path):
    history_path = tmp_path / "free-chat-history.json"
    record_prompt("Co oznacza pojęcie «wolność»?", history_path)
    record_prompt("Explain the term ‘liberty’.", history_path)

    loaded = load_prompt_history(history_path)
    assert [record.prompt for record in loaded.prompts] == [
        "Co oznacza pojęcie «wolność»?",
        "Explain the term ‘liberty’.",
    ]
    assert json.loads(history_path.read_text(encoding="utf-8"))["prompts"]

    assert clear_prompt_history(history_path).prompts == ()
