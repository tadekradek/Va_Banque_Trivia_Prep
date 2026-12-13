from features.paintings_world.history import (
    QuizItemResult,
    advance_quiz,
    finish_quiz,
    load_quiz_history,
    quiz_statistics,
    record_quiz_item_result,
    start_quiz,
)


def test_finishing_quiz_clears_active_id_without_deleting_history(tmp_path) -> None:
    history_path = tmp_path / "quizzes.json"
    started = start_quiz(("painting-a", "painting-b"), history_path)
    quiz_id = started.active_quiz_id
    assert quiz_id is not None

    finished = finish_quiz(quiz_id, history_path)

    assert finished.active_quiz_id is None
    assert len(finished.quizzes) == 1
    assert finished.quizzes[0].quiz_id == quiz_id
    assert load_quiz_history(history_path).active_quiz_id is None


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


def test_quiz_performance_is_saved_and_aggregated(tmp_path) -> None:
    history_path = tmp_path / "quizzes.json"
    painting_ids = ("painting-a", "painting-b", "painting-c", "painting-d")
    started = start_quiz(
        painting_ids,
        history_path,
        categories=("Renaissance",),
        artist_by_id={
            "painting-a": "Artist A",
            "painting-b": "Artist A",
            "painting-c": "Artist B",
            "painting-d": "Artist B",
        },
    )
    quiz_id = started.active_quiz_id
    assert quiz_id is not None
    assert started.quizzes[0].total_available_items == 4
    assert all(
        started.quizzes[0].painting_order[index - 1]
        != started.quizzes[0].painting_order[index]
        for index in range(1, len(painting_ids))
    )
    for _ in range(3):
        started = advance_quiz(
            painting_ids,
            quiz_id=quiz_id,
            path=history_path,
            artist_by_id={
                "painting-a": "Artist A",
                "painting-b": "Artist A",
                "painting-c": "Artist B",
                "painting-d": "Artist B",
            },
        )

    record_quiz_item_result(
        quiz_id,
        0,
        title_solved=True,
        artist_solved=True,
        polish_title="Title A",
        artist_name="Artist A",
        path=history_path,
    )
    record_quiz_item_result(
        quiz_id,
        1,
        title_solved=False,
        artist_solved=False,
        title_had_incorrect_answer=True,
        polish_title="Title B",
        artist_name="Artist B",
        path=history_path,
    )
    record_quiz_item_result(
        quiz_id,
        1,
        title_solved=True,
        artist_solved=True,
        polish_title="Title B",
        artist_name="Artist B",
        path=history_path,
    )
    record_quiz_item_result(
        quiz_id,
        2,
        title_solved=False,
        artist_solved=False,
        revealed=True,
        polish_title="Title C",
        artist_name="Artist C",
        path=history_path,
    )
    record_quiz_item_result(
        quiz_id,
        3,
        title_solved=True,
        artist_solved=False,
        revealed=True,
        polish_title="Title D",
        artist_name="Artist D",
        path=history_path,
    )

    quiz = load_quiz_history(history_path).quizzes[0]
    assert quiz.categories == ("Renaissance",)
    assert quiz.results[0] == QuizItemResult(
        title_solved=True,
        artist_solved=True,
        polish_title="Title A",
        artist_name="Artist A",
    )
    statistics = quiz_statistics(quiz)
    assert statistics.title.knew_first_attempt == 2
    assert statistics.title.first_attempt_items == ("Title A", "Title D")
    assert statistics.title.revealed == 1
    assert statistics.title.eventually_identified == 1
    assert statistics.author.knew_first_attempt == 2
    assert statistics.author.first_attempt_items == ("Artist A", "Artist B")
    assert statistics.author.revealed == 2
    assert statistics.author.eventually_identified == 0
    assert statistics.revealed == 2
    assert statistics.did_not_know_at_all == 1
    assert statistics.total_available_items == 4


def test_legacy_quiz_history_loads_without_performance_results(tmp_path) -> None:
    history_path = tmp_path / "legacy-quizzes.json"
    history_path.write_text(
        (
            '{"quizzes":[{"quiz_id":"old","started_at":"2026-01-01T00:00:00+00:00",'
            '"painting_ids":["painting-a","painting-b"]}],"active_quiz_id":"old"}'
        ),
        encoding="utf-8",
    )

    quiz = load_quiz_history(history_path).quizzes[0]

    assert quiz.results == (None, None)
    assert quiz_statistics(quiz).tracked == 0
