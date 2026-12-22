from typing import Literal, TypedDict

from openai.types.responses import ResponseInputParam

from shared.config import DEFAULT_HISTORY_TURNS


class Message(TypedDict):
    role: Literal["user", "assistant"]
    content: str


MAX_MESSAGE_CHARS = 4000


def build_context(
    history: list[Message],
    question: str,
    max_turns: int = DEFAULT_HISTORY_TURNS,
) -> ResponseInputParam:
    """Include the most recent exchanges and the new question, not session state.

    One turn is a user message plus the assistant reply, so ``max_turns`` keeps
    ``2 * max_turns`` messages.
    """
    messages = history[-2 * max_turns :] if max_turns > 0 else []
    return [
        {"role": message["role"], "content": message["content"][:MAX_MESSAGE_CHARS]}
        for message in messages
    ] + [{"role": "user", "content": question}]
