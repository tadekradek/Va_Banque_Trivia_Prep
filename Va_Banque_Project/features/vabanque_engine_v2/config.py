from pathlib import Path

from shared.config import DATA_DIR, PROJECT_DIR
from features.vabanque_engine.calibration_ladders import (
    DATABASE_PATH as CALIBRATION_LADDERS_DATABASE_PATH,
)
from features.vabanque_engine_v2.data import (
    DATABASE_PATH as CATEGORY_DISTRIBUTIONS_DATABASE_PATH,
)


QUESTION_GENERATION_MODE = "B"
PREVIOUS_QUESTIONS_MODES = ("answers_only", "full")
DEFAULT_PREVIOUS_QUESTIONS_MODE = "answers_only"
ROUND_CATEGORY_COUNT = 6
QUESTION_REPETITIONS_PER_AGENT = 1
CALIBRATION_LADDER_SAMPLE_SIZE = 10
ANSWER_CLASS_DEVIATION_THRESHOLD_PP = 20.0

QUESTION_GENERATOR_CONTEXT_PATH = (
    PROJECT_DIR.parent / "prompt_generatora_pytań.txt"
)
QUESTION_GENERATOR_CONTEXT_HISTORY_PATH = PROJECT_DIR / "features" / (
    "vabanque_engine_v2"
) / "question_generator_model_context_versions.json"
TYPE_DATABASE_PATH = DATA_DIR / "types_db.json"
TYPE_ANSWER_GENERATION_LOG_PATH = (
    DATA_DIR / "vabanque_engine_v2_type_generation_log.jsonl"
)
TYPE_ANSWER_PROMPT_HISTORY_PATH = (
    PROJECT_DIR
    / ".data"
    / "vabanque_engine_v2_type_answer_generator_prompts.json"
)
CUSTOM_CATEGORY_MODEL_CONTEXT_PATH = Path(__file__).with_name(
    "custom_category_model_context.txt"
)
CUSTOM_CATEGORY_CONTEXT_HISTORY_PATH = Path(__file__).with_name(
    "custom_category_model_context_versions.json"
)
CUSTOM_CATEGORY_PROMPT_HISTORY_PATH = (
    PROJECT_DIR / ".data" / "vabanque_engine_v2_custom_category_prompts.json"
)
QUESTION_GENERATION_LOG_PATH = (
    DATA_DIR / "vabanque_engine_v2_question_log.jsonl"
)
