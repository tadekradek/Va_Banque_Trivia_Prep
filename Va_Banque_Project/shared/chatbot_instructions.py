from pathlib import Path

from shared.config import PROJECT_DIR


INSTRUCTIONS_DIRECTORY = PROJECT_DIR / "chatbot_instructions"


def load_chatbot_instructions(filename: str) -> str:
    filename_path = Path(filename)
    if filename_path.name != filename or filename_path.suffix.lower() != ".txt":
        raise ValueError("Chatbot instruction filenames must be plain .txt filenames.")

    instruction_path = INSTRUCTIONS_DIRECTORY / filename_path
    try:
        instructions = instruction_path.read_text(encoding="utf-8").strip()
    except OSError as error:
        raise OSError(
            f"Could not read chatbot instructions from {instruction_path}: {error}"
        ) from error
    if not instructions:
        raise ValueError(f"Chatbot instructions are empty: {instruction_path}")
    return instructions
