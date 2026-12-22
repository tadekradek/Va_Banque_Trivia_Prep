from collections.abc import Iterable
from dataclasses import dataclass
import os
from typing import Any, Literal, TypedDict

import anthropic
from openai import APIError as OpenAIAPIError
from openai import OpenAI
from openai.types.responses import Response, ResponseInputParam, ToolParam


AI_API_ERRORS = (OpenAIAPIError, anthropic.APIError)


def is_anthropic_model(model: str) -> bool:
    return model.startswith("claude-")


def api_key_env_name(model: str) -> str:
    return "ANTHROPIC_API_KEY" if is_anthropic_model(model) else "OPENAI_API_KEY"


def require_api_key(model: str) -> str:
    """Return the key for the model's provider from the loaded environment."""
    key_name = api_key_env_name(model)
    api_key = os.getenv(key_name, "").strip()
    if not api_key:
        raise ValueError(
            f"{key_name} is missing. Add it to the repository .env file."
        )
    return api_key


@dataclass(frozen=True)
class IncompleteDetails:
    reason: str


@dataclass(frozen=True)
class AnthropicUsage:
    input_tokens: int | None
    output_tokens: int | None
    # Anthropic does not report thinking tokens separately.
    output_tokens_details: None = None


@dataclass(frozen=True)
class AnthropicResponse:
    """Responses-API-shaped view of an Anthropic message, for shared UI code."""

    output_text: str
    status: Literal["completed", "incomplete"]
    incomplete_details: IncompleteDetails | None
    usage: AnthropicUsage
    output: tuple[()] = ()


def create_response(
    *,
    api_key: str,
    model: str,
    instructions: str,
    input: ResponseInputParam | str,
    max_output_tokens: int,
    reasoning_effort: Literal["low", "medium", "high"] = "low",
    verbosity: Literal["low", "medium", "high"] = "low",
    tools: Iterable[ToolParam] | None = None,
    thinking_enabled: bool = False,
) -> Response | AnthropicResponse:
    """Send one request to OpenAI or Anthropic, chosen by the model name.

    ``thinking_enabled`` only applies to Anthropic models. Anthropic models
    reject ``temperature``, so it is never sent.
    """
    if is_anthropic_model(model):
        if tools is not None:
            raise ValueError("Tools are not supported for Anthropic models.")
        return _create_anthropic_response(
            api_key=api_key,
            model=model,
            instructions=instructions,
            input=input,
            max_output_tokens=max_output_tokens,
            reasoning_effort=reasoning_effort,
            thinking_enabled=thinking_enabled,
        )

    client = OpenAI(api_key=api_key)
    if tools is None:
        return client.responses.create(
            model=model,
            instructions=instructions,
            input=input,
            max_output_tokens=max_output_tokens,
            reasoning={"effort": reasoning_effort},
            text={"verbosity": verbosity},
        )
    return client.responses.create(
        model=model,
        instructions=instructions,
        input=input,
        max_output_tokens=max_output_tokens,
        reasoning={"effort": reasoning_effort},
        text={"verbosity": verbosity},
        tools=tools,
    )


def _create_anthropic_response(
    *,
    api_key: str,
    model: str,
    instructions: str,
    input: ResponseInputParam | str,
    max_output_tokens: int,
    reasoning_effort: str,
    thinking_enabled: bool,
) -> AnthropicResponse:
    request: dict[str, Any] = {
        "model": model,
        "max_tokens": max_output_tokens,
        "messages": _anthropic_messages(input),
        "thinking": {"type": "adaptive" if thinking_enabled else "disabled"},
        "output_config": {"effort": reasoning_effort},
    }
    if instructions.strip():
        request["system"] = instructions

    client = anthropic.Anthropic(api_key=api_key)
    return _anthropic_response(client.messages.create(**request))


def _anthropic_messages(input: ResponseInputParam | str) -> list[dict[str, str]]:
    """Convert user/assistant items to Anthropic messages.

    Anthropic requires alternating roles and rejects empty text, so empty items
    are skipped and consecutive items with the same role are joined. A plain
    string input is sent as one user message, as the Responses API does.
    """
    if isinstance(input, str):
        input = [{"role": "user", "content": input}]
    messages: list[dict[str, str]] = []
    for item in input:
        role = item["role"]
        if role not in ("user", "assistant"):
            raise ValueError(f"Unsupported message role for Anthropic: {role}")
        content = str(item["content"]).strip()
        if not content:
            continue
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"] += "\n\n" + content
        else:
            messages.append({"role": role, "content": content})
    return messages


def _anthropic_response(message: anthropic.types.Message) -> AnthropicResponse:
    text = "".join(block.text for block in message.content if block.type == "text")
    if message.stop_reason in ("end_turn", "stop_sequence", "tool_use"):
        return AnthropicResponse(
            output_text=text,
            status="completed",
            incomplete_details=None,
            usage=_anthropic_usage(message),
        )
    reason = (
        "max_output_tokens"
        if message.stop_reason == "max_tokens"
        else str(message.stop_reason)
    )
    return AnthropicResponse(
        output_text=text,
        status="incomplete",
        incomplete_details=IncompleteDetails(reason=reason),
        usage=_anthropic_usage(message),
    )


def _anthropic_usage(message: anthropic.types.Message) -> AnthropicUsage:
    return AnthropicUsage(
        input_tokens=message.usage.input_tokens,
        output_tokens=message.usage.output_tokens,
    )


class ResponseStatistics(TypedDict):
    status: str
    incomplete_reason: str | None
    reasoning_tokens: int | None
    input_tokens: int | None
    output_tokens: int | None


class ResponseCitation(TypedDict):
    title: str
    url: str


def response_citations(
    response: Response | AnthropicResponse,
) -> list[ResponseCitation]:
    citations: list[ResponseCitation] = []
    seen_urls: set[str] = set()
    for output_item in response.output:
        for content in getattr(output_item, "content", []):
            for annotation in getattr(content, "annotations", []):
                if getattr(annotation, "type", None) != "url_citation":
                    continue
                url = getattr(annotation, "url", None)
                if (
                    not isinstance(url, str)
                    or not url.startswith(("https://", "http://"))
                    or url in seen_urls
                ):
                    continue
                seen_urls.add(url)
                title = getattr(annotation, "title", None)
                citations.append(
                    {
                        "title": title if isinstance(title, str) and title else url,
                        "url": url,
                    }
                )
    return citations


def response_statistics(response: object) -> ResponseStatistics:
    usage = getattr(response, "usage", None)
    output_details = getattr(usage, "output_tokens_details", None)
    incomplete_details = getattr(response, "incomplete_details", None)
    return {
        "status": getattr(response, "status", None) or "unavailable",
        "incomplete_reason": getattr(incomplete_details, "reason", None),
        "reasoning_tokens": getattr(output_details, "reasoning_tokens", None),
        "input_tokens": getattr(usage, "input_tokens", None),
        "output_tokens": getattr(usage, "output_tokens", None),
    }
