from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import streamlit as st

from services.ai import (
    GPT_6_LUNA_MODEL,
    PromptCacheMode,
    TokenCost,
    calculate_token_cost,
    is_anthropic_model,
)
from shared.config import (
    ANTHROPIC_DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_HISTORY_TURNS,
    DEFAULT_MAX_OUTPUT_TOKENS,
    DEFAULT_MODEL,
    MODEL_OPTIONS,
)


Effort = Literal["low", "medium", "high"]
_EFFORT_OPTIONS: tuple[Effort, ...] = ("low", "medium", "high")
_PROMPT_CACHE_OPTIONS: tuple[PromptCacheMode, ...] = ("explicit", "implicit")


@dataclass(frozen=True)
class AISettings:
    """Settings for the currently selected model.

    Anthropic-only fields are neutral for OpenAI models: ``thinking_enabled`` is
    False and ``history_turns`` is the default.
    """

    model: str
    max_output_tokens: int
    reasoning_effort: Effort
    verbosity: Effort
    thinking_enabled: bool
    history_turns: int
    prompt_cache_mode: PromptCacheMode = "explicit"


def _kept(key_prefix: str, name: str) -> str:
    return f"{key_prefix}_kept_{name}"


def _effort(value: object) -> Effort:
    return value if value in _EFFORT_OPTIONS else "low"  # type: ignore[return-value]


def _prompt_cache_mode(value: object) -> PromptCacheMode:
    return (
        value
        if value in _PROMPT_CACHE_OPTIONS
        else "explicit"
    )  # type: ignore[return-value]


def _prepare_prompt_cache_mode_default(
    key_prefix: str,
    default_prompt_cache_mode: PromptCacheMode,
) -> None:
    state = st.session_state
    version_key = f"{key_prefix}_prompt_cache_mode_default"
    if state.get(version_key) == default_prompt_cache_mode:
        return

    if (
        state.get(version_key) is None
        and default_prompt_cache_mode == "implicit"
    ):
        kept_key = _kept(key_prefix, "prompt_cache_mode")
        widget_key = f"{key_prefix}_prompt_cache_mode"
        current_mode = state.get(kept_key, state.get(widget_key))
        if current_mode == "explicit":
            state[kept_key] = "implicit"
            if widget_key in state:
                state[widget_key] = "implicit"

    state[version_key] = default_prompt_cache_mode


def read_ai_settings(
    key_prefix: str,
    *,
    default_prompt_cache_mode: PromptCacheMode = "explicit",
) -> AISettings:
    """Read the selected model's settings, including values kept while hidden."""
    _prepare_prompt_cache_mode_default(
        key_prefix,
        default_prompt_cache_mode,
    )
    state = st.session_state
    model = state.get(f"{key_prefix}_model", DEFAULT_MODEL)
    if is_anthropic_model(model):
        return AISettings(
            model=model,
            max_output_tokens=int(
                state.get(
                    _kept(key_prefix, "anthropic_max_tokens"),
                    ANTHROPIC_DEFAULT_MAX_OUTPUT_TOKENS,
                )
            ),
            reasoning_effort=_effort(
                state.get(_kept(key_prefix, "anthropic_reasoning_effort"), "low")
            ),
            verbosity="low",
            thinking_enabled=bool(state.get(_kept(key_prefix, "thinking"), False)),
            history_turns=int(
                state.get(_kept(key_prefix, "history_turns"), DEFAULT_HISTORY_TURNS)
            ),
            prompt_cache_mode=default_prompt_cache_mode,
        )
    return AISettings(
        model=model,
        max_output_tokens=int(
            state.get(_kept(key_prefix, "max_tokens"), DEFAULT_MAX_OUTPUT_TOKENS)
        ),
        reasoning_effort=_effort(state.get(_kept(key_prefix, "reasoning_effort"), "low")),
        verbosity=_effort(state.get(_kept(key_prefix, "verbosity"), "low")),
        thinking_enabled=False,
        history_turns=DEFAULT_HISTORY_TURNS,
        prompt_cache_mode=_prompt_cache_mode(
            state.get(
                _kept(key_prefix, "prompt_cache_mode"),
                default_prompt_cache_mode,
            )
        ),
    )


def _render_kept(
    key_prefix: str,
    name: str,
    render: Callable[[Any], Any],
    default: Any,
) -> Any:
    """Render a widget whose value survives while another model hides it.

    Streamlit drops the state of widgets that are not rendered in a run, so the
    value is mirrored under a separate key and passed back as the widget's value.
    """
    kept_key = _kept(key_prefix, name)
    value = render(st.session_state.get(kept_key, default))
    st.session_state[kept_key] = value
    return value


def _render_max_tokens(key_prefix: str, name: str, default: int) -> int:
    return _render_kept(
        key_prefix,
        name,
        lambda value: st.number_input(
            "Maximum output tokens",
            min_value=100,
            max_value=4000,
            value=int(value),
            step=100,
            key=f"{key_prefix}_{name}",
        ),
        default,
    )


def _render_effort(
    key_prefix: str,
    name: str,
    label: str,
    help_text: str,
) -> Effort:
    return _render_kept(
        key_prefix,
        name,
        lambda value: st.selectbox(
            label,
            _EFFORT_OPTIONS,
            index=_EFFORT_OPTIONS.index(_effort(value)),
            help=help_text,
            key=f"{key_prefix}_{name}",
        ),
        "low",
    )


def _remember_agent_context(
    context_key: str,
    context_value_key: str,
    on_model_context_change: Callable[[], None] | None,
) -> None:
    st.session_state[context_value_key] = st.session_state.get(
        context_key,
        "",
    )
    if on_model_context_change is not None:
        on_model_context_change()


def render_openai_settings(
    *,
    key_prefix: str,
    default_instructions: str | None,
    default_context: str,
    render_chat: Callable[[int], str | None],
    default_max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    default_anthropic_max_output_tokens: int | None = None,
    default_prompt_cache_mode: PromptCacheMode = "explicit",
    show_model_context: bool = True,
    instructions_expanded: bool = False,
    context_instructions_stacked: bool = False,
    on_model_context_change: Callable[[], None] | None = None,
    on_update_model_context: Callable[[], None] | None = None,
) -> tuple[str, int, str, str, str, str, str | None]:
    _prepare_prompt_cache_mode_default(
        key_prefix,
        default_prompt_cache_mode,
    )
    left_column, right_column = st.columns((3, 2))
    with right_column:
        st.subheader("AI settings")
        model = st.selectbox(
            "Model",
            MODEL_OPTIONS,
            index=MODEL_OPTIONS.index(DEFAULT_MODEL),
            key=f"{key_prefix}_model",
        )
        if is_anthropic_model(model):
            max_tokens = _render_max_tokens(
                key_prefix,
                "anthropic_max_tokens",
                (
                    default_anthropic_max_output_tokens
                    if default_anthropic_max_output_tokens is not None
                    else ANTHROPIC_DEFAULT_MAX_OUTPUT_TOKENS
                ),
            )
            reasoning_effort = _render_effort(
                key_prefix,
                "anthropic_reasoning_effort",
                "Reasoning effort",
                "Sent as output_config.effort. Higher effort works harder on answers.",
            )
            verbosity = st.session_state.get(_kept(key_prefix, "verbosity"), "low")
            _render_kept(
                key_prefix,
                "thinking",
                lambda value: st.checkbox(
                    "Extended thinking",
                    value=bool(value),
                    help="Lets the model reason before answering.",
                    key=f"{key_prefix}_thinking",
                ),
                False,
            )
            _render_kept(
                key_prefix,
                "history_turns",
                lambda value: st.number_input(
                    "History turns sent",
                    min_value=0,
                    max_value=50,
                    value=int(value),
                    step=1,
                    help="Number of previous question and answer pairs sent with each request.",
                    key=f"{key_prefix}_history_turns",
                ),
                DEFAULT_HISTORY_TURNS,
            )
        else:
            max_tokens = _render_max_tokens(
                key_prefix, "max_tokens", default_max_output_tokens
            )
            if model == GPT_6_LUNA_MODEL:
                _render_kept(
                    key_prefix,
                    "prompt_cache_mode",
                    lambda value: st.selectbox(
                        "Prompt cache options",
                        _PROMPT_CACHE_OPTIONS,
                        index=_PROMPT_CACHE_OPTIONS.index(
                            _prompt_cache_mode(value)
                        ),
                        help=(
                            "Explicit mode requires cache-breakpoint markers "
                            "in the request. Implicit mode lets the API choose "
                            "cacheable prefixes."
                        ),
                        key=f"{key_prefix}_prompt_cache_mode",
                    ),
                    default_prompt_cache_mode,
                )
            reasoning_effort = _render_effort(
                key_prefix,
                "reasoning_effort",
                "Reasoning effort",
                "Depth of problem solving.",
            )
            verbosity = _render_effort(
                key_prefix,
                "verbosity",
                "Text verbosity",
                (
                    "Concise vs detailed answers. Lower verbosity indicates a "
                    "concise response with less additional explanation."
                ),
            )

    with left_column:
        context_message, instructions = render_agent_context_settings(
            key_prefix=key_prefix,
            default_context=default_context,
            default_instructions=default_instructions,
            show_model_context=show_model_context,
            instructions_expanded=instructions_expanded,
            stacked=context_instructions_stacked,
            on_model_context_change=on_model_context_change,
            on_update_model_context=on_update_model_context,
        )
        question = render_chat(int(max_tokens))

    return (
        model,
        int(max_tokens),
        reasoning_effort,
        verbosity,
        instructions,
        context_message,
        question,
    )


def render_agent_context_settings(
    *,
    key_prefix: str,
    default_context: str,
    default_instructions: str | None,
    show_model_context: bool = True,
    instructions_expanded: bool = False,
    stacked: bool = False,
    on_model_context_change: Callable[[], None] | None = None,
    on_update_model_context: Callable[[], None] | None = None,
) -> tuple[str, str]:
    context_key = f"{key_prefix}_model_context"
    context_value_key = f"{key_prefix}_model_context_value"
    instructions_key = f"{key_prefix}_instructions"

    if show_model_context:
        if context_key not in st.session_state:
            st.session_state[context_key] = st.session_state.get(
                context_value_key,
                default_context,
            )
        else:
            st.session_state[context_value_key] = st.session_state[context_key]
        context_restore_pending_key = f"{key_prefix}_restore_context_pending"
        if st.session_state.pop(context_restore_pending_key, False):
            st.session_state[context_key] = default_context
            st.session_state[context_value_key] = default_context
            if on_model_context_change is not None:
                on_model_context_change()
        context_expanded_key = f"{key_prefix}_context_expanded"
        st.session_state.setdefault(context_expanded_key, False)

    if default_instructions is not None:
        st.session_state.setdefault(instructions_key, default_instructions)
        instructions_restore_pending_key = (
            f"{key_prefix}_restore_instructions_pending"
        )
        if st.session_state.pop(instructions_restore_pending_key, False):
            st.session_state[instructions_key] = default_instructions
        instructions_expanded_key = f"{key_prefix}_instructions_expanded"
        st.session_state.setdefault(
            instructions_expanded_key,
            instructions_expanded,
        )

    if not show_model_context and default_instructions is None:
        return "", ""

    if stacked:
        context_container = st.container()
        instructions_container = st.container()
    else:
        context_container, instructions_container = st.columns(2)

    if show_model_context:
        with context_container:
            context_expanded = st.session_state[context_expanded_key]
            context_arrow = "▲" if context_expanded else "▼"
            if st.button(
                f"{context_arrow} Model context",
                key=f"{key_prefix}_toggle_context",
                use_container_width=True,
            ):
                st.session_state[context_expanded_key] = not context_expanded
                st.rerun()
            if context_expanded:
                st.text_area(
                    "Model context (additional content sent with the chat)",
                    key=context_key,
                    height=180,
                    on_change=_remember_agent_context,
                    args=(
                        context_key,
                        context_value_key,
                        on_model_context_change,
                    ),
                )
                if on_update_model_context is None:
                    if st.button(
                        "Restore default",
                        key=f"{key_prefix}_restore_context",
                        use_container_width=True,
                    ):
                        st.session_state[
                            f"{key_prefix}_restore_context_pending"
                        ] = True
                        st.rerun()
                else:
                    restore_column, update_column = st.columns(2)
                    with restore_column:
                        if st.button(
                            "Restore default",
                            key=f"{key_prefix}_restore_context",
                            use_container_width=True,
                        ):
                            st.session_state[
                                f"{key_prefix}_restore_context_pending"
                            ] = True
                            st.rerun()
                    with update_column:
                        st.button(
                            "Update model Context",
                            key=f"{key_prefix}_update_context",
                            use_container_width=True,
                            on_click=on_update_model_context,
                        )

    if default_instructions is not None:
        with instructions_container:
            instructions_expanded_value = st.session_state[
                instructions_expanded_key
            ]
            instructions_arrow = (
                "▲" if instructions_expanded_value else "▼"
            )
            if st.button(
                f"{instructions_arrow} Chatbot instructions",
                key=f"{key_prefix}_toggle_instructions",
                use_container_width=True,
            ):
                st.session_state[instructions_expanded_key] = (
                    not instructions_expanded_value
                )
                st.rerun()
            if instructions_expanded_value:
                st.text_area(
                    "Chatbot instructions",
                    key=instructions_key,
                    height=180,
                    max_chars=4000,
                )
                if st.button(
                    "Restore default",
                    key=f"{key_prefix}_restore_instructions",
                    use_container_width=True,
                ):
                    st.session_state[
                        f"{key_prefix}_restore_instructions_pending"
                    ] = True
                    st.rerun()

    context_message = (
        st.session_state[context_key] if show_model_context else ""
    )
    instructions = (
        st.session_state[instructions_key]
        if default_instructions is not None
        else ""
    )
    return context_message, instructions


def render_token_usage(
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    output_token_limit: int,
    reasoning_tokens: int | None = None,
    model: str | None = None,
    cached_input_tokens: int | None = None,
    cache_write_tokens: int | None = None,
) -> None:
    input_count = input_tokens if input_tokens is not None else "unavailable"
    output_count = output_tokens if output_tokens is not None else "unavailable"
    total = (
        input_tokens + output_tokens
        if input_tokens is not None and output_tokens is not None
        else "unavailable"
    )
    caption = (
        f"Token usage · input: {input_count} · output: {output_count} · "
        f"total: {total} · output limit: {output_token_limit}"
    )
    if reasoning_tokens is not None:
        caption += f" · reasoning: {reasoning_tokens}"
    if model == GPT_6_LUNA_MODEL:
        cost = calculate_token_cost(
            model=model,
            input_tokens=input_tokens,
            cached_input_tokens=cached_input_tokens,
            cache_write_tokens=cache_write_tokens,
            output_tokens=output_tokens,
        )
        cached_count = (
            str(cached_input_tokens)
            if cached_input_tokens is not None
            else "unavailable"
        )
        cache_write_count = (
            str(cache_write_tokens)
            if cache_write_tokens is not None
            else "unavailable"
        )
        caption += (
            f" · cached input: {cached_count}"
            f" · cache write: {cache_write_count}"
        )
        if cost is None:
            caption += " · GPT-6 Luna API cost: unavailable"
        else:
            caption += (
                f" · GPT-6 Luna API cost: {_format_usd(cost.total_usd)} "
                f"(input {_format_usd(cost.input_usd)}, "
                f"cached {_format_usd(cost.cached_input_usd)}, "
                f"cache write {_format_usd(cost.cache_write_usd)}, "
                f"output {_format_usd(cost.output_usd)})"
            )
    st.caption(caption)


def render_token_cost_summary(
    usage_records: list[dict[str, object]],
) -> None:
    prompt_costs: list[tuple[int, TokenCost | None]] = []
    for prompt_number, usage in enumerate(usage_records, start=1):
        if usage.get("model") != GPT_6_LUNA_MODEL:
            continue
        prompt_costs.append(
            (
                prompt_number,
                calculate_token_cost(
                    model=GPT_6_LUNA_MODEL,
                    input_tokens=usage.get("input_tokens"),
                    cached_input_tokens=usage.get("cached_input_tokens"),
                    cache_write_tokens=usage.get("cache_write_tokens"),
                    output_tokens=usage.get("output_tokens"),
                ),
            )
        )
    if not prompt_costs:
        return

    total_cost = (
        sum(cost.total_usd for _, cost in prompt_costs if cost is not None)
        if all(cost is not None for _, cost in prompt_costs)
        else None
    )
    st.metric(
        "GPT-6 Luna API cost",
        _format_usd(total_cost) if total_cost is not None else "unavailable",
    )
    prompt_details = ", ".join(
        (
            f"Prompt {prompt_number}: {_format_usd(cost.total_usd)} "
            f"(input {_format_usd(cost.input_usd)}, "
            f"cached {_format_usd(cost.cached_input_usd)}, "
            f"cache write {_format_usd(cost.cache_write_usd)}, "
            f"output {_format_usd(cost.output_usd)})"
            if cost is not None
            else f"Prompt {prompt_number}: unavailable"
        )
        for prompt_number, cost in prompt_costs
    )
    st.caption(f"GPT-6 Luna cost per prompt: {prompt_details}")


def _format_usd(amount: float) -> str:
    return f"${amount:.8f}"
