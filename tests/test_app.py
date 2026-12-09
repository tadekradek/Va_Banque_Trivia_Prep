import csv
import os
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

from httpx2 import Request
from openai import APIError
from openai.resources.responses import Responses
from streamlit.testing.v1 import AppTest

from services.conversation_storage import (
    append_generated_response,
    load_saved_conversations,
    save_conversation,
)
from repositories.dictionary import CSV_COLUMNS, DictionaryDatabase


PROJECT_DIR = Path(__file__).resolve().parent.parent
APP_PATH = PROJECT_DIR / "app.py"
CHAT_1_PROMPT_TEMPLATE = (PROJECT_DIR / "chat_1_instructions.txt").read_text(
    encoding="utf-8"
).strip()
INSTRUCTION_TEMPLATE = (PROJECT_DIR / "free_talk_instructions.txt").read_text(
    encoding="utf-8"
).strip()


def switch_to_page(app, page_name):
    page_paths = {
        "Learning": "pages/learning.py",
        "Words Only": "pages/words_only.py",
        "Free Talk": "pages/free_talk.py",
    }
    return app.switch_page(page_paths[page_name]).run()


def expected_prompt(mode, level, category):
    prompt = CHAT_1_PROMPT_TEMPLATE
    if mode == "Niemiecki -> Polski":
        prompt = prompt.replace(
            "po polsku do przetłumaczenia na niemiecki",
            "po niemiecku do przetłumaczenia na polski",
        )
    return prompt.replace("{level}", level).replace("{category}", category)


def make_words_only_database(directory):
    audio_path = directory / "notfall.mp3"
    audio_path.write_bytes(b"mp3 data")
    second_audio_path = directory / "katastrophe.mp3"
    second_audio_path.write_bytes(b"mp3 data")
    rows = [
        {
            "ID": "A2_wojny_1",
            "Level": "A2",
            "Category": "Wojny i katastrofy",
            "Number": "1",
            "GermanText": "der Notfall",
            "AudioPath": str(audio_path),
            "PolishText": "nagły wypadek; sytuacja awaryjna",
            "SpeechPart": "Nomen",
        },
        {
            "ID": "A2_wojny_2",
            "Level": "A2",
            "Category": "Wojny i katastrofy",
            "Number": "2",
            "GermanText": "die Katastrophe",
            "AudioPath": str(second_audio_path),
            "PolishText": "katastrofa",
            "SpeechPart": "Nomen",
        },
        {
            "ID": "A2_charakter_1",
            "Level": "A2",
            "Category": "Charakter",
            "Number": "1",
            "GermanText": "mutig",
            "AudioPath": "",
            "PolishText": "odważny",
            "SpeechPart": "Adjektiv",
        },
    ]
    csv_path = directory / "words_only_dictionary.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as destination:
        writer = csv.DictWriter(destination, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return DictionaryDatabase(csv_path, directory / "words_only.sqlite3")


class LanguageLearningAppTests(unittest.TestCase):
    def test_chat_2_conversations_are_saved_automatically(self):
        app = AppTest.from_file(APP_PATH)

        def load_test_conversations(path):
            self.assertEqual(path.name, "saved_conversations.txt")
            return load_saved_conversations(saved_file)

        def save_test_conversation(path, conversation):
            self.assertEqual(path.name, "saved_conversations.txt")
            return save_conversation(saved_file, conversation)

        with tempfile.TemporaryDirectory() as directory:
            saved_file = Path(directory) / "saved_conversations.txt"
            with (
                patch(
                    "features.free_talk.ui.load_saved_conversations",
                    side_effect=load_test_conversations,
                ),
                patch(
                    "features.free_talk.ui.save_conversation",
                    side_effect=save_test_conversation,
                ),
                patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}),
                patch.object(
                    Responses,
                    "create",
                    return_value=SimpleNamespace(
                        output_text="Ich fahre heute zur Arbeit.",
                        usage=SimpleNamespace(input_tokens=12, output_tokens=8),
                    ),
                ) as create,
            ):
                app.run()
                app = switch_to_page(app, "Free Talk")
                app.session_state["free_talk_messages"] = [
                    {"role": "assistant", "content": "Ich fahre heute zur Arbeit."}
                ]
                app.run()
                next(
                    widget for widget in app.text_area if widget.label == "Translation"
                ).set_value("Dziś jadę do pracy.").run()
                next(
                    button for button in app.button if button.label == "Translate"
                ).click().run()

                conversations = load_saved_conversations(saved_file)
                self.assertEqual(len(conversations), 1)
                self.assertEqual(conversations[0]["request"], "Dziś jadę do pracy.")
                self.assertEqual(
                    conversations[0]["response"],
                    "Ich fahre heute zur Arbeit.",
                )
                self.assertEqual(conversations[0]["model"], "gpt-6-luna")
                self.assertEqual(
                    [
                        widget.label
                        for widget in app.selectbox
                        if widget.label == "Saved conversations"
                    ],
                    ["Saved conversations"],
                )
                self.assertEqual(create.call_args.kwargs["model"], "gpt-6-luna")
                self.assertEqual(create.call_args.kwargs["reasoning"], {"effort": "low"})
                self.assertEqual(create.call_args.kwargs["text"], {"verbosity": "low"})

        self.assertFalse(app.exception)

    def test_german_default_and_single_click_navigation(self):
        app = AppTest.from_file(APP_PATH)
        app.session_state["learning_language"] = "Spanish"
        app.run()

        self.assertEqual(
            next(box for box in app.selectbox if box.label == "Learning language").value,
            "German",
        )
        app = switch_to_page(app, "Free Talk")
        self.assertEqual(app.title[0].value, "Free Talk")
        self.assertEqual(app.session_state["active_functionality"], "Free Talk")

    def test_all_functionality_pages_are_navigable(self):
        app = AppTest.from_file(APP_PATH).run()
        self.assertEqual(app.session_state["active_functionality"], "Learning")
        pages = (
            ("Learning", "pages/learning.py"),
            ("Words Only", "pages/words_only.py"),
            ("Free Talk", "pages/free_talk.py"),
        )

        for title, path in pages:
            app = app.switch_page(path).run()
            self.assertFalse(app.exception)
            self.assertEqual(app.title[0].value, title)
            self.assertEqual(app.session_state["active_functionality"], title)

    def test_words_only_category_order_and_translation_direction(self):
        with tempfile.TemporaryDirectory() as directory:
            database = make_words_only_database(Path(directory))
            with patch("repositories.dictionary.get_dictionary_database", return_value=database):
                app = AppTest.from_file(APP_PATH).run()
                app = switch_to_page(app, "Words Only")
                category_box = next(
                    widget for widget in app.selectbox if widget.label == "Category"
                )
                self.assertEqual(
                    category_box.options,
                    ["Charakter", "Wojny i katastrofy"],
                )
                category_box.select("Wojny i katastrofy").run()

                self.assertFalse(
                    any(
                        item.label == "Example sentence instructions"
                        for item in app.text_area
                    )
                )
                self.assertFalse(
                    any(
                        entry.polish_text in item.value
                        for item in app.markdown
                        for entry in database.get_entries_by_category(
                            "Wojny i katastrofy",
                            "A2",
                        )
                    )
                )
                next(
                    button
                    for button in app.button
                    if button.label == "Start quiz"
                ).click().run()

                deck = app.session_state["words_only_deck"]
                self.assertEqual(len(deck), 2)
                self.assertEqual(len(set(deck)), 2)
                self.assertTrue(
                    any(
                        widget.label == "Your translation"
                        for widget in app.text_input
                    )
                )
                current_entry = next(
                    entry
                    for entry in database.get_entries_by_category(
                        "Wojny i katastrofy",
                        "A2",
                    )
                    if entry.id == deck[0]
                )
                selected_polish = app.session_state["words_only_polish_variants"][
                    current_entry.id
                ]
                self.assertIn(
                    selected_polish,
                    current_entry.polish_text.split("; "),
                )
                self.assertTrue(
                    any(
                        selected_polish in item.value
                        for item in app.markdown
                    )
                )
                if ";" in current_entry.polish_text:
                    self.assertFalse(
                        any(
                            current_entry.polish_text in item.value
                            for item in app.markdown
                        )
                    )
                self.assertTrue(
                    any("1 out of 2 available" in item.value for item in app.caption)
                )

                next(
                    button
                    for button in app.button
                    if button.label == "German → Polish"
                ).click().run()
                self.assertFalse(
                    any(
                        current_entry.german_text in item.value
                        for item in app.markdown
                    )
                )
                next(
                    button
                    for button in app.button
                    if button.label == "Start quiz"
                ).click().run()
                current_entry = next(
                    entry
                    for entry in database.get_entries_by_category(
                        "Wojny i katastrofy",
                        "A2",
                    )
                    if entry.id == app.session_state["words_only_deck"][0]
                )
                self.assertTrue(
                    any(
                        current_entry.german_text in item.value
                        for item in app.markdown
                    )
                )

    def test_words_only_round_records_stats_audio_and_example_sentence(self):
        with tempfile.TemporaryDirectory() as directory:
            database = make_words_only_database(Path(directory))
            saved_sentences_file = Path(directory) / "generated_sentences.txt"

            def save_example_response(path, response):
                self.assertEqual(path.name, "saved_example_sentences.txt")
                append_generated_response(saved_sentences_file, response)

            with (
                patch("repositories.dictionary.get_dictionary_database", return_value=database),
                patch(
                    "features.words_only.ui.append_generated_response",
                    side_effect=save_example_response,
                ),
                patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}),
                patch.object(
                    Responses,
                    "create",
                    return_value=SimpleNamespace(
                        output_text=(
                            "Deutsch: Im Notfall rufen wir die Feuerwehr.\n"
                            "Polski: W nagłym wypadku dzwonimy po straż pożarną."
                        ),
                        usage=SimpleNamespace(input_tokens=20, output_tokens=15),
                    ),
                ) as create,
            ):
                app = AppTest.from_file(APP_PATH).run()
                app = switch_to_page(app, "Words Only")
                next(
                    widget
                    for widget in app.selectbox
                    if widget.label == "Category"
                ).select("Wojny i katastrofy").run()
                next(
                    button
                    for button in app.button
                    if button.label == "Start quiz"
                ).click().run()
                self.assertFalse(
                    any(button.label == "Play audio" for button in app.button)
                )
                self.assertFalse(
                    any(
                        widget.label == "Example sentence instructions"
                        for widget in app.text_area
                    )
                )
                next(
                    button
                    for button in app.button
                    if button.key == "words_only_toggle_example_instructions"
                ).click().run()
                instructions_box = next(
                    widget
                    for widget in app.text_area
                    if widget.label == "Example sentence instructions"
                )
                instructions_box.set_value("Temporary instructions").run()
                next(
                    button
                    for button in app.button
                    if button.label == "Restore default"
                ).click().run()
                self.assertIn(
                    "{german_word}",
                    next(
                        widget
                        for widget in app.text_area
                        if widget.label == "Example sentence instructions"
                    ).value,
                )
                next(
                    button
                    for button in app.button
                    if button.key == "words_only_toggle_example_instructions"
                ).click().run()
                self.assertFalse(
                    any(
                        widget.label == "Example sentence instructions"
                        for widget in app.text_area
                    )
                )

                deck = app.session_state["words_only_deck"]
                entries = {
                    entry.id: entry
                    for entry in database.get_entries_by_category(
                        "Wojny i katastrofy",
                        "A2",
                    )
                }
                seen_entries = []
                for entry_id in deck:
                    entry = entries[entry_id]
                    seen_entries.append(entry_id)
                    app.session_state["words_only_answer"] = entry.german_text
                    next(
                        button
                        for button in app.form_submit_button
                        if button.key == "words_only_check_translation"
                    ).click().run()
                    self.assertEqual(
                        database.get_word_practice_statistics([entry.id])[entry.id][
                            "correct"
                        ],
                        1,
                    )
                    self.assertTrue(
                        any("Correct!" in item.value for item in app.markdown)
                    )
                    audio_buttons = [
                        button
                        for button in app.button
                        if button.key == f"words_only_audio_{entry.id}"
                    ]
                    self.assertEqual(len(audio_buttons), 1)
                    self.assertEqual(audio_buttons[0].label, "Play audio")
                    if entry.id == "A2_wojny_1":
                        audio_buttons[0].click().run()
                        self.assertEqual(
                            app.session_state["words_only_audio_path"],
                            entry.audio_path,
                        )
                        next(
                            button
                            for button in app.button
                            if button.label == "Generate example sentence"
                        ).click().run()
                        self.assertTrue(
                            any(
                                "Im Notfall rufen wir die Feuerwehr."
                                in item.value
                                for item in app.markdown
                            )
                        )
                        self.assertEqual(
                            create.call_args.kwargs["model"],
                            "gpt-6-luna",
                        )
                        self.assertEqual(
                            create.call_args.kwargs["reasoning"],
                            {"effort": "low"},
                        )
                        self.assertEqual(
                            create.call_args.kwargs["text"],
                            {"verbosity": "low"},
                        )
                        self.assertIn(
                            entry.german_text,
                            create.call_args.kwargs["instructions"],
                        )
                        for level in ("A1", "A2", "B1", "B2", "C1", "C2"):
                            self.assertIn(level, create.call_args.kwargs["instructions"])
                        self.assertIn(
                            app.session_state["words_only_polish_variants"][entry.id],
                            create.call_args.kwargs["instructions"],
                        )
                        self.assertEqual(
                            saved_sentences_file.read_text(encoding="utf-8"),
                            create.return_value.output_text + "\n",
                        )

                    next(
                        button
                        for button in app.button
                        if button.label == "Next word →"
                    ).click().run()

                self.assertEqual(seen_entries, deck)
                self.assertTrue(
                    any(item.value == "Round summary" for item in app.subheader)
                )
                self.assertEqual(
                    database.get_practice_round_statistics(
                        app.session_state["words_only_round_id"]
                    ),
                    {
                        "attempts": 2,
                        "words_attempted": 2,
                        "correct": 2,
                        "incorrect": 0,
                        "typos": 0,
                    },
                )

        self.assertFalse(app.exception)

    def test_important_word_is_added_once_and_listed_with_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            database = make_words_only_database(Path(directory))
            with patch("repositories.dictionary.get_dictionary_database", return_value=database):
                app = AppTest.from_file(APP_PATH).run()
                app = switch_to_page(app, "Words Only")
                next(
                    widget
                    for widget in app.selectbox
                    if widget.label == "Category"
                ).select("Wojny i katastrofy").run()
                next(
                    button
                    for button in app.button
                    if button.label == "Start quiz"
                ).click().run()
                entry = next(
                    entry
                    for entry in database.get_entries_by_category(
                        "Wojny i katastrofy",
                        "A2",
                    )
                    if entry.id == app.session_state["words_only_deck"][0]
                )
                app.session_state["words_only_answer"] = entry.german_text
                next(
                    button
                    for button in app.form_submit_button
                    if button.key == "words_only_check_translation"
                ).click().run()

                next(
                    button
                    for button in app.button
                    if button.key == f"words_only_add_important_{entry.id}"
                ).click().run()
                self.assertTrue(
                    any(item.value == "Added to important words" for item in app.info)
                )
                next(
                    button
                    for button in app.button
                    if button.key == f"words_only_add_important_{entry.id}"
                ).click().run()
                self.assertTrue(
                    any(
                        item.value == "Already marked as important"
                        for item in app.info
                    )
                )
                self.assertEqual(
                    [item.id for item in database.get_important_words()],
                    [entry.id],
                )
                other_entry = next(
                    candidate
                    for candidate in database.get_entries_by_category(
                        "Wojny i katastrofy",
                        "A2",
                    )
                    if candidate.id != entry.id
                )
                database.add_important_word(
                    other_entry.id,
                    "2026-12-06T12:00:00+00:00",
                )
                if entry.id != "A2_wojny_1":
                    database.add_important_word(
                        "A2_wojny_1",
                        "2026-12-06T12:01:00+00:00",
                    )
                app.run()
                important_tab = next(
                    tab for tab in app.tabs if tab.label == "Important words"
                )
                audio_button = next(
                    button
                    for button in important_tab.button
                    if button.key == f"important_word_audio_{entry.id}"
                )
                audio_button.click().run()
                self.assertEqual(
                    app.session_state["important_words_audio_path"],
                    entry.audio_path,
                )
                other_tab = next(
                    tab for tab in app.tabs if tab.label == "Important words"
                )
                other_audio_button = next(
                    button
                    for button in other_tab.button
                    if button.key == f"important_word_audio_{other_entry.id}"
                )
                other_audio_button.click().run()
                self.assertEqual(
                    app.session_state["important_words_audio_path"],
                    other_entry.audio_path,
                )
                self.assertEqual(
                    app.session_state["important_words_audio_button_key"],
                    f"important_word_audio_{other_entry.id}",
                )
                important_tab = next(
                    tab for tab in app.tabs if tab.label == "Important words"
                )
                self.assertEqual(
                    [item.value for item in important_tab.subheader],
                    [entry.category],
                )
                next(
                    button
                    for button in important_tab.button
                    if button.key == f"important_word_remove_{entry.id}"
                ).click().run()
                next(
                    button
                    for button in app.button
                    if button.key == f"important_word_remove_{other_entry.id}"
                ).click().run()
                self.assertEqual(database.get_important_words(), [])

        self.assertFalse(app.exception)

    def test_i_dont_know_saves_word_without_revealing_answer_or_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            database = make_words_only_database(Path(directory))
            with patch("repositories.dictionary.get_dictionary_database", return_value=database):
                app = AppTest.from_file(APP_PATH).run()
                app = switch_to_page(app, "Words Only")
                next(
                    widget
                    for widget in app.selectbox
                    if widget.label == "Category"
                ).select("Wojny i katastrofy").run()
                next(
                    button
                    for button in app.button
                    if button.label == "Start quiz"
                ).click().run()
                entry = next(
                    entry
                    for entry in database.get_entries_by_category(
                        "Wojny i katastrofy",
                        "A2",
                    )
                    if entry.id == app.session_state["words_only_deck"][0]
                )
                self.assertTrue(
                    any(
                        button.key == f"words_only_unknown_{entry.id}"
                        for button in app.button
                    )
                )
                self.assertFalse(
                    any("All-time for this word:" in item.value for item in app.caption)
                )
                next(
                    button
                    for button in app.button
                    if button.key == f"words_only_unknown_{entry.id}"
                ).click().run()

                self.assertTrue(
                    any("Incorrect!" in item.value for item in app.markdown)
                )
                self.assertFalse(
                    any(entry.german_text in item.value for item in app.markdown)
                )
                self.assertFalse(
                    any(button.label == "Play audio" for button in app.button)
                )
                self.assertIsNone(app.session_state["words_only_audio_path"])
                self.assertEqual(
                    [item.id for item in database.get_unknown_words()],
                    [entry.id],
                )
                self.assertEqual(
                    database.get_word_practice_statistics([entry.id])[entry.id],
                    {
                        "attempts": 1,
                        "correct": 0,
                        "incorrect": 1,
                        "typos": 0,
                    },
                )
                self.assertTrue(
                    any("All-time for this word:" in item.value for item in app.caption)
                )
                unknown_tab = next(
                    tab
                    for tab in app.tabs
                    if tab.label == "Words I didn't know"
                )
                self.assertTrue(
                    any(item.value == entry.category for item in unknown_tab.subheader)
                )
                next(
                    button
                    for button in unknown_tab.button
                    if button.key == f"unknown_word_remove_{entry.id}"
                ).click().run()
                self.assertEqual(database.get_unknown_words(), [])

        self.assertFalse(app.exception)

    def test_empty_translation_can_be_checked(self):
        with tempfile.TemporaryDirectory() as directory:
            database = make_words_only_database(Path(directory))
            with patch("repositories.dictionary.get_dictionary_database", return_value=database):
                app = AppTest.from_file(APP_PATH).run()
                app = switch_to_page(app, "Words Only")
                next(
                    widget
                    for widget in app.selectbox
                    if widget.label == "Category"
                ).select("Wojny i katastrofy").run()
                next(
                    button
                    for button in app.button
                    if button.label == "Start quiz"
                ).click().run()
                entry = next(
                    entry
                    for entry in database.get_entries_by_category(
                        "Wojny i katastrofy",
                        "A2",
                    )
                    if entry.id == app.session_state["words_only_deck"][0]
                )
                app.session_state["words_only_answer"] = ""
                next(
                    button
                    for button in app.form_submit_button
                    if button.key == "words_only_check_translation"
                ).click().run()

                self.assertEqual(
                    database.get_word_practice_statistics([entry.id])[entry.id],
                    {
                        "attempts": 1,
                        "correct": 0,
                        "incorrect": 1,
                        "typos": 0,
                    },
                )
                self.assertTrue(
                    any("Incorrect!" in item.value for item in app.markdown)
                )
                self.assertFalse(
                    any(entry.german_text in item.value for item in app.markdown)
                )
                self.assertFalse(
                    any(button.label == "Play audio" for button in app.button)
                )

        self.assertFalse(app.exception)

    def test_typo_shows_audio_button_with_english_feedback(self):
        with tempfile.TemporaryDirectory() as directory:
            database = make_words_only_database(Path(directory))
            with patch("repositories.dictionary.get_dictionary_database", return_value=database):
                app = AppTest.from_file(APP_PATH).run()
                app = switch_to_page(app, "Words Only")
                next(
                    widget
                    for widget in app.selectbox
                    if widget.label == "Category"
                ).select("Wojny i katastrofy").run()
                next(
                    button
                    for button in app.button
                    if button.label == "Start quiz"
                ).click().run()
                entry = next(
                    entry
                    for entry in database.get_entries_by_category(
                        "Wojny i katastrofy",
                        "A2",
                    )
                    if entry.id == app.session_state["words_only_deck"][0]
                )
                app.session_state["words_only_answer"] = entry.german_text[:-1]
                next(
                    button
                    for button in app.form_submit_button
                    if button.key == "words_only_check_translation"
                ).click().run()

                self.assertTrue(
                    any("Typo!" in item.value for item in app.markdown)
                )
                self.assertTrue(
                    any(
                        "there is a typo in the word" in item.value
                        for item in app.markdown
                    )
                )
                self.assertTrue(
                    any(
                        button.key == f"words_only_audio_{entry.id}"
                        and button.label == "Play audio"
                        for button in app.button
                    )
                )
                self.assertFalse(
                    any(entry.german_text in item.value for item in app.markdown)
                )

        self.assertFalse(app.exception)

    def test_wrong_article_and_typo_has_feedback_without_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            database = make_words_only_database(Path(directory))
            with patch("repositories.dictionary.get_dictionary_database", return_value=database):
                app = AppTest.from_file(APP_PATH).run()
                app = switch_to_page(app, "Words Only")
                next(
                    widget
                    for widget in app.selectbox
                    if widget.label == "Category"
                ).select("Wojny i katastrofy").run()
                next(
                    button
                    for button in app.button
                    if button.label == "Start quiz"
                ).click().run()
                entry = next(
                    entry
                    for entry in database.get_entries_by_category(
                        "Wojny i katastrofy",
                        "A2",
                    )
                    if entry.id == app.session_state["words_only_deck"][0]
                )
                expected_article, word = entry.german_text.split(" ", 1)
                wrong_article = {"der": "die", "die": "der", "das": "der"}[
                    expected_article
                ]
                app.session_state["words_only_answer"] = (
                    f"{wrong_article} {word[:-1]}"
                )
                next(
                    button
                    for button in app.form_submit_button
                    if button.key == "words_only_check_translation"
                ).click().run()

                self.assertTrue(
                    any("Incorrect!" in item.value for item in app.markdown)
                )
                self.assertTrue(
                    any(
                        "Incorrect article and a typo in the word."
                        in item.value
                        for item in app.markdown
                    )
                )
                self.assertFalse(
                    any(button.label == "Play audio" for button in app.button)
                )
                self.assertFalse(
                    any(entry.german_text in item.value for item in app.markdown)
                )

        self.assertFalse(app.exception)

    def test_level_and_category_selections_update_instructions(self):
        app = AppTest.from_file(str(APP_PATH)).run()
        app = switch_to_page(app, "Free Talk")

        categories = app.session_state["free_talk_categories"]
        selected_category = app.session_state["free_talk_category"]
        self.assertEqual(len(categories), 10)
        self.assertEqual(selected_category, categories[0])
        self.assertEqual(app.session_state["free_talk_level"], "A2")
        self.assertEqual(
            app.session_state["free_talk_prompt"],
            expected_prompt("Polski -> Niemiecki", "A2", selected_category),
        )

        next(button for button in app.button if button.label == "B1").click().run()
        selected_category = next(
            category
            for category in app.session_state["free_talk_categories"]
            if category != app.session_state["free_talk_category"]
        )
        next(
            button for button in app.button if button.label == selected_category
        ).click().run()
        self.assertEqual(app.session_state["free_talk_level"], "B1")
        self.assertEqual(app.session_state["free_talk_category"], selected_category)
        self.assertEqual(
            app.session_state["free_talk_prompt"],
            expected_prompt("Polski -> Niemiecki", "B1", selected_category),
        )

        previous_categories = set(app.session_state["free_talk_categories"])
        next(button for button in app.button if button.label == "Reroll").click().run()
        rerolled_categories = app.session_state["free_talk_categories"]
        self.assertEqual(len(rerolled_categories), 10)
        self.assertFalse(previous_categories.intersection(rerolled_categories))
        self.assertEqual(
            app.session_state["free_talk_category"],
            rerolled_categories[0],
        )
        self.assertEqual(
            app.session_state["free_talk_prompt"],
            expected_prompt("Polski -> Niemiecki", "B1", rerolled_categories[0]),
        )

    def test_model_selectors_only_allow_supported_models(self):
        app = AppTest.from_file(APP_PATH).switch_page("pages/free_talk.py")
        app.session_state["free_talk_model"] = "gpt-4.1"
        app.session_state["free_talk_translation_model"] = "gpt-4o-mini"
        app.run()

        supported_models = [
            "gpt-6-luna",
            "gpt-4o-mini",
            "gpt-5-mini",
            "gpt-5-nano",
            "gpt-5.1",
            "gpt-5.5",
        ]
        models = [widget for widget in app.selectbox if widget.label == "Model"]
        self.assertEqual(len(models), 2)
        self.assertTrue(all(widget.options == supported_models for widget in models))
        self.assertEqual(
            [widget.value for widget in models],
            ["gpt-6-luna", "gpt-6-luna"],
        )
        self.assertFalse(
            any(widget.label == "Custom model ID" for widget in app.text_input)
        )
        self.assertEqual(app.session_state["free_talk_model"], "gpt-6-luna")
        self.assertEqual(app.session_state["free_talk_translation_model"], "gpt-6-luna")

    def test_example_sentence_model_selectors_default_to_gpt_6_luna(self):
        for page, model_key in (
            ("pages/learning.py", "learning_example_model"),
            ("pages/words_only.py", "words_only_example_model"),
        ):
            with self.subTest(page=page):
                app = AppTest.from_file(APP_PATH).switch_page(page).run()
                self.assertEqual(app.session_state[model_key], "gpt-6-luna")
                if page == "pages/learning.py":
                    next(
                        button
                        for button in app.button
                        if button.label == "Start Lesson"
                    ).click().run()
                else:
                    next(
                        button
                        for button in app.button
                        if button.label == "Start quiz"
                    ).click().run()
                self.assertEqual(
                    [
                        widget.value
                        for widget in app.selectbox
                        if widget.label == "Reasoning effort"
                    ],
                    ["low"],
                )
                self.assertEqual(
                    [
                        widget.value
                        for widget in app.selectbox
                        if widget.label == "Text verbosity"
                    ],
                    ["low"],
                )

    def test_word_button_loads_audio_for_exact_inventory_match(self):
        app = AppTest.from_file(APP_PATH).run()
        app = switch_to_page(app, "Free Talk")
        app.session_state["free_talk_words_output"] = [
            "Apfel",
            "Zug",
            "not-in-this-inventory",
        ]

        with tempfile.TemporaryDirectory() as directory:
            apfel_path = Path(directory) / "apfel.mp3"
            apfel_path.write_bytes(b"mp3 data")
            entries = {
                "Apfel": SimpleNamespace(audio_path=str(apfel_path)),
                "Zug": SimpleNamespace(audio_path=str(Path(directory) / "zug.mp3")),
            }
            with patch.object(
                DictionaryDatabase,
                "find_exact_german_text",
                side_effect=entries.get,
            ):
                app.run()
                word_buttons = [
                    button
                    for button in app.button
                    if button.key and button.key.startswith("free_talk_word_")
                ]
                self.assertEqual([button.label for button in word_buttons], ["Apfel"])
                next(
                    button for button in app.button if button.label == "Apfel"
                ).click().run()

        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["free_talk_selected_word"], "Apfel")
        self.assertEqual(
            app.session_state["free_talk_audio_path"],
            str(apfel_path),
        )
        self.assertEqual(
            app.session_state["free_talk_audio_button_key"],
            "free_talk_word_0",
        )
        self.assertIsNone(app.session_state["free_talk_audio_status"])

    def test_unmatched_word_shows_inventory_message(self):
        app = AppTest.from_file(APP_PATH).run()
        app = switch_to_page(app, "Free Talk")
        app.session_state["free_talk_words_output"] = ["not-in-this-inventory"]
        app.run()

        self.assertFalse(
            any(button.label == "not-in-this-inventory" for button in app.button)
        )
        self.assertTrue(
            any(
                message.value == "The word not identified in the inventory"
                for message in app.info
            )
        )

    def test_free_talk_restores_context_and_shows_mocked_token_usage(self):
        app = AppTest.from_file(APP_PATH).run()
        app = switch_to_page(app, "Free Talk")
        level_button = next(button for button in app.button if button.label == "B2")
        level_button.click().run()
        selected_category = next(
            category
            for category in app.session_state["free_talk_categories"]
            if category != app.session_state["free_talk_category"]
        )
        next(
            button for button in app.button if button.label == selected_category
        ).click().run()
        selected_category = app.session_state["free_talk_category"]
        token_limits = [
            widget for widget in app.number_input if widget.label == "Maximum output tokens"
        ]
        self.assertEqual([widget.value for widget in token_limits], [500, 500])
        self.assertTrue(all(widget.proto.step == 100 for widget in token_limits))
        next(
            widget for widget in app.text_area if widget.label == "Additional instructions"
        ).set_value("Temporary instructions").run()
        next(
            button
            for button in app.button
            if button.label == "Restore default instructions"
        ).click().run()
        self.assertEqual(
            next(
                widget
                for widget in app.text_area
                if widget.label == "Additional instructions"
            ).value,
            INSTRUCTION_TEMPLATE,
        )

        response = SimpleNamespace(
            status="completed",
            incomplete_details=None,
            output_text="Hallo! Wie geht es dir?",
            usage=SimpleNamespace(
                input_tokens=12,
                output_tokens=7,
                output_tokens_details=SimpleNamespace(reasoning_tokens=3),
            ),
        )
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}),
            patch.object(Responses, "create", return_value=response) as create,
        ):
            app.session_state["free_talk_prompt"] = "Hallo"
            app.session_state["free_talk_messages"] = [
                {"role": "user", "content": "previous request"},
                {"role": "assistant", "content": "previous response"},
            ]
            app.run()
            next(button for button in app.button if button.label == "Generate sentence").click().run()

        self.assertFalse(app.exception)
        create.assert_called_once()
        self.assertEqual(create.call_args.kwargs["model"], "gpt-6-luna")
        self.assertEqual(create.call_args.kwargs["max_output_tokens"], 500)
        self.assertEqual(create.call_args.kwargs["reasoning"], {"effort": "low"})
        self.assertEqual(create.call_args.kwargs["text"], {"verbosity": "low"})
        self.assertEqual(create.call_args.kwargs["instructions"], INSTRUCTION_TEMPLATE)
        self.assertEqual(
            create.call_args.kwargs["input"][-1]["content"],
            app.session_state["free_talk_prompt"],
        )
        self.assertEqual(
            app.session_state["free_talk_prompt"],
            expected_prompt(
                "Polski -> Niemiecki",
                "B2",
                selected_category,
            ),
        )
        self.assertEqual(
            app.session_state["free_talk_messages"],
            [
                {
                    "role": "user",
                    "content": app.session_state["free_talk_prompt"],
                },
                {"role": "assistant", "content": "Hallo! Wie geht es dir?"},
            ],
        )
        self.assertEqual(
            app.session_state["free_talk_generation_usage"],
            {
                "status": "completed",
                "incomplete_reason": None,
                "reasoning_tokens": 3,
                "input_tokens": 12,
                "output_tokens": 7,
            },
        )
        self.assertTrue(any("12 input tokens" in caption.value for caption in app.caption))
        self.assertTrue(
            any("Response status: completed" in caption.value for caption in app.caption)
        )
        self.assertTrue(
            any("3 reasoning tokens" in caption.value for caption in app.caption)
        )
        self.assertTrue(
            any(message.value == "Hallo! Wie geht es dir?" for message in app.markdown)
        )

    def test_translation_review_and_words_output_buttons(self):
        app = AppTest.from_file(APP_PATH).run()
        app = switch_to_page(app, "Free Talk")
        selected_category = app.session_state["free_talk_category"]
        self.assertEqual(app.session_state["free_talk_translation_input"], "")
        initial_review = app.session_state["free_talk_translation_context"]
        self.assertIn("{first_chat_output}", initial_review)
        self.assertIn("{second_chatbot_input}", initial_review)
        self.assertIn("polskiego zdania", initial_review)

        self.assertEqual(
            app.session_state["free_talk_prompt"],
            expected_prompt("Polski -> Niemiecki", "A2", selected_category),
        )
        first_response = SimpleNamespace(
            status="completed",
            incomplete_details=None,
            output_text="Ich gehe heute in die Stadt.",
            usage=SimpleNamespace(
                input_tokens=10,
                output_tokens=8,
                output_tokens_details=SimpleNamespace(reasoning_tokens=2),
            ),
        )
        review_response = SimpleNamespace(
            status="incomplete",
            incomplete_details=SimpleNamespace(reason="max_output_tokens"),
            output_text=(
                "Poprawne tłumaczenie. Moja propozycja: Ich gehe heute in die Stadt.\n"
                'words_output = ["gehen", "die Stadt, Städte"]'
            ),
            usage=SimpleNamespace(
                input_tokens=20,
                output_tokens=12,
                output_tokens_details=SimpleNamespace(reasoning_tokens=9),
            ),
        )
        replacement_response = SimpleNamespace(
            status="completed",
            incomplete_details=None,
            output_text='Nowa analiza.\nwords_output = ["fahren"]',
            usage=SimpleNamespace(
                input_tokens=21,
                output_tokens=13,
                output_tokens_details=SimpleNamespace(reasoning_tokens=4),
            ),
        )
        failed_response = APIError(
            "Temporary model failure",
            request=Request("POST", "https://api.openai.com/v1/responses"),
            body=None,
        )
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}),
            patch("features.free_talk.ui.load_saved_conversations", return_value=[]),
            patch("features.free_talk.ui.save_conversation"),
            patch.object(
                Responses,
                "create",
                side_effect=[
                    first_response,
                    review_response,
                    replacement_response,
                    failed_response,
                ],
            ) as create,
        ):
            models = [widget for widget in app.selectbox if widget.label == "Model"]
            models[0].select("gpt-5.1").run()
            next(
                widget
                for widget in app.selectbox
                if widget.label == "Reasoning effort"
            ).select("high").run()
            next(
                widget
                for widget in app.selectbox
                if widget.label == "Text verbosity"
            ).select("medium").run()
            next(
                widget
                for widget in app.number_input
                if widget.label == "Maximum output tokens"
            ).set_value(700).run()
            next(button for button in app.button if button.label == "Generate sentence").click().run()
            selected_category = app.session_state["free_talk_category"]
            self.assertEqual(
                app.session_state["free_talk_prompt"],
                expected_prompt("Polski -> Niemiecki", "A2", selected_category),
            )
            self.assertEqual(app.session_state["free_talk_model"], "gpt-5.1")
            self.assertEqual(app.session_state["free_talk_max_output_tokens"], 700)
            self.assertEqual(app.session_state["free_talk_reasoning_effort"], "high")
            self.assertEqual(app.session_state["free_talk_verbosity"], "medium")
            models = [widget for widget in app.selectbox if widget.label == "Model"]
            models[1].select("gpt-5.5").run()
            reasoning_efforts = [
                widget
                for widget in app.selectbox
                if widget.label == "Reasoning effort"
            ]
            reasoning_efforts[1].select("medium").run()
            verbosities = [
                widget for widget in app.selectbox if widget.label == "Text verbosity"
            ]
            verbosities[1].select("high").run()
            next(
                widget
                for index, widget in enumerate(app.number_input)
                if widget.label == "Maximum output tokens" and index == 1
            ).set_value(900).run()

            next(widget for widget in app.text_area if widget.label == "Translation").set_value(
                "Dziś jadę do miasta."
            ).run()
            default_review = app.session_state["free_talk_translation_context"]
            self.assertIn("Ich gehe heute in die Stadt.", default_review)
            self.assertIn("Dziś jadę do miasta.", default_review)
            self.assertIn("polskiego zdania", default_review)
            next(button for button in app.button if button.label == "Niemiecki -> Polski").click().run()
            self.assertEqual(
                app.session_state["free_talk_prompt"],
                expected_prompt(
                    "Niemiecki -> Polski",
                    "A2",
                    selected_category,
                ),
            )
            updated_mode_review = app.session_state["free_talk_translation_context"]
            self.assertIn("niemieckiego zdania", updated_mode_review)
            self.assertIn("Ich gehe heute in die Stadt.", updated_mode_review)
            self.assertIn("Dziś jadę do miasta.", updated_mode_review)
            next(
                widget
                for widget in app.text_area
                if widget.label == "Additional instructions for translation check"
            ).set_value("Custom review instructions").run()
            next(
                button
                for button in app.button
                if button.label == "Restore default translation instructions"
            ).click().run()
            self.assertEqual(
                app.session_state["free_talk_translation_context"],
                updated_mode_review,
            )

            next(button for button in app.button if button.label == "Translate").click().run()
            next(
                widget for widget in app.text_area if widget.label == "Translation"
            ).set_value("Codziennie dojeżdżam pociągiem.").run()
            updated_review = app.session_state["free_talk_translation_context"]
            self.assertIn("Codziennie dojeżdżam pociągiem.", updated_review)
            self.assertIn("Ich gehe heute in die Stadt.", updated_review)
            self.assertTrue(
                any(
                    "Incomplete reason: max_output_tokens" in caption.value
                    for caption in app.caption
                )
            )
            self.assertTrue(
                any("9 reasoning tokens" in caption.value for caption in app.caption)
            )
            with patch.object(Path, "is_file", return_value=True):
                next(
                    button for button in app.button if button.label == "Translate"
                ).click().run()
            models = [widget for widget in app.selectbox if widget.label == "Model"]
            models[1].select("gpt-5-mini").run()
            self.assertFalse(app.exception)
            self.assertEqual(
                app.session_state["free_talk_translation_model"],
                "gpt-5-mini",
            )
            self.assertTrue(
                any(
                    "Nowa analiza." in message.value
                    for message in app.markdown
                )
            )
            next(
                widget for widget in app.text_area if widget.label == "Translation"
            ).set_value("Kolejna próba tłumaczenia.").run()
            next(button for button in app.button if button.label == "Translate").click().run()
            self.assertTrue(
                any(
                    "Nowa analiza." in message.value
                    for message in app.markdown
                )
            )
            self.assertTrue(
                any("OpenAI API request failed" in message.value for message in app.error)
            )

        self.assertFalse(app.exception)
        self.assertEqual(create.call_count, 4)
        self.assertEqual(create.call_args_list[0].kwargs["model"], "gpt-5.1")
        self.assertEqual(create.call_args_list[0].kwargs["max_output_tokens"], 700)
        self.assertEqual(
            create.call_args_list[0].kwargs["reasoning"],
            {"effort": "high"},
        )
        self.assertEqual(
            create.call_args_list[0].kwargs["text"],
            {"verbosity": "medium"},
        )
        self.assertEqual(create.call_args_list[1].kwargs["model"], "gpt-5.5")
        self.assertEqual(create.call_args_list[1].kwargs["max_output_tokens"], 900)
        self.assertEqual(
            create.call_args_list[1].kwargs["reasoning"],
            {"effort": "medium"},
        )
        self.assertEqual(
            create.call_args_list[1].kwargs["text"],
            {"verbosity": "high"},
        )
        self.assertEqual(
            create.call_args_list[1].kwargs["input"][-1]["content"],
            "Dziś jadę do miasta.",
        )
        self.assertEqual(
            create.call_args_list[2].kwargs["input"],
            [{"role": "user", "content": "Codziennie dojeżdżam pociągiem."}],
        )
        self.assertIn(
            "Ich gehe heute in die Stadt.",
            create.call_args_list[2].kwargs["instructions"],
        )
        german_to_polish_template = (
            (PROJECT_DIR / "niemiecki_na_polski.txt")
            .read_text(encoding="utf-8")
            .strip()
            .strip('"')
        )
        self.assertEqual(
            create.call_args_list[1].kwargs["instructions"],
            german_to_polish_template.replace(
                "{first_chat_output}",
                "Ich gehe heute in die Stadt.",
            ).replace("{second_chatbot_input}", "Dziś jadę do miasta."),
        )
        self.assertEqual(
            create.call_args_list[2].kwargs["instructions"],
            german_to_polish_template.replace(
                "{first_chat_output}",
                "Ich gehe heute in die Stadt.",
            ).replace(
                "{second_chatbot_input}",
                "Codziennie dojeżdżam pociągiem.",
            ),
        )
        self.assertEqual(
            app.session_state["free_talk_generation_usage"]["output_tokens"],
            8,
        )
        self.assertEqual(
            app.session_state["free_talk_review_usage"],
            {
                "status": "completed",
                "incomplete_reason": None,
                "reasoning_tokens": 4,
                "input_tokens": 21,
                "output_tokens": 13,
            },
        )
        self.assertTrue(any("10 input tokens" in caption.value for caption in app.caption))
        self.assertTrue(any("21 input tokens" in caption.value for caption in app.caption))
        self.assertEqual(
            app.session_state["free_talk_words_output"],
            ["fahren"],
        )
        for word in app.session_state["free_talk_words_output"]:
            self.assertTrue(any(button.label == word for button in app.button))
        self.assertEqual(
            app.session_state["free_talk_translation_messages"],
            [
                {"role": "user", "content": "Codziennie dojeżdżam pociągiem."},
                {
                    "role": "assistant",
                    "content": 'Nowa analiza.\nwords_output = ["fahren"]',
                },
            ],
        )
        self.assertFalse(
            any(message.value.startswith("Poprawne tłumaczenie") for message in app.markdown)
        )
        with (
            patch.object(Path, "is_file", return_value=True),
            patch.object(Path, "read_bytes", return_value=b"mp3 data"),
        ):
            next(button for button in app.button if button.label == "fahren").click().run()
        self.assertEqual(app.session_state["free_talk_selected_word"], "fahren")

    def test_restart_restores_defaults_and_preserves_level_and_category(self):
        app = AppTest.from_file(APP_PATH).run()
        app = switch_to_page(app, "Free Talk")
        next(button for button in app.button if button.label == "B1").click().run()
        categories_before_restart = list(app.session_state["free_talk_categories"])
        selected_category = next(
            category
            for category in categories_before_restart
            if category != app.session_state["free_talk_category"]
        )
        next(
            button for button in app.button if button.label == selected_category
        ).click().run()
        selected_category = app.session_state["free_talk_category"]
        next(button for button in app.button if button.label == "Niemiecki -> Polski").click().run()
        app.session_state["free_talk_messages"] = [
            {"role": "user", "content": "custom"},
            {"role": "assistant", "content": "response"},
        ]
        app.session_state["free_talk_translation_messages"] = [
            {"role": "user", "content": "translation"},
        ]
        app.session_state["free_talk_words_output"] = ["gehen"]
        app.session_state["free_talk_generation_usage"] = (8, 3)
        app.session_state["free_talk_review_usage"] = (10, 4)
        app.run()

        next(button for button in app.button if button.label == "Restart").click().run()

        self.assertEqual(app.session_state["free_talk_level"], "B1")
        self.assertEqual(
            app.session_state["free_talk_categories"],
            categories_before_restart,
        )
        self.assertEqual(app.session_state["free_talk_category"], selected_category)
        self.assertEqual(
            app.session_state["free_talk_prompt"],
            expected_prompt("Polski -> Niemiecki", "B1", selected_category),
        )
        self.assertEqual(app.session_state["free_talk_translation_mode"], "Polski -> Niemiecki")
        self.assertEqual(app.session_state["free_talk_translation_input"], "")
        self.assertIn(
            "{second_chatbot_input}",
            app.session_state["free_talk_translation_context"],
        )
        self.assertEqual(app.session_state["free_talk_messages"], [])
        self.assertEqual(app.session_state["free_talk_translation_messages"], [])
        self.assertEqual(app.session_state["free_talk_words_output"], [])
        self.assertIsNone(app.session_state["free_talk_generation_usage"])
        self.assertIsNone(app.session_state["free_talk_review_usage"])
        self.assertIn(
            "{first_chat_output}",
            app.session_state["free_talk_translation_context"],
        )
        self.assertEqual(app.session_state["free_talk_model"], "gpt-6-luna")
        self.assertEqual(app.session_state["free_talk_translation_model"], "gpt-6-luna")
        self.assertEqual(len(app.session_state["free_talk_categories"]), 10)
        category_buttons = [
            button
            for button in app.button
            if button.key and button.key.startswith("free_talk_category_")
        ]
        self.assertEqual(len(category_buttons), 10)
        self.assertEqual(
            [widget.value for widget in app.number_input if widget.label == "Maximum output tokens"],
            [500, 500],
        )


if __name__ == "__main__":
    unittest.main()
