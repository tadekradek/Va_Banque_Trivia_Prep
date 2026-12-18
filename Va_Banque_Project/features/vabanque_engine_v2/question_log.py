from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from features.vabanque_engine_v2.config import QUESTION_GENERATION_LOG_PATH


_REQUIRED_FIELDS = (
    "domain_id",
    "mode",
    "perspective",
    "answer_type",
    "difficulty",
    "calibration_domain_ids",
    "clue",
    "answer",
)


def append_question_generation_log(
    record: Mapping[str, object],
    path: Path = QUESTION_GENERATION_LOG_PATH,
) -> None:
    missing_fields = [
        field for field in _REQUIRED_FIELDS if field not in record
    ]
    if missing_fields:
        raise ValueError(
            "Question log record is missing fields: "
            + ", ".join(missing_fields)
        )

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as log_file:
        log_file.write(
            json.dumps(dict(record), ensure_ascii=False, separators=(",", ":"))
        )
        log_file.write("\n")
