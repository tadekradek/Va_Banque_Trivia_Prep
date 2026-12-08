from features.paintings_world.history import (
    advance_quiz,
    load_quiz_history,
    start_quiz,
)


def test_each_started_quiz_has_its_own_display_history(tmp_path) -> None:
    history_path = tmp_path / "quizzes.json"
    painting_ids = ("painting-a", "painting-b")

    first_history = start_quiz(painting_ids, history_path)
    first_quiz_id = first_history.active_quiz_id
    assert first_quiz_id is not None
    first_history = advance_quiz(
        painting_ids,
        quiz_id=first_quiz_id,
        path=history_path,
    )

    second_history = start_quiz(painting_ids, history_path)
    second_quiz_id = second_history.active_quiz_id
    assert second_quiz_id is not None
    assert second_quiz_id != first_quiz_id

    saved_history = load_quiz_history(history_path)
    assert len(saved_history.quizzes) == 2
    assert saved_history.quizzes[0].quiz_id == first_quiz_id
    assert len(saved_history.quizzes[0].painting_ids) == 2
    assert saved_history.quizzes[1].quiz_id == second_quiz_id
    assert len(saved_history.quizzes[1].painting_ids) == 1
