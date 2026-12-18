from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from features.vabanque_engine_v2.config import (
    TYPE_ANSWER_GENERATION_LOG_PATH,
)


def append_type_generation_log(
    domain_id: str,
    domain_path: str,
    attempt: int,
    response: str,
    path: Path = TYPE_ANSWER_GENERATION_LOG_PATH,
) -> None:
    if not domain_id.strip() or not domain_path.strip():
        raise ValueError("A category ID and path are required for type logs.")
    if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
        raise ValueError("Type-generation attempt must be a positive integer.")

    try:
        payload = json.loads(response)
    except json.JSONDecodeError:
        analysis = None
    else:
        analysis = payload.get("analysis") if isinstance(payload, dict) else None

    record = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "domain_id": domain_id,
        "domain_path": domain_path,
        "attempt": attempt,
        "analysis": analysis,
        "response": response,
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as log_file:
        log_file.write(
            json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        )
        log_file.write("\n")
