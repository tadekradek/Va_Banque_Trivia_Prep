from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from features.vabanque_engine_v2.answer_types import (
    GeneratedAnswerTypeGroup,
    parse_generated_answer_type_pool,
    serialize_answer_type_groups,
)
from features.vabanque_engine_v2.config import TYPE_DATABASE_PATH


_SCHEMA_VERSION = 2


@dataclass(frozen=True)
class TypeDatabaseEntry:
    domain_id: str
    domain_path: str
    groups: tuple[GeneratedAnswerTypeGroup, ...]
    updated_at: str
    category_brief: str = ""
    avoid: tuple[str, ...] = ()


def load_type_database_entry(
    domain_id: str,
    path: Path = TYPE_DATABASE_PATH,
) -> TypeDatabaseEntry | None:
    path = Path(path)
    if not path.is_file():
        return None

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"Type database is invalid JSON: {path}") from error
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != _SCHEMA_VERSION
        or not isinstance(payload.get("categories"), dict)
    ):
        raise ValueError(f"Type database has an invalid structure: {path}")

    record = payload["categories"].get(domain_id)
    if record is None:
        return None
    if not isinstance(record, dict):
        raise ValueError(
            f"Type database record for {domain_id!r} is invalid."
        )
    if (
        not isinstance(record.get("domain_path"), str)
        or not isinstance(record.get("updated_at"), str)
        or not isinstance(record.get("groups"), list)
    ):
        raise ValueError(
            f"Type database record for {domain_id!r} is invalid."
        )
    pool = parse_generated_answer_type_pool(
        json.dumps(
            {
                "analysis": "",
                "category_brief": record.get("category_brief", ""),
                "avoid": record.get("avoid", []),
                "groups": record["groups"],
            },
            ensure_ascii=False,
        ),
        require_context_fields=False,
    )
    return TypeDatabaseEntry(
        domain_id=domain_id,
        domain_path=record["domain_path"],
        groups=pool.groups,
        updated_at=record["updated_at"],
        category_brief=pool.category_brief,
        avoid=pool.avoid,
    )


def save_type_database_entry(
    domain_id: str,
    domain_path: str,
    groups: tuple[GeneratedAnswerTypeGroup, ...],
    path: Path = TYPE_DATABASE_PATH,
    *,
    category_brief: str = "",
    avoid: tuple[str, ...] = (),
) -> TypeDatabaseEntry:
    if not domain_id.strip() or not domain_path.strip():
        raise ValueError("A domain ID and path are required for saved types.")
    if not groups:
        raise ValueError("At least one answer-type group is required.")

    serialized_pool = json.loads(
        serialize_answer_type_groups(
            groups,
            category_brief=category_brief,
            avoid=avoid,
        )
    )
    serialized_groups = serialized_pool["groups"]
    validated_groups = parse_generated_answer_type_pool(
        json.dumps(
            serialized_pool,
            ensure_ascii=False,
        ),
        require_context_fields=False,
    )
    path = Path(path)
    payload = _load_database_payload(path)
    updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    payload["categories"][domain_id] = {
        "domain_path": domain_path,
        "updated_at": updated_at,
        "category_brief": validated_groups.category_brief,
        "avoid": list(validated_groups.avoid),
        "groups": serialized_groups,
    }

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        temporary_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)

    return TypeDatabaseEntry(
        domain_id=domain_id,
        domain_path=domain_path,
        groups=validated_groups.groups,
        updated_at=updated_at,
        category_brief=validated_groups.category_brief,
        avoid=validated_groups.avoid,
    )


def _load_database_payload(path: Path) -> dict[str, object]:
    if not path.is_file():
        return {
            "schema_version": _SCHEMA_VERSION,
            "categories": {},
        }
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"Type database is invalid JSON: {path}") from error
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != _SCHEMA_VERSION
        or not isinstance(payload.get("categories"), dict)
    ):
        raise ValueError(f"Type database has an invalid structure: {path}")
    return payload
