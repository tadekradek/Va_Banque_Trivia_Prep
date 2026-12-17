import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


MODEL_CONTEXT_HISTORY_PATH = Path(__file__).with_name(
    "model_context_versions.json"
)
TYPE_ANSWER_MODEL_CONTEXT_HISTORY_PATH = Path(__file__).with_name(
    "type_answer_model_context_versions.json"
)
CATEGORY_TWEAKER_MODEL_CONTEXT_HISTORY_PATH = Path(__file__).with_name(
    "category_tweaker_model_context_versions.json"
)


@dataclass(frozen=True)
class ModelContextVersion:
    version: int
    updated_at: str
    content: str


@dataclass(frozen=True)
class ModelContextHistory:
    versions: tuple[ModelContextVersion, ...]


def load_model_context_history(
    path: Path = MODEL_CONTEXT_HISTORY_PATH,
) -> ModelContextHistory:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ModelContextHistory(versions=())
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Model Context version history is invalid JSON: {path}"
        ) from error

    if not isinstance(raw, dict) or not isinstance(raw.get("versions"), list):
        raise ValueError(
            f"Model Context version history has an invalid structure: {path}"
        )

    versions: list[ModelContextVersion] = []
    for expected_version, record in enumerate(raw["versions"], start=1):
        if (
            not isinstance(record, dict)
            or type(record.get("version")) is not int
            or record["version"] != expected_version
            or not isinstance(record.get("updated_at"), str)
            or not isinstance(record.get("content"), str)
        ):
            raise ValueError(
                f"Model Context version history has an invalid record: {path}"
            )
        versions.append(
            ModelContextVersion(
                version=record["version"],
                updated_at=record["updated_at"],
                content=record["content"],
            )
        )
    return ModelContextHistory(tuple(versions))


def add_model_context_version(
    content: str,
    path: Path = MODEL_CONTEXT_HISTORY_PATH,
) -> tuple[ModelContextVersion, bool]:
    history = load_model_context_history(path)
    if history.versions and history.versions[-1].content == content:
        return history.versions[-1], False

    version = ModelContextVersion(
        version=len(history.versions) + 1,
        updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        content=content,
    )
    updated_history = ModelContextHistory((*history.versions, version))
    _save_model_context_history(updated_history, path)
    return version, True


def _save_model_context_history(
    history: ModelContextHistory,
    path: Path,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        temporary_path.write_text(
            json.dumps(
                {"versions": [asdict(version) for version in history.versions]},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)
