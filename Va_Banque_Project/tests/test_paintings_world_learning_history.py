from features.paintings_world.learning_history import (
    advance_learning_session,
    delete_learning_session,
    finish_learning_session,
    load_learning_history,
    start_learning_session,
)


def test_learn_session_saves_category_progress_and_can_be_deleted(tmp_path) -> None:
    history_path = tmp_path / "learn-history.json"
    artists = {
        "painting-a": "Artist A",
        "painting-b": "Artist A",
        "painting-c": "Artist B",
    }

    started = start_learning_session(
        "Renaissance",
        ("painting-a", "painting-b", "painting-c"),
        history_path,
        artist_by_id=artists,
    )
    session_id = started.active_session_id
    assert session_id is not None
    assert len(started.sessions[0].viewed_painting_ids) == 1
    order = started.sessions[0].painting_order
    assert all(
        artists[order[index - 1]] != artists[order[index]]
        for index in range(1, len(order))
    )

    advanced = advance_learning_session(session_id, history_path)
    session = advanced.sessions[0]
    assert session.category == "Renaissance"
    assert len(session.viewed_painting_ids) == 2
    assert len(set(session.viewed_painting_ids)) == 2

    deleted = delete_learning_session(session_id, history_path)
    assert deleted.sessions == ()
    assert deleted.active_session_id is None
    assert load_learning_history(history_path).sessions == ()


def test_finishing_learn_session_keeps_history_and_clears_active_session(
    tmp_path,
) -> None:
    history_path = tmp_path / "learn-history.json"
    started = start_learning_session(
        "Renaissance",
        ("painting-a", "painting-b"),
        history_path,
    )
    session_id = started.active_session_id
    assert session_id is not None

    finished = finish_learning_session(session_id, history_path)

    assert finished.active_session_id is None
    assert len(finished.sessions) == 1
    assert finished.sessions[0].session_id == session_id
