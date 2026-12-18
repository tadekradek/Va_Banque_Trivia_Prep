from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from collections import Counter


PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from features.vabanque_engine_v2.config import (
    ANSWER_CLASS_DEVIATION_THRESHOLD_PP,
    QUESTION_GENERATION_LOG_PATH,
)
from features.vabanque_engine_v2.data import (
    DATABASE_PATH,
    load_answer_class_distribution,
)


def build_report(
    records: list[dict[str, object]],
    expected_distribution: dict[str, float],
    domain_id: str,
    *,
    threshold_percentage_points: float = (
        ANSWER_CLASS_DEVIATION_THRESHOLD_PP
    ),
    series_id: str | None = None,
) -> str:
    matching_records = [
        record
        for record in records
        if record.get("domain_id") == domain_id
        and (series_id is None or record.get("series_id") == series_id)
    ]
    counts: Counter[str] = Counter()
    unclassified = 0
    for record in matching_records:
        raw_class = record.get("answer_class")
        if not isinstance(raw_class, str) or not raw_class.strip():
            raw_class = record.get("answer_type")
        class_name = _matching_class(raw_class, expected_distribution)
        if class_name is None:
            unclassified += 1
        else:
            counts[class_name] += 1

    classified_count = sum(counts.values())
    lines = [
        f"Category: {domain_id}",
        f"Questions logged: {len(matching_records)}",
        f"Classified: {classified_count}",
        f"Unclassified: {unclassified}",
        "",
        "Class | Expected | Actual | Delta (pp) | Threshold",
    ]
    for class_name, expected_pct in expected_distribution.items():
        if not classified_count:
            lines.append(
                f"{class_name} | {expected_pct:.1f}% | n/a | n/a | unavailable"
            )
            continue
        actual_pct = 100 * counts[class_name] / classified_count
        delta = actual_pct - expected_pct
        threshold_status = (
            "EXCEEDED"
            if abs(delta) >= threshold_percentage_points
            else "within"
        )
        lines.append(
            f"{class_name} | {expected_pct:.1f}% | {actual_pct:.1f}% | "
            f"{delta:+.1f} | {threshold_status}"
        )
    return "\n".join(lines)


def load_expected_distribution(
    domain_id: str,
    database_path: Path = DATABASE_PATH,
) -> dict[str, float]:
    return load_answer_class_distribution(domain_id, database_path)


def load_question_log(
    path: Path = QUESTION_GENERATION_LOG_PATH,
) -> list[dict[str, object]]:
    if not path.is_file():
        return []
    records: list[dict[str, object]] = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            raise ValueError(
                f"Question log line {line_number} is invalid JSON."
            ) from error
        if not isinstance(record, dict):
            raise ValueError(
                f"Question log line {line_number} must be a JSON object."
            )
        records.append(record)
    return records


def _matching_class(
    value: object,
    expected_distribution: dict[str, float],
) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().casefold()
    return next(
        (
            class_name
            for class_name in expected_distribution
            if class_name.casefold() == normalized
        ),
        None,
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Compare logged V2 answer classes with the category's "
            "rozklad_json distribution."
        )
    )
    parser.add_argument("--domain-id", required=True)
    parser.add_argument("--series-id")
    parser.add_argument(
        "--log-path",
        type=Path,
        default=QUESTION_GENERATION_LOG_PATH,
    )
    parser.add_argument(
        "--database-path",
        type=Path,
        default=DATABASE_PATH,
    )
    arguments = parser.parse_args()

    expected = load_expected_distribution(
        arguments.domain_id,
        arguments.database_path,
    )
    records = load_question_log(arguments.log_path)
    print(
        build_report(
            records,
            expected,
            arguments.domain_id,
            series_id=arguments.series_id,
        )
    )


if __name__ == "__main__":
    main()
