from collections.abc import Iterable
from typing import Literal, TypedDict

from openai import OpenAI
from openai.types.responses import Response, ResponseInputParam, ToolParam


def create_response(
    *,
    api_key: str,
    model: str,
    instructions: str,
    input: ResponseInputParam,
    max_output_tokens: int,
    reasoning_effort: Literal["low", "medium", "high"] = "low",
    verbosity: Literal["low", "medium", "high"] = "low",
    tools: Iterable[ToolParam] | None = None,
) -> Response:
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


class ResponseStatistics(TypedDict):
    status: str
    incomplete_reason: str | None
    reasoning_tokens: int | None
    input_tokens: int | None
    output_tokens: int | None


class ResponseCitation(TypedDict):
    title: str
    url: str


def response_citations(response: Response) -> list[ResponseCitation]:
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
