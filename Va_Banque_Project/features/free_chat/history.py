import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


HISTORY_PATH = (
    Path(__file__).resolve().parents[2] / ".data" / "free_chat_prompts.json"
)


@dataclass(frozen=True)
class PromptRecord:
    prompt_id: str
    submitted_at: str
    prompt: str
    response: str | None


@dataclass(frozen=True)
class PromptHistory:
    prompts: tuple[PromptRecord, ...]


def load_prompt_history(path: Path = HISTORY_PATH) -> PromptHistory:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return PromptHistory(prompts=())
    except json.JSONDecodeError as error:
        raise ValueError(f"Free Chat history is invalid JSON: {path}") from error

    if not isinstance(raw, dict) or not isinstance(raw.get("prompts"), list):
        raise ValueError(f"Free Chat history has an invalid structure: {path}")

    records: list[PromptRecord] = []
    seen_ids: set[str] = set()
    for prompt in raw["prompts"]:
        if (
            not isinstance(prompt, dict)
            or not isinstance(prompt.get("prompt_id"), str)
            or not isinstance(prompt.get("submitted_at"), str)
            or not isinstance(prompt.get("prompt"), str)
            or (
                prompt.get("response") is not None
                and not isinstance(prompt.get("response"), str)
            )
        ):
            raise ValueError(f"Free Chat history has an invalid prompt record: {path}")
        if prompt["prompt_id"] in seen_ids:
            raise ValueError(f"Free Chat history has duplicate prompt IDs: {path}")
        seen_ids.add(prompt["prompt_id"])
        records.append(
            PromptRecord(
                prompt_id=prompt["prompt_id"],
                submitted_at=prompt["submitted_at"],
                prompt=prompt["prompt"],
                response=prompt["response"],
            )
        )
    return PromptHistory(tuple(records))


def _save_prompt_history(history: PromptHistory, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        temporary_path.write_text(
            json.dumps(
                {"prompts": [asdict(prompt) for prompt in history.prompts]},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def record_prompt(
    prompt: str,
    path: Path = HISTORY_PATH,
) -> PromptRecord:
    if not prompt.strip():
        raise ValueError("A prompt cannot be empty.")
    history = load_prompt_history(path)
    record = PromptRecord(
        prompt_id=str(uuid4()),
        submitted_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        prompt=prompt,
        response=None,
    )
    _save_prompt_history(
        PromptHistory((*history.prompts, record)),
        path,
    )
    return record


def save_prompt_response(
    prompt_id: str,
    response: str,
    path: Path = HISTORY_PATH,
) -> PromptHistory:
    history = load_prompt_history(path)
    if not any(prompt.prompt_id == prompt_id for prompt in history.prompts):
        raise ValueError("The Free Chat prompt is not in the saved history.")
    updated = PromptHistory(
        tuple(
            PromptRecord(
                prompt_id=prompt.prompt_id,
                submitted_at=prompt.submitted_at,
                prompt=prompt.prompt,
                response=(
                    response if prompt.prompt_id == prompt_id else prompt.response
                ),
            )
            for prompt in history.prompts
        )
    )
    _save_prompt_history(updated, path)
    return updated


def delete_prompt(
    prompt_id: str,
    path: Path = HISTORY_PATH,
) -> PromptHistory:
    history = load_prompt_history(path)
    updated = PromptHistory(
        tuple(prompt for prompt in history.prompts if prompt.prompt_id != prompt_id)
    )
    if len(updated.prompts) != len(history.prompts):
        _save_prompt_history(updated, path)
    return updated


def clear_prompt_history(path: Path = HISTORY_PATH) -> PromptHistory:
    history = PromptHistory(prompts=())
    _save_prompt_history(history, path)
    return history
