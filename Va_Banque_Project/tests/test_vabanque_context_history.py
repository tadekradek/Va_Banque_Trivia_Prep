import pytest

from features.vabanque_engine.context_history import (
    add_model_context_version,
    load_model_context_history,
)


def test_model_context_history_appends_distinct_versions(tmp_path):
    history_path = tmp_path / "model-context-versions.json"

    first, first_created = add_model_context_version(
        "Original context",
        history_path,
    )
    duplicate, duplicate_created = add_model_context_version(
        "Original context",
        history_path,
    )
    second, second_created = add_model_context_version(
        "Updated context",
        history_path,
    )

    assert first.version == 1
    assert first_created
    assert duplicate == first
    assert not duplicate_created
    assert second.version == 2
    assert second_created
    assert [
        version.content
        for version in load_model_context_history(history_path).versions
    ] == ["Original context", "Updated context"]


def test_model_context_history_keeps_old_version_when_context_is_cleared(
    tmp_path,
):
    history_path = tmp_path / "model-context-versions.json"

    add_model_context_version("Recoverable context", history_path)
    cleared_version, was_created = add_model_context_version("", history_path)

    history = load_model_context_history(history_path)
    assert was_created
    assert cleared_version.content == ""
    assert [version.content for version in history.versions] == [
        "Recoverable context",
        "",
    ]


def test_model_context_history_reports_corrupt_json(tmp_path):
    history_path = tmp_path / "model-context-versions.json"
    history_path.write_text("{", encoding="utf-8")

    with pytest.raises(ValueError, match="invalid JSON"):
        load_model_context_history(history_path)
