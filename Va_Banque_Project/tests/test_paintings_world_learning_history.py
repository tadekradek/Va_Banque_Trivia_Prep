from features.paintings_world.learning_history import (
    advance_learning_session,
    delete_learning_session,
    load_learning_history,
    start_learning_session,
)


def test_learn_session_saves_category_progress_and_can_be_deleted(tmp_path) -> None:
    history_path = tmp_path / "learn-history.json"

    started = start_learning_session(
        "Renaissance",
        ("painting-a", "painting-b", "painting-c"),
        history_path,
    )
    session_id = started.active_session_id
    assert session_id is not None
    assert len(started.sessions[0].viewed_painting_ids) == 1

    advanced = advance_learning_session(session_id, history_path)
    session = advanced.sessions[0]
    assert session.category == "Renaissance"
    assert len(session.viewed_painting_ids) == 2
    assert len(set(session.viewed_painting_ids)) == 2

    deleted = delete_learning_session(session_id, history_path)
    assert deleted.sessions == ()
    assert deleted.active_session_id is None
    assert load_learning_history(history_path).sessions == ()
