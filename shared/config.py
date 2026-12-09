from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parents[1]
FUNCTIONALITIES = ("Learning", "Memory", "Words Only", "Free Talk")
LANGUAGE_LEVELS = ("A1", "A2", "B1", "B2", "C1", "C2")
TRANSLATION_MODES = ("Polski -> Niemiecki", "Niemiecki -> Polski")
MODEL_OPTIONS = (
    "gpt-6-luna",
    "gpt-4o-mini",
    "gpt-5-mini",
    "gpt-5-nano",
    "gpt-5.1",
    "gpt-5.5",
)
REASONING_EFFORT_OPTIONS = ("low", "medium", "high")
DEFAULT_REASONING_EFFORT = "low"
REASONING_EFFORT_HELP = "Depth of problem solving."
TEXT_VERBOSITY_OPTIONS = ("low", "medium", "high")
DEFAULT_TEXT_VERBOSITY = "low"
TEXT_VERBOSITY_HELP = (
    "Concise vs. detailed answers; lower verbosity means concise responses "
    "with less additional explanation."
)
DEFAULT_MAX_OUTPUT_TOKENS = 500
DEFAULT_TRANSLATION_MODEL = "gpt-6-luna"
DEFAULT_TRANSLATION_MODE = "Polski -> Niemiecki"
DEFAULT_CHAT_1_PROMPT_TEMPLATE = (
    PROJECT_DIR / "chat_1_instructions.txt"
).read_text(encoding="utf-8").strip()
DEFAULT_INSTRUCTIONS_TEMPLATE = (PROJECT_DIR / "free_talk_instructions.txt").read_text(
    encoding="utf-8"
).strip()
DEFAULT_EXAMPLE_SENTENCE_INSTRUCTIONS = (
    PROJECT_DIR / "example_sentence.txt"
).read_text(encoding="utf-8").strip()
TRANSLATION_INSTRUCTION_FILES = {
    "Polski -> Niemiecki": "polski_na_niemiecki.txt",
    "Niemiecki -> Polski": "niemiecki_na_polski.txt",
}
TRANSLATION_INSTRUCTION_VERSION = "directional-files-v1"
TRANSLATION_MODEL_DEFAULT_VERSION = "gpt-6-luna-v1"
SAVED_CONVERSATIONS_FILE = PROJECT_DIR / "saved_conversations.txt"
SAVED_EXAMPLE_SENTENCES_FILE = PROJECT_DIR / "saved_example_sentences.txt"
