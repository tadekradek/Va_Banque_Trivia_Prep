from typing import Literal, TypedDict

from openai import OpenAI
from openai.types.responses import Response, ResponseInputParam


def create_response(
    *,
    api_key: str,
    model: str,
    instructions: str,
    input: ResponseInputParam,
    max_output_tokens: int,
    reasoning_effort: Literal["low", "medium", "high"],
    verbosity: Literal["low", "medium", "high"],
) -> Response:
    return OpenAI(api_key=api_key).responses.create(
        model=model,
        instructions=instructions,
        input=input,
        max_output_tokens=max_output_tokens,
        reasoning={"effort": reasoning_effort},
        text={"verbosity": verbosity},
    )


class ResponseStatistics(TypedDict):
    status: str
    incomplete_reason: str | None
    reasoning_tokens: int | None
    input_tokens: int | None
    output_tokens: int | None


def response_statistics(response: object) -> ResponseStatistics:
    usage = getattr(response, "usage", None)
    output_token_details = getattr(usage, "output_tokens_details", None)
    incomplete_details = getattr(response, "incomplete_details", None)
    return {
        "status": getattr(response, "status", None) or "unavailable",
        "incomplete_reason": getattr(incomplete_details, "reason", None),
        "reasoning_tokens": getattr(output_token_details, "reasoning_tokens", None),
        "input_tokens": getattr(usage, "input_tokens", None),
        "output_tokens": getattr(usage, "output_tokens", None),
    }
