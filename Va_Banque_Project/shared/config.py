from pathlib import Path


PROJECT_DIR = Path(__file__).resolve().parents[1]
MODEL_OPTIONS = (
    "gpt-6-luna",
    "gpt-4o-mini",
    "gpt-5-mini",
    "gpt-5-nano",
    "gpt-5.1",
    "gpt-5.5",
)
DEFAULT_MODEL = "gpt-6-luna"
DEFAULT_MAX_OUTPUT_TOKENS = 500
