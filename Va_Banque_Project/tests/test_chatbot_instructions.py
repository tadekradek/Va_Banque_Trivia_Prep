import pytest

from shared import chatbot_instructions


def test_instruction_loader_reads_utf8_file_each_time(tmp_path, monkeypatch):
    instructions_directory = tmp_path / "chatbot_instructions"
    instructions_directory.mkdir()
    instruction_file = instructions_directory / "chat_1.txt"
    instruction_file.write_text("Odpowiadaj po polsku.", encoding="utf-8")
    monkeypatch.setattr(
        chatbot_instructions,
        "INSTRUCTIONS_DIRECTORY",
        instructions_directory,
    )

    assert chatbot_instructions.load_chatbot_instructions("chat_1.txt") == (
        "Odpowiadaj po polsku."
    )

    instruction_file.write_text("Używaj źródeł.", encoding="utf-8")
    assert chatbot_instructions.load_chatbot_instructions("chat_1.txt") == (
        "Używaj źródeł."
    )


@pytest.mark.parametrize(
    "filename",
    ["../secret.txt", "instructions.md", "nested/chat.txt"],
)
def test_instruction_loader_rejects_paths_outside_instruction_directory(
    filename,
):
    with pytest.raises(ValueError, match="plain .txt filenames"):
        chatbot_instructions.load_chatbot_instructions(filename)


def test_instruction_loader_rejects_empty_file(tmp_path, monkeypatch):
    instructions_directory = tmp_path / "chatbot_instructions"
    instructions_directory.mkdir()
    (instructions_directory / "empty.txt").write_text("", encoding="utf-8")
    monkeypatch.setattr(
        chatbot_instructions,
        "INSTRUCTIONS_DIRECTORY",
        instructions_directory,
    )

    with pytest.raises(ValueError, match="instructions are empty"):
        chatbot_instructions.load_chatbot_instructions("empty.txt")
