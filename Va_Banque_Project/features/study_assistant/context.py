from typing import Literal, TypedDict

from openai.types.responses import ResponseInputParam


class Message(TypedDict):
    role: Literal["user", "assistant"]
    content: str


MAX_CONTEXT_MESSAGES = 20
MAX_MESSAGE_CHARS = 4000


def build_context(history: list[Message], question: str) -> ResponseInputParam:
    """Include recent complete exchanges and the new question, not session state."""
    messages = history[-MAX_CONTEXT_MESSAGES:]
    return [
        {"role": message["role"], "content": message["content"][:MAX_MESSAGE_CHARS]}
        for message in messages
    ] + [{"role": "user", "content": question}]
