from __future__ import annotations

from collections.abc import Callable
import unicodedata
from html import escape
from pathlib import Path
import re

import streamlit as st

from components.image_display import render_bounded_image
from features.chemical_elements.data import (
    ensure_database,
    get_element_connections,
    get_element_inventory_properties,
    get_elements,
    get_element_wikipedia_url,
)


_SELECTED_ELEMENT_KEY = "chemical_elements_selected_atomic_number"
_SELECTED_FAMILIES_KEY = "chemical_elements_selected_families"
_BUTTON_HEIGHT_KEY = "chemical_elements_button_height"
_BUTTON_WIDTH_KEY = "chemical_elements_button_width"
_SYMBOL_FONT_SIZE_KEY = "chemical_elements_symbol_font_size"
_TABLE_SCALE_KEY = "chemical_elements_table_scale"
_ACTIVE_ELEMENT_DIALOG_KEY = "chemical_elements_active_element_dialog"
_ACTIVE_ELEMENT_TAB_KEY = "chemical_elements_active_element_tab"
_MINERAL_IMAGE_SELECTION_KEY = "chemical_elements_selected_mineral_image_id"
_MINERAL_IMAGE_NAME_KEY = "chemical_elements_selected_mineral_image_name"
_MINERAL_IMAGE_PATH_KEY = "chemical_elements_selected_mineral_image_path"
_MINERAL_IMAGE_DIRECTORY = Path(r"G:\Minerals")
_ELEMENT_DIALOG_WIDTH = 1800
_ELEMENT_CONNECTION_TABLE_HEIGHT = 680
_ELEMENT_CONNECTION_ROW_HEIGHT = 44
_MINERAL_IMAGE_MAX_SIZE = (1380, 540)
_MINERAL_IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
_SUPERSCRIPT_DIGITS = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_ISOTOPE_MASS_NUMBER_PATTERN = re.compile(r"^([A-Z][a-z]?)-(\d+)")
_HAZARD_ICONS = (
    ("Toksyczność", "toksyczność", "☠"),
    ("Łatwopalność", "łatwopalność", "🔥"),
    ("Wybuchowość", "wybuchowość", "💥"),
    ("Żrącość", "żrącość", "🧪"),
    ("Radioaktywność", "radioaktywność", "☢"),
    ("Reaktywność", "reaktywność", "⚡"),
)
_CATEGORY_STYLES = {
    "metal alkaliczny": ("alkali-metal", "#ff6b6b", "#000000"),
    "metal ziem alkalicznych": ("alkaline-earth-metal", "#ffa94d", "#000000"),
    "metal przejściowy": ("transition-metal", "#ffd43b", "#000000"),
    "metal bloku p": ("post-transition-metal", "#74c0fc", "#000000"),
    "półmetal": ("metalloid", "#8ce99a", "#000000"),
    "niemetal": ("nonmetal", "#66d9e8", "#000000"),
    "fluorowiec": ("halogen", "#da77f2", "#000000"),
    "gaz szlachetny": ("noble-gas", "#91a7ff", "#000000"),
    "lantanowiec": ("lanthanide", "#f783ac", "#000000"),
    "aktynowiec": ("actinide", "#ff922b", "#000000"),
}
_CATEGORY_LABELS = {
    "metal alkaliczny": "Metale alkaliczne",
    "metal ziem alkalicznych": "Metale ziem alkalicznych",
    "metal przejściowy": "Metale przejściowe",
    "metal bloku p": "Metale bloku p",
    "półmetal": "Półmetale",
    "niemetal": "Pozostałe niemetale",
    "fluorowiec": "Halogeny",
    "gaz szlachetny": "Gazy szlachetne",
    "lantanowiec": "Lantanowce",
    "aktynowiec": "Aktynowce",
}


def _select_element(atomic_number: int) -> None:
    st.session_state[_SELECTED_ELEMENT_KEY] = atomic_number


def _toggle_family(
    category: str,
    selection_key: str = _SELECTED_FAMILIES_KEY,
) -> None:
    selected_families = set(st.session_state.get(selection_key, ()))
    if category in selected_families:
        selected_families.remove(category)
    else:
        selected_families.add(category)
    st.session_state[selection_key] = tuple(
        family for family in _CATEGORY_LABELS if family in selected_families
    )


def _clear_family_selection(
    selection_key: str = _SELECTED_FAMILIES_KEY,
) -> None:
    st.session_state[selection_key] = ()


def _select_all_families(selection_key: str) -> None:
    st.session_state[selection_key] = tuple(_CATEGORY_LABELS)


def render_display_settings() -> tuple[int, int, int, float]:
    with st.sidebar.expander("Chemical table settings", expanded=False):
        button_height = st.slider(
            "Element button height (px)",
            min_value=28,
            max_value=512,
            value=104,
            step=2,
            key=_BUTTON_HEIGHT_KEY,
        )
        button_width = st.slider(
            "Element button width (px)",
            min_value=28,
            max_value=512,
            value=82,
            step=2,
            key=_BUTTON_WIDTH_KEY,
        )
        symbol_font_size = st.slider(
            "Element symbol font size (px)",
            min_value=8,
            max_value=72,
            value=38,
            step=1,
            key=_SYMBOL_FONT_SIZE_KEY,
        )
        table_scale = st.slider(
            "Overall table scale (%)",
            min_value=25,
            max_value=150,
            value=100,
            step=5,
            key=_TABLE_SCALE_KEY,
        )
    return button_height, button_width, symbol_font_size, table_scale / 100


def _normalize_mineral_name(name: str) -> str:
    return unicodedata.normalize("NFC", name).strip().casefold()


def _get_mineral_image_paths() -> dict[str, Path]:
    if not _MINERAL_IMAGE_DIRECTORY.is_dir():
        return {}

    modified_at_ns = _MINERAL_IMAGE_DIRECTORY.stat().st_mtime_ns
    return {
        key: Path(path)
        for key, path in _cached_mineral_image_paths(
            str(_MINERAL_IMAGE_DIRECTORY),
            modified_at_ns,
        ).items()
    }


@st.cache_data(show_spinner=False, max_entries=1)
def _cached_mineral_image_paths(
    directory: str,
    modified_at_ns: int,
) -> dict[str, str]:
    # Include the directory timestamp in the cache key to detect file additions/removals.
    image_paths = {}
    for image_path in sorted(Path(directory).iterdir()):
        if (
            not image_path.is_file()
            or image_path.suffix.casefold() not in _MINERAL_IMAGE_EXTENSIONS
        ):
            continue
        mineral_key = _normalize_mineral_name(image_path.stem)
        if mineral_key in image_paths:
            raise ValueError(
                f"Multiple mineral images match {image_path.stem!r} in "
                f"{directory}."
            )
        image_paths[mineral_key] = str(image_path)
    return image_paths


def _render_styles(
    selected_families: tuple[str, ...],
    button_height: int,
    button_width: int,
    symbol_font_size: int | None = None,
    *,
    table_scale: float = 1.0,
    quiz_mode: bool = False,
) -> None:
    atomic_number_font_size = min(button_height * 0.22, 14) * table_scale
    if symbol_font_size is None:
        symbol_font_size = min(button_height * 0.65, 38)
    symbol_font_size *= table_scale
    element_name_font_size = min(button_height * 0.16, 10) * table_scale
    button_height = round(button_height * table_scale)
    button_width = round(button_width * table_scale)
    table_width_px = button_width * 19.5
    category_rules = []
    if not quiz_mode:
        for category, (slug, background, border) in _CATEGORY_STYLES.items():
            if selected_families and category not in selected_families:
                continue
            element_selector = (
                ".st-key-chemical-periodic-table "
                f'[class*="st-key-chemical-element-{slug}-"] button'
            )
            category_rules.append(
                f"{element_selector}, {element_selector}:hover {{ "
                f"background-color: {background} !important; "
                f"border-color: {border} !important; "
                "color: #000000 !important; opacity: 1 !important; }"
            )
    category_rules = "\n".join(category_rules)
    quiz_table_rules = ""
    if quiz_mode:
        quiz_table_rules = """
        .st-key-chemical-periodic-table-canvas {
            position: relative;
        }
        .st-key-chemical-periodic-table .stButton button,
        .st-key-chemical-periodic-table .stButton button:hover {
            background-color: #ffffff !important;
            color: #ffffff !important;
        }
        .st-key-chemical-periodic-table button:disabled {
            background-color: #ffffff !important;
            color: #ffffff !important;
            opacity: 1 !important;
        }
        """
    table_selectors = (".st-key-chemical-periodic-table",)
    table_button_selector = ", ".join(
        f"{selector} .stButton" for selector in table_selectors
    )
    table_button_container_selector = ", ".join(
        f"{selector} .stButton > div:first-child"
        for selector in table_selectors
    )
    table_button_span_selector = ", ".join(
        f"{selector} .stButton > div:first-child > span"
        for selector in table_selectors
    )
    table_button_inner_span_selector = ", ".join(
        f"{selector} .stButton > div:first-child > span > span"
        for selector in table_selectors
    )
    table_button_element_selector = ", ".join(
        f"{selector} .stButton button" for selector in table_selectors
    )
    table_button_paragraph_selector = ", ".join(
        f"{selector} .stButton button p" for selector in table_selectors
    )
    table_button_first_paragraph_selector = ", ".join(
        f"{selector} .stButton button p:first-of-type"
        for selector in table_selectors
    )
    table_button_second_paragraph_selector = ", ".join(
        f"{selector} .stButton button p:nth-of-type(2)"
        for selector in table_selectors
    )
    table_button_third_paragraph_selector = ", ".join(
        f"{selector} .stButton button p:nth-of-type(3)"
        for selector in table_selectors
    )
    table_button_last_paragraph_selector = ", ".join(
        f"{selector} .stButton button p:last-of-type"
        for selector in table_selectors
    )
    table_horizontal_block_selector = ", ".join(
        f"{selector} [data-testid=\"stHorizontalBlock\"]"
        for selector in table_selectors
    )
    table_element_container_selector = ", ".join(
        f"{selector} [data-testid=\"stElementContainer\"]"
        for selector in table_selectors
    )
    table_vertical_block_selector = ", ".join(
        f"{selector} [data-testid=\"stVerticalBlock\"]"
        for selector in table_selectors
    )
    family_filter_rules = []
    if not quiz_mode:
        for category, (slug, background, border) in _CATEGORY_STYLES.items():
            filter_selector = (
                ".st-key-chemical-family-filters "
                f'[class*="st-key-chemical-family-filter-{slug}"] button'
            )
            family_filter_rules.append(
                f"{filter_selector} {{ "
                f"background-color: {background} !important; "
                f"border-color: {border} !important; }}"
            )

    table_shading_rules = ""
    if selected_families and not quiz_mode:
        table_shading_rules = """
        .st-key-chemical-periodic-table
        [class*="st-key-chemical-element-"] button,
        .st-key-chemical-periodic-table
        [class*="st-key-chemical-element-"] button:hover {
            background-color: #e5e7eb !important;
            border-color: #9ca3af !important;
            color: #6b7280 !important;
            filter: none !important;
            opacity: 1 !important;
        }
        """

    selected_filter_rules = "\n".join(
        ".st-key-chemical-family-filters "
        f'[class*="st-key-chemical-family-filter-'
        f'{_CATEGORY_STYLES[category][0]}"] button[kind="primary"] '
        "{ border: 4px solid #ffd400 !important; "
        "filter: saturate(1.5) brightness(0.88); "
        "box-shadow: inset 0 0 0 2px #ffffff, 0 3px 8px "
        "rgba(0, 0, 0, 0.35) !important; }"
        for category in selected_families
    )
    st.markdown(
        f"""
        <style>
        .st-key-chemical-periodic-table-scroll {{
            position: relative;
            width: 100% !important;
            max-width: 100% !important;
            overflow-x: auto !important;
            overflow-y: hidden;
        }}
        {table_horizontal_block_selector} {{
            gap: 0 !important;
        }}
        {table_element_container_selector} {{
            margin: 0 !important;
            padding: 0 !important;
        }}
        {table_vertical_block_selector} {{
            gap: 0 !important;
        }}
        .st-key-chemical-periodic-table {{
            width: {table_width_px:.1f}px !important;
            max-width: none !important;
            margin-left: 0 !important;
            margin-right: auto !important;
        }}
        {table_button_selector} {{
            width: 100%;
        }}
        {table_button_container_selector} {{
            display: flex;
            justify-content: center;
            width: 100%;
        }}
        {table_button_span_selector},
        {table_button_inner_span_selector} {{
            width: 100%;
        }}
        {table_button_element_selector} {{
            position: relative;
            box-sizing: border-box !important;
            width: 100% !important;
            height: {button_height}px !important;
            min-height: {button_height}px !important;
            padding: 0.25rem;
            color: #000000 !important;
            border: 3px solid #000000 !important;
            border-radius: 0 !important;
            box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.55);
        }}
        .st-key-chemical-family-filters .stButton button {{
            box-sizing: border-box !important;
            height: 2.8rem !important;
            min-height: 2.8rem !important;
            max-height: 2.8rem !important;
            padding: 0.1rem 0.15rem !important;
            border: 1px solid #000000 !important;
            border-radius: 0 !important;
            color: #000000 !important;
            font-size: 0.64rem !important;
            font-weight: 800 !important;
            line-height: 1 !important;
            white-space: normal;
            display: flex;
            align-items: center;
            justify-content: center;
        }}
        .st-key-chemical-family-filters
        .st-key-chemical_family_filters_reset button {{
            background-color: #ffffff !important;
            color: #000000 !important;
            font-weight: 800 !important;
        }}
        .st-key-chemical-family-filters {{
            gap: 0.1rem !important;
        }}
        .st-key-chemical-family-filters
        [data-testid="stMarkdownContainer"] {{
            margin-bottom: 0 !important;
        }}
        .st-key-chemical-family-filters
        [data-testid="stMarkdownContainer"] p {{
            margin: 0 0 0.65rem !important;
            font-size: 0.9rem;
            line-height: 1.1;
        }}
        .st-key-chemical-family-filters .stButton button p {{
            margin: 0 !important;
            line-height: 1 !important;
            font-weight: 800 !important;
        }}
        .st-key-chemical-family-filters
        .st-key-chemical-family-filter-alkaline-earth-metal
        .stButton button p {{
            width: 100%;
            text-align: center;
        }}
        .st-key-chemical-family-filters
        .st-key-chemical_family_filters_reset button p {{
            color: #000000 !important;
            font-weight: 800 !important;
        }}
        {table_button_paragraph_selector} {{
            position: absolute;
            margin: 0 !important;
            line-height: 1.05;
            font-weight: 700;
            white-space: normal;
        }}
        {table_button_first_paragraph_selector} {{
            top: 0.12rem;
            left: 0.2rem;
            width: 45%;
            text-align: left;
            font-size: {atomic_number_font_size:.1f}px;
            font-weight: 900;
        }}
        {table_button_second_paragraph_selector} {{
            top: 0.12rem;
            right: 0.2rem;
            width: 55%;
            text-align: right;
            font-size: {atomic_number_font_size:.1f}px;
            font-weight: 800;
            white-space: nowrap;
        }}
        {table_button_third_paragraph_selector} {{
            top: 50%;
            left: 0;
            width: 100%;
            transform: translateY(-50%);
            text-align: center;
            font-size: {symbol_font_size:.1f}px;
            font-weight: 900 !important;
            -webkit-text-stroke: 0.5px currentColor;
        }}
        {table_button_last_paragraph_selector} {{
            right: 0.1rem;
            bottom: 0.12rem;
            left: 0.1rem;
            text-align: center;
            font-size: {element_name_font_size:.1f}px;
            overflow-wrap: anywhere;
        }}
        [class*="st-key-chemical-group-index"] p,
        [class*="st-key-chemical-period-index-"] p {{
            text-align: center;
            font-weight: 700;
            font-size: 0.8rem;
            line-height: 1.1;
            margin: 0 !important;
        }}
        [class*="st-key-chemical-group-index"] {{
            border-bottom: 1px solid rgba(255, 255, 255, 0.5);
        }}
        .st-key-chemical-period-rows,
        [class*="st-key-chemical-f-block-rows"] {{
            gap: 0 !important;
        }}
        .chemical-period-number {{
            display: flex;
            width: 100%;
            height: {button_height}px;
            align-items: center;
            justify-content: center;
            font-weight: 700;
            text-align: center;
        }}
        .chemical-period-group-legend {{
            position: relative;
                width: 100%;
            height: 2.6rem;
            box-sizing: border-box;
            margin: 0 auto;
                color: #ffffff;
                font-size: 0.75rem;
                font-weight: 900;
            line-height: 1;
        }}
        .chemical-period-group-legend-period,
        .chemical-period-group-legend-group {{
            position: absolute;
            white-space: nowrap;
        }}
        .chemical-period-group-legend-period {{
            bottom: 0;
            left: 50%;
            transform: translateX(-50%);
        }}
        .chemical-period-group-legend-group {{
            top: 0.1rem;
            right: auto;
            left: calc(50% + 1.2rem);
        }}
        .chemical-f-block-label {{
            display: flex;
            min-height: 2.2rem;
            align-items: center;
            justify-content: center;
            color: #ffffff;
            font-size: {1.1 * table_scale:.2f}rem;
            font-weight: 900;
            line-height: 1.1;
            text-align: center;
        }}
        [role="dialog"]:has(.st-key-chemical-element-dialog-body) {{
            zoom: {table_scale};
        }}
        .st-key-chemical-element-dialog-body
        [data-testid="stTabs"] button {{
            font-size: 1.15rem !important;
            font-weight: 700;
        }}
        .st-key-chemical-element-dialog-body
        [data-testid="stMarkdownContainer"] p,
        .st-key-chemical-element-dialog-body
        [data-testid="stCaptionContainer"] p {{
            font-size: 1.1rem;
        }}
        .st-key-chemical-element-dialog-body [data-testid="stDataFrame"] {{
            font-size: 1.05rem;
        }}
        .st-key-chemical-mineral-inventory {{
            gap: 0 !important;
        }}
        .st-key-chemical-mineral-inventory [data-testid="stHorizontalBlock"] {{
            gap: 0 !important;
        }}
        .st-key-chemical-mineral-inventory
        [data-testid="stHorizontalBlock"]:has(.chemical-mineral-name-header) {{
            min-height: 3rem !important;
        }}
        .st-key-chemical-mineral-inventory [data-testid="stElementContainer"] {{
            margin: 0 !important;
        }}
        .st-key-chemical-mineral-inventory .stButton button {{
            width: 100%;
            height: 2.75rem !important;
            min-height: 2.75rem !important;
            padding: 0 0.35rem;
            overflow: hidden;
            justify-content: flex-start;
            text-align: left;
            white-space: nowrap;
            text-overflow: ellipsis;
        }}
        .st-key-chemical-mineral-inventory .stButton button p {{
            margin: 0 !important;
            overflow: hidden;
            white-space: nowrap;
            text-overflow: ellipsis;
        }}
        .chemical-mineral-name-header {{
            display: flex;
            height: 2.75rem;
            align-items: center;
            padding: 0 0.35rem;
            border-bottom: 2px solid #6b7280;
            margin-bottom: 4px;
            font-weight: 700;
        }}
        .chemical-mineral-data-grid {{
            display: grid;
            width: 100%;
            height: 2.75rem;
            min-width: 0;
            grid-template-columns:
                minmax(0, 1fr) minmax(0, 1.35fr) minmax(0, 1fr)
                minmax(0, 0.65fr) minmax(0, 0.7fr) minmax(0, 1fr)
                minmax(0, 2fr);
            align-items: center;
        }}
        .chemical-mineral-cell {{
            display: flex;
            height: 2.75rem;
            min-width: 0;
            align-items: center;
            box-sizing: border-box;
            overflow: hidden;
            padding: 0 0.25rem;
            border-bottom: 1px solid rgba(107, 114, 128, 0.35);
            font-size: 0.85rem;
            white-space: nowrap;
            text-overflow: ellipsis;
        }}
        .chemical-mineral-header-cell {{
            border-bottom: 2px solid #6b7280;
            font-weight: 700;
        }}
        .chemical-mineral-header-grid {{
            margin-bottom: 4px;
        }}
        .chemical-mineral-image-frame {{
            display: flex;
            width: fit-content;
            height: fit-content;
            max-width: 100%;
            max-height: 100%;
            align-items: center;
            justify-content: center;
            margin: auto;
        }}
        .chemical-mineral-image-frame img {{
            display: block;
            width: auto;
            height: auto;
            max-width: min(1380px, calc(80vw - 88px));
            max-height: min(540px, calc(80vh - 120px));
            object-fit: contain;
        }}
        [data-testid="stDialog"]:has(.chemical-mineral-image-frame) {{
            align-items: center !important;
        }}
        [data-testid="stDialog"]:has(.chemical-mineral-image-frame) > div {{
            width: fit-content !important;
            height: fit-content !important;
            max-width: min(1440px, calc(80vw - 32px)) !important;
            margin: 0 !important;
        }}
        [role="dialog"]:has(.chemical-mineral-image-frame) {{
            width: fit-content !important;
            height: fit-content !important;
            max-width: min(1440px, calc(80vw - 32px)) !important;
            max-height: min(80vh, 638px) !important;
            overflow: auto !important;
            margin: 0 auto !important;
        }}
        [role="dialog"]:has(.chemical-mineral-image-frame)
        [data-testid="stMarkdownContainer"] {{
            margin-bottom: 0 !important;
        }}
        .chemical-overview-field {{
            display: grid;
            grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
            grid-template-rows: minmax(3rem, auto);
            margin-bottom: 0.4rem;
            overflow: visible;
            border: 3px solid #000000;
            border-radius: 0;
            box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.55);
        }}
        .chemical-overview-label,
        .chemical-overview-value {{
            display: flex;
            align-items: center;
            justify-content: flex-start;
            box-sizing: border-box;
            height: auto;
            min-height: 3rem;
            min-width: 0;
            overflow: visible;
            overflow-wrap: anywhere;
            padding: 0.35rem 0.65rem;
            text-align: left;
            white-space: normal;
        }}
        .chemical-overview-label {{
            background: #25415d;
            color: #ffffff;
            font-size: 1.2rem;
            font-weight: 800;
        }}
        .chemical-overview-value {{
            background: #f4f6f8;
            color: #111827;
            font-size: 1.3rem;
            font-weight: 700;
            line-height: 1.3;
        }}
        .chemical-element-summary-card {{
            position: relative;
            display: block;
            box-sizing: border-box;
            overflow: visible;
            padding: 1rem;
            border: 3px solid #000000;
            border-radius: 0;
            box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.55);
            color: #111111;
            text-align: center;
            container-type: inline-size;
        }}
        .chemical-element-summary-metadata {{
            position: absolute;
            top: 1rem;
            right: 1.5rem;
            left: 1.5rem;
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            font-weight: 800;
            line-height: 4rem;
            white-space: nowrap;
        }}
        .chemical-element-summary-mass {{
            font-size: 2rem;
        }}
        .chemical-element-summary-number {{
            font-size: 4rem;
            line-height: 1;
        }}
        .chemical-element-summary-symbol {{
            position: absolute;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
            font-size: clamp(20rem, 56cqw, 44rem);
            font-weight: 900;
            line-height: 0.85;
        }}
        .chemical-element-summary-name {{
            position: absolute;
            right: 1rem;
            bottom: 1.5rem;
            left: 1rem;
            font-size: clamp(6rem, 16cqw, 12rem);
            font-weight: 700;
            line-height: 1.1;
            text-overflow: ellipsis;
            white-space: nowrap;
            text-align: center;
        }}
        .chemical-element-summary-info {{
            position: absolute;
            top: 5.1rem;
            right: 1.5rem;
            z-index: 2;
            display: flex;
            width: 44%;
            flex-direction: column;
            align-items: flex-end;
            gap: 0.3rem;
            text-align: right;
        }}
        .chemical-element-summary-configuration {{
            overflow-wrap: anywhere;
            font-size: clamp(2rem, 5cqw, 3.6rem);
            line-height: 1.2;
        }}
        .chemical-element-summary-valency,
        .chemical-element-summary-isotopes {{
            font-size: clamp(2rem, 5cqw, 3.6rem);
            line-height: 1.2;
        }}
        .chemical-element-summary-valency {{
            font-weight: 700;
        }}
        .chemical-element-summary-hazards {{
            display: flex;
            flex-direction: row;
            flex-wrap: nowrap;
            align-items: center;
            justify-content: flex-end;
            gap: 0.15rem;
        }}
        .chemical-element-hazard-icon {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            font-size: clamp(2rem, 5cqw, 4rem) !important;
            font-weight: 700;
            line-height: 1;
            text-shadow: 0 0 0.2px currentColor;
            -webkit-text-stroke: 0.2px currentColor;
            filter: contrast(1.05) saturate(1.05);
            cursor: help;
        }}
        .chemical-element-summary-tooltip {{
            cursor: help;
        }}
        .chemical-element-summary-metadata
        .chemical-element-summary-tooltip,
        .chemical-element-summary-info
        .chemical-element-summary-tooltip,
        .chemical-element-summary-hazards
        .chemical-element-summary-tooltip {{
            position: relative;
        }}
        .chemical-element-summary-tooltip::after {{
            position: absolute;
            bottom: calc(100% + 0.65rem);
            left: 50%;
            z-index: 10000;
            width: max-content;
            max-width: min(30rem, calc(100vw - 2rem));
            padding: 0.75rem 1rem;
            transform: translateX(-50%);
            border: 1px solid #ffffff;
            background: #111827;
            box-shadow: 0 2px 8px rgba(0, 0, 0, 0.3);
            color: #ffffff;
            content: attr(data-tooltip);
            font-size: 1.1rem;
            font-weight: 700;
            line-height: 1.35;
            text-align: left;
            white-space: normal;
            opacity: 0;
            visibility: hidden;
            pointer-events: none;
        }}
        .chemical-element-summary-tooltip:hover::after,
        .chemical-element-summary-tooltip:focus-visible::after {{
            opacity: 1;
            visibility: visible;
        }}
        .chemical-element-summary-metadata
        .chemical-element-summary-tooltip::after {{
            top: calc(100% + 0.5rem);
            bottom: auto;
        }}
        .chemical-element-hazard-present {{
            color: #b91c1c;
        }}
        .chemical-element-hazard-absent {{
            filter: grayscale(1);
            opacity: 0.38;
        }}
        .chemical-element-hazard-unknown {{
            opacity: 0.45;
        }}
        {table_shading_rules}
        {category_rules}
        {quiz_table_rules}
        {"\n".join(family_filter_rules)}
        {selected_filter_rules}
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_family_filters() -> tuple[str, ...]:
    selected_families = tuple(
        st.session_state.get(_SELECTED_FAMILIES_KEY, ())
    )
    _render_family_filter_controls(
        selected_families,
        selection_key=_SELECTED_FAMILIES_KEY,
        button_key_prefix="chemical_family_filter",
        in_sidebar=True,
        select_all=False,
    )
    return selected_families


def get_quiz_selected_families(
    selection_key: str,
    initialized_key: str,
) -> tuple[str, ...]:
    if not st.session_state.get(initialized_key):
        st.session_state[selection_key] = ()
        st.session_state[initialized_key] = True
    selected_families = set(
        st.session_state.get(selection_key, ())
    )
    return tuple(
        family for family in _CATEGORY_LABELS if family in selected_families
    )


def _render_family_filter_controls(
    selected_families: tuple[str, ...],
    *,
    selection_key: str,
    button_key_prefix: str,
    in_sidebar: bool,
    select_all: bool,
    elements: tuple[dict[str, object], ...] = (),
    family_selection_initialized_key: str | None = None,
    question_count_key: str | None = None,
    question_count_default: int = 20,
) -> None:
    if select_all and (
        family_selection_initialized_key is None
        or question_count_key is None
    ):
        raise ValueError("Quiz family filters require quiz state keys.")

    container = st.sidebar.container if in_sidebar else st.container
    with container(key="chemical-family-filters"):
        st.markdown("**Families**")
        categories = tuple(_CATEGORY_LABELS.items())
        for row_start in range(0, len(categories), 2):
            columns = st.columns(2, gap="small")
            for column, (category, label) in zip(
                columns,
                categories[row_start : row_start + 2],
            ):
                slug = _CATEGORY_STYLES[category][0]
                with column:
                    with st.container(
                        key=f"chemical-family-filter-{slug}"
                    ):
                        st.button(
                            label,
                            key=f"{button_key_prefix}_{slug}",
                            type=(
                                "primary"
                                if category in selected_families
                                else "secondary"
                            ),
                            use_container_width=True,
                            on_click=(
                                _toggle_quiz_family
                                if select_all
                                else _toggle_family
                            ),
                            args=(
                                (
                                    category,
                                    selection_key,
                                    family_selection_initialized_key,
                                    elements,
                                    question_count_key,
                                    question_count_default,
                                )
                                if select_all
                                else (category, selection_key)
                            ),
                        )
        st.button(
            "Select all" if select_all else "Clear selection",
            key=(
                "chemical_quiz_family_filters_select_all"
                if select_all
                else "chemical_family_filters_reset"
            ),
            on_click=(
                _select_all_quiz_families
                if select_all
                else _clear_family_selection
            ),
            args=(
                (
                    selection_key,
                    family_selection_initialized_key,
                    elements,
                    question_count_key,
                    question_count_default,
                )
                if select_all
                else (selection_key,)
            ),
            use_container_width=True,
            disabled=select_all and len(selected_families) == len(_CATEGORY_LABELS),
        )


def _element_category(element: dict[str, object]) -> str:
    return str(element.get("kategoria") or "")


def filter_elements_by_families(
    elements: tuple[dict[str, object], ...],
    selected_families: tuple[str, ...],
) -> tuple[dict[str, object], ...]:
    if not selected_families:
        return ()
    selected_family_set = set(selected_families)
    return tuple(
        element
        for element in elements
        if _element_category(element) in selected_family_set
    )


def _update_quiz_question_count_after_family_change(
    previous_families: tuple[str, ...],
    elements: tuple[dict[str, object], ...],
    selection_key: str,
    initialized_key: str,
    question_count_key: str,
    question_count_default: int,
) -> None:
    selected_families = get_quiz_selected_families(
        selection_key,
        initialized_key,
    )
    previous_count = len(filter_elements_by_families(elements, previous_families))
    available_count = len(filter_elements_by_families(elements, selected_families))
    if available_count == 0:
        return

    question_count = st.session_state.get(question_count_key)
    if (
        type(question_count) is not int
        or question_count < 1
        or question_count > available_count
        or previous_count == 0
        or question_count >= previous_count
    ):
        st.session_state[question_count_key] = min(
            question_count_default,
            available_count,
        )


def _toggle_quiz_family(
    category: str,
    selection_key: str,
    initialized_key: str | None,
    elements: tuple[dict[str, object], ...],
    question_count_key: str | None,
    question_count_default: int,
) -> None:
    if initialized_key is None or question_count_key is None:
        raise ValueError("Quiz family filters require quiz state keys.")
    previous_families = get_quiz_selected_families(
        selection_key,
        initialized_key,
    )
    _toggle_family(category, selection_key)
    _update_quiz_question_count_after_family_change(
        previous_families,
        elements,
        selection_key,
        initialized_key,
        question_count_key,
        question_count_default,
    )


def _select_all_quiz_families(
    selection_key: str,
    initialized_key: str | None,
    elements: tuple[dict[str, object], ...],
    question_count_key: str | None,
    question_count_default: int,
) -> None:
    if initialized_key is None or question_count_key is None:
        raise ValueError("Quiz family filters require quiz state keys.")
    previous_families = get_quiz_selected_families(
        selection_key,
        initialized_key,
    )
    _select_all_families(selection_key)
    _update_quiz_question_count_after_family_change(
        previous_families,
        elements,
        selection_key,
        initialized_key,
        question_count_key,
        question_count_default,
    )


def notify_if_quiz_question_limit_reached(
    question_count_key: str,
    available_count: int,
) -> None:
    question_count = st.session_state.get(question_count_key)
    if type(question_count) is int and question_count >= available_count:
        st.toast(
            "There are no more questions within the selected pool.",
            icon="ℹ️",
            duration=3,
        )


def render_quiz_family_filters(
    elements: tuple[dict[str, object], ...],
    *,
    selection_key: str,
    initialized_key: str,
    question_count_key: str,
    in_sidebar: bool = False,
    question_count_default: int = 20,
) -> tuple[dict[str, object], ...]:
    selected_families = get_quiz_selected_families(
        selection_key,
        initialized_key,
    )
    st.markdown(
        """
        <style>
        .st-key-chemical-family-filters
        [class*="st-key-chemical_quiz_family_filter_"]
        button[kind="primary"] {
            background-color: #35c76f !important;
            border: 4px solid #000000 !important;
            color: #111111 !important;
        }
        .st-key-chemical-family-filters
        [class*="st-key-chemical_quiz_family_filter_"]
        button[kind="primary"]:hover {
            background-color: #2fb665 !important;
            border-color: #111111 !important;
            color: #111111 !important;
        }
        .st-key-chemical-family-filters
        .st-key-chemical_quiz_family_filters_select_all button,
        .st-key-chemical-family-filters
        .st-key-chemical_quiz_family_filters_select_all button:hover {
            background-color: #ffffff !important;
            border: 2px solid #000000 !important;
            color: #000000 !important;
        }
        .st-key-chemical-family-filters
        .st-key-chemical_quiz_family_filters_select_all button p {
            color: #000000 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    _render_family_filter_controls(
        selected_families,
        selection_key=selection_key,
        button_key_prefix="chemical_quiz_family_filter",
        in_sidebar=in_sidebar,
        select_all=True,
        elements=elements,
        family_selection_initialized_key=initialized_key,
        question_count_key=question_count_key,
        question_count_default=question_count_default,
    )
    quiz_elements = filter_elements_by_families(elements, selected_families)
    message = None
    if not quiz_elements:
        message = "Select at least one family, or use Select all."
    elif len(quiz_elements) < question_count_default:
        message = (
            f"Only {len(quiz_elements)} elements are available in the "
            "selected families; this is the maximum number of questions."
        )
    if message:
        if in_sidebar:
            st.sidebar.info(message)
        else:
            st.info(message)
    return quiz_elements


def _render_element_button(
    element: dict[str, object],
    *,
    quiz_mode: bool = False,
    quiz_locked: bool = False,
    on_element_click: Callable[[int], None] | None = None,
) -> bool:
    atomic_number = int(element["Z"])
    category = _element_category(element)
    slug = _CATEGORY_STYLES.get(category, ("other", "#e5e7eb", "#6b7280"))[0]
    container_key = (
        f"chemical-quiz-element-{atomic_number}"
        if quiz_mode
        else f"chemical-element-{slug}-{atomic_number}"
    )
    atomic_mass_value = element.get("masa_atomowa_u")
    atomic_mass = (
        "" if atomic_mass_value is None else str(atomic_mass_value).strip()
    )
    atomic_mass_label = f"{float(atomic_mass):.2f}" if atomic_mass else "—"
    button_label = (
        ""
        if quiz_mode
        else (
            f"**{atomic_number}**\n\n"
            f"**{atomic_mass_label}**\n\n"
            f"**{element['symbol']}**\n\n"
            f"{element['nazwa_pl']}"
        )
    )
    click_handler = on_element_click if quiz_mode else _select_element
    with st.container(
        key=container_key
    ):
        return st.button(
            button_label,
            key=(
                f"chemical-quiz-button-{atomic_number}"
                if quiz_mode
                else f"chemical_elements_element_{atomic_number}"
            ),
            help=None if quiz_mode else str(element["nazwa_pl"]),
            type="secondary",
            disabled=quiz_locked,
            use_container_width=True,
            on_click=click_handler,
            args=(atomic_number,),
        )


def build_periodic_table_layout(
    elements: tuple[dict[str, object], ...],
) -> tuple[
    dict[tuple[int, int], dict[str, object]],
    tuple[dict[str, object], ...],
    tuple[dict[str, object], ...],
]:
    positions: dict[tuple[int, int], dict[str, object]] = {}
    lanthanides = []
    actinides = []
    for element in elements:
        period = int(element["okres"])
        group = element["grupa"]
        category = _element_category(element)
        atomic_number = int(element["Z"])
        if group is not None:
            positions[(period, int(group))] = element
        elif category == "lantanowiec":
            if atomic_number == 57:
                positions[(period, 3)] = element
            else:
                lanthanides.append(element)
        elif category == "aktynowiec":
            if atomic_number == 89:
                positions[(period, 3)] = element
            else:
                actinides.append(element)
    return positions, tuple(lanthanides), tuple(actinides)


def _render_periodic_table(
    elements: tuple[dict[str, object], ...],
    *,
    quiz_mode: bool = False,
    quiz_locked: bool = False,
    on_element_click: Callable[[int], None] | None = None,
) -> int | None:
    positions, lanthanides, actinides = build_periodic_table_layout(elements)

    column_widths = [1.5] + [1.0] * 18
    clicked_atomic_number = None
    with st.container(key="chemical-periodic-table"):
        with st.container(key="chemical-group-index-main"):
            group_columns = st.columns(column_widths, gap=None)
            group_columns[0].markdown(
                '<div class="chemical-period-group-legend">'
                '<span class="chemical-period-group-legend-period">'
                'Okres</span>'
                '<span class="chemical-period-group-legend-group">'
                'Grupa</span></div>',
                unsafe_allow_html=True,
            )
            for group, column in enumerate(group_columns[1:], start=1):
                column.caption(str(group))

        with st.container(key="chemical-period-rows"):
            for period in range(1, 8):
                period_columns = st.columns(column_widths, gap=None)
                period_columns[0].markdown(
                    f'<div class="chemical-period-number">{period}</div>',
                    unsafe_allow_html=True,
                )
                for group in range(1, 19):
                    element = positions.get((period, group))
                    if element is not None:
                        with period_columns[group]:
                            if _render_element_button(
                                element,
                                quiz_mode=quiz_mode,
                                quiz_locked=quiz_locked,
                                on_element_click=on_element_click,
                            ):
                                clicked_atomic_number = int(element["Z"])

        with st.container(key="chemical-f-block-rows"):
            for label_key, label, series in (
                ("lanthanides", "Lantanowce", lanthanides),
                ("actinides", "Aktynowce", actinides),
            ):
                with st.container(
                    key=f"chemical-group-index-{label_key}"
                ):
                    group_columns = st.columns(column_widths, gap=None)
                    for group, column in enumerate(group_columns[1:], start=1):
                        column.caption(str(group))
                series_columns = st.columns(column_widths, gap=None)
                if not quiz_mode:
                    series_columns[0].markdown(
                        f'<div class="chemical-f-block-label">'
                        f'{escape(label)}</div>',
                        unsafe_allow_html=True,
                    )
                for group, element in enumerate(series, start=4):
                    with series_columns[group]:
                        if _render_element_button(
                            element,
                            quiz_mode=quiz_mode,
                            quiz_locked=quiz_locked,
                            on_element_click=on_element_click,
                        ):
                            clicked_atomic_number = int(element["Z"])
    return clicked_atomic_number


def render_quiz_periodic_table(
    elements: tuple[dict[str, object], ...],
    *,
    button_height: int = 104,
    button_width: int = 82,
    symbol_font_size: int | None = None,
    table_scale: float = 1.0,
    on_element_click: Callable[[int], None] | None = None,
    quiz_locked: bool = False,
    highlighted_number: int | None = None,
    render_overlay: Callable[[], None] | None = None,
) -> None:
    _render_styles(
        (),
        button_height,
        button_width,
        symbol_font_size,
        table_scale=table_scale,
        quiz_mode=True,
    )
    if highlighted_number is not None:
        highlighted_rule = f"""
        <style>
        .st-key-chemical-periodic-table
        .st-key-chemical-quiz-element-{highlighted_number}
        .stButton button,
        .st-key-chemical-periodic-table
        .st-key-chemical-quiz-element-{highlighted_number}
        .stButton button:hover,
        .st-key-chemical-periodic-table
        .st-key-chemical-quiz-element-{highlighted_number}
        .stButton button:disabled {{
            box-sizing: border-box !important;
            background-color: #34a853 !important;
            border: 4px solid #000000 !important;
            box-shadow: 0 0 0 2px #ffffff, 0 0 0 4px #000000 !important;
            opacity: 1 !important;
            filter: none !important;
        }}
        </style>
        """
        st.markdown(highlighted_rule, unsafe_allow_html=True)
    with st.container(key="chemical-periodic-table-scroll"):
        with st.container(key="chemical-periodic-table-canvas"):
            _render_periodic_table(
                elements,
                quiz_mode=True,
                quiz_locked=quiz_locked,
                on_element_click=on_element_click,
            )
            if render_overlay is not None:
                render_overlay()


def _format_value(value: object) -> str:
    return "Not recorded" if value is None or value == "" else str(value)


def _format_overview_value(
    value: object,
    *,
    hide_polish_unknowns: bool = False,
) -> str | None:
    formatted_value = _format_value(value)
    normalized_value = formatted_value.strip().casefold()
    if hide_polish_unknowns and normalized_value in {"brak danych", "nieznany"}:
        return None
    if normalized_value == "not recorded":
        return "n/a"
    return formatted_value


def _is_recorded_value(value: object) -> bool:
    normalized_value = str(value or "").strip().casefold()
    return normalized_value not in {"", "not recorded"}


def _is_known_since_antiquity(value: object) -> bool:
    normalized_value = str(value or "").casefold()
    return any(
        marker in normalized_value
        for marker in ("ancient", "antiquity", "starożyt", "starozyt")
    )


def _parse_hazard_value(value: str) -> tuple[str, str]:
    if not value.strip():
        return "unknown", ""

    status, separator, details = value.partition(";")
    normalized_status = status.strip().casefold()
    if normalized_status.startswith(("tak", "yes")):
        state = "present"
        detail = (
            details.strip()
            if separator
            else status[3:].strip(" \t:,-()")
        )
    elif normalized_status.startswith("nie"):
        state = "absent"
        detail = (
            details.strip()
            if separator
            else status[3:].strip(" \t:,-()")
        )
    else:
        state = "unknown"
        detail = value.strip()
    return state, detail


def _format_isotope(
    isotope: dict[str, object],
    element_symbol: str,
) -> tuple[int, str]:
    isotope_name = str(isotope.get("izotop") or "")
    match = _ISOTOPE_MASS_NUMBER_PATTERN.match(isotope_name)
    if match is None:
        raise ValueError(
            f"Could not read the isotope mass number from {isotope_name!r}."
        )
    isotope_symbol, mass_number_text = match.groups()
    if isotope_symbol != element_symbol:
        raise ValueError(
            f"Isotope {isotope_name!r} does not match element "
            f"{element_symbol!r}."
        )
    mass_number = int(mass_number_text)
    return mass_number, f"{mass_number_text.translate(_SUPERSCRIPT_DIGITS)}{element_symbol}"


def _render_element_summary(
    element: dict[str, object],
    inventory_properties: dict[str, str],
    isotopes: tuple[dict[str, object], ...],
) -> None:
    atomic_number = int(element["Z"])
    symbol = str(element["symbol"])
    name = str(element["nazwa_pl"])
    atomic_mass = _format_value(element.get("masa_atomowa_u"))
    if atomic_mass != "Not recorded":
        atomic_mass = f"{atomic_mass}u"

    category = _element_category(element)
    background = _CATEGORY_STYLES.get(
        category,
        ("other", "#e5e7eb", "#6b7280"),
    )[1]
    isotope_labels = tuple(
        formatted_isotope
        for _, formatted_isotope in sorted(
            _format_isotope(isotope, symbol) for isotope in isotopes
        )
    )
    isotope_row = (
        '<div class="chemical-element-summary-isotopes '
        'chemical-element-summary-tooltip" '
        'data-tooltip="Izotopy" aria-label="Izotopy" tabindex="0">'
        f'{escape(", ".join(isotope_labels))}</div>'
        if isotope_labels
        else ""
    )

    hazard_icons = []
    for label, property_name, icon in _HAZARD_ICONS:
        state, detail = _parse_hazard_value(
            inventory_properties.get(property_name, "")
        )
        if state != "present":
            continue
        tooltip = f"{label} - {detail}" if detail else label
        escaped_tooltip = escape(tooltip, quote=True)
        hazard_icons.append(
            f'<span class="chemical-element-hazard-icon '
            f'chemical-element-hazard-present '
            f'chemical-element-summary-tooltip" '
            f'data-tooltip="{escaped_tooltip}" '
            f'aria-label="{escaped_tooltip}" role="img" tabindex="0">'
            f"{icon}</span>"
        )

    synthetic_value = str(element.get("syntetyczny") or "")
    synthetic_state, synthetic_detail = _parse_hazard_value(synthetic_value)
    if synthetic_state == "present" or synthetic_value.strip().casefold() in {
        "true",
        "1",
        "synthetic",
        "syntetyczny",
    }:
        synthetic_tooltip = (
            f"Syntetyczny - {synthetic_detail}"
            if synthetic_detail
            else "Syntetyczny"
        )
        escaped_synthetic_tooltip = escape(synthetic_tooltip, quote=True)
        hazard_icons.append(
            '<span class="chemical-element-hazard-icon '
            'chemical-element-hazard-present '
            'chemical-element-summary-tooltip" '
            f'data-tooltip="{escaped_synthetic_tooltip}" '
            f'aria-label="{escaped_synthetic_tooltip}" '
            'role="img" tabindex="0">⚗</span>'
        )

    valency = _format_value(inventory_properties.get("wartościowość"))
    show_valency = not (
        category == "gaz szlachetny"
        and valency.strip().replace(",", ".") in {"0", "0.0"}
    )
    escaped_valency = escape(valency)
    valency_row = (
        '<div class="chemical-element-summary-valency '
        'chemical-element-summary-tooltip" '
        'data-tooltip="Wartościowość" aria-label="Wartościowość" '
        f'tabindex="0">{escaped_valency}</div>'
        if show_valency
        else ""
    )
    configuration = _format_value(
        inventory_properties.get("konfiguracja elektronowa")
    )
    escaped_configuration = escape(configuration)
    st.markdown(
        f'<div class="chemical-element-summary-card" '
        f'style="width:100%;height:760px;'
        f'background-color:{background}">'
        f'<div class="chemical-element-summary-metadata">'
        f'<span class="chemical-element-summary-number '
        f'chemical-element-summary-tooltip" '
        f'data-tooltip="Liczba atomowa" aria-label="Liczba atomowa" '
        f'tabindex="0">{atomic_number}</span>'
        f'<span class="chemical-element-summary-mass '
        f'chemical-element-summary-tooltip" '
        f'data-tooltip="Masa atomowa" aria-label="Masa atomowa" '
        f'tabindex="0">{escape(atomic_mass)}</span></div>'
        f'<div class="chemical-element-summary-symbol">{escape(symbol)}</div>'
        f'<div class="chemical-element-summary-name">{escape(name)}</div>'
        f'<div class="chemical-element-summary-info">'
        f'<div class="chemical-element-summary-configuration '
        f'chemical-element-summary-tooltip" '
        f'data-tooltip="Skrócona konfiguracja elektronowa" '
        f'aria-label="Skrócona konfiguracja elektronowa" tabindex="0">'
        f'{escaped_configuration}</div>'
        f"{valency_row}"
        f"{isotope_row}"
        f'<div class="chemical-element-summary-hazards" '
        f'aria-label="Element safety indicators">'
        f'{"".join(hazard_icons)}</div></div>'
        "</div>",
        unsafe_allow_html=True,
    )


def _render_overview(
    element: dict[str, object],
) -> None:
    discoverer = element.get("odkrywca")
    left_properties = [
        ("Łacińska nazwa", element.get("nazwa_lac")),
        ("Angielska nazwa", element.get("nazwa_en")),
        ("Blok", element.get("blok")),
        ("Elektroujemność", element.get("elektroujemnosc")),
        ("Temperatura topnienia (°C)", element.get("t_topnienia_C")),
        ("Temperatura wrzenia (°C)", element.get("t_wrzenia_C")),
        ("Gęstość (g/cm³)", element.get("gestosc_g_cm3")),
        ("Rok odkrycia", element.get("rok_odkrycia")),
    ]
    if _is_recorded_value(discoverer) and not _is_known_since_antiquity(
        discoverer
    ):
        left_properties.append(("Odkrywca", discoverer))
    biological_role = element.get("rola_biologiczna")
    if _is_recorded_value(biological_role):
        left_properties.append(("Rola biologiczna", biological_role))

    category = _CATEGORY_LABELS.get(
        str(element.get("kategoria")),
        element.get("kategoria"),
    )
    right_properties = [
        ("Okres", element.get("okres")),
        ("Grupa", element.get("grupa")),
        ("Charakter", element.get("charakter")),
        ("Kategoria", category),
        ("Nazwa grupy", element.get("nazwa_grupy")),
        ("Kolor", element.get("barwa")),
    ]
    flame_color = element.get("barwa_plomienia")
    if _is_recorded_value(flame_color):
        right_properties.append(("Barwa płomienia", flame_color))
    right_properties.append(
        ("Stan skupienia w 20°C", element.get("stan_skupienia_20C"))
    )

    columns = st.columns(2)
    for column, properties, side in zip(
        columns,
        (left_properties, right_properties),
        ("left", "right"),
    ):
        with column:
            for label, value in properties:
                formatted_value = _format_overview_value(
                    value,
                    hide_polish_unknowns=side == "right",
                )
                if formatted_value is None:
                    continue
                st.markdown(
                    '<div class="chemical-overview-field">'
                    f'<div class="chemical-overview-label" '
                    f'title="{escape(label, quote=True)}">{escape(label)}</div>'
                    f'<div class="chemical-overview-value" '
                    f'title="{escape(formatted_value, quote=True)}">'
                    f'{escape(formatted_value)}</div>'
                    "</div>",
                    unsafe_allow_html=True,
                )


def _render_records(
    records: tuple[dict[str, object], ...],
    empty_message: str,
    *,
    hidden_columns: frozenset[str] = frozenset(),
    table_height: int | None = None,
) -> None:
    display_records = tuple(
        {
            column: value
            for column, value in record.items()
            if column != "id" and column not in hidden_columns
        }
        for record in records
    )
    if display_records:
        if table_height is not None:
            st.dataframe(
                display_records,
                hide_index=True,
                use_container_width=True,
                height=table_height,
                row_height=_ELEMENT_CONNECTION_ROW_HEIGHT,
            )
        else:
            st.dataframe(
                display_records,
                hide_index=True,
                use_container_width=True,
                row_height=_ELEMENT_CONNECTION_ROW_HEIGHT,
            )
    else:
        st.caption(empty_message)


def _render_mineral_inventory(
    minerals: tuple[dict[str, object], ...],
) -> None:
    if not minerals:
        st.caption("Brak zarejestrowanych minerałów ani rud dla tego pierwiastka.")
        return

    image_paths = _get_mineral_image_paths()
    detail_columns = (
        "wzor",
        "typ",
        "barwa",
        "twardosc_mohsa",
        "surowiec_dla",
        "pierwiastki",
        "uwagi",
    )
    column_widths = [2.4, 7.6]
    with st.container(
        height=_ELEMENT_CONNECTION_TABLE_HEIGHT,
        key="chemical-mineral-inventory",
    ):
        name_header, details_header = st.columns(column_widths, gap=None)
        with name_header:
            st.markdown(
                '<div class="chemical-mineral-name-header">nazwa</div>',
                unsafe_allow_html=True,
            )
        with details_header:
            header_cells = "".join(
                '<div class="chemical-mineral-cell '
                f'chemical-mineral-header-cell" title="{escape(column, quote=True)}">'
                f"{escape(column)}</div>"
                for column in detail_columns
            )
            st.markdown(
                '<div class="chemical-mineral-data-grid '
                f'chemical-mineral-header-grid">{header_cells}</div>',
                unsafe_allow_html=True,
            )

        for mineral in minerals:
            mineral_id = int(mineral["id"])
            mineral_name = str(mineral["nazwa"])
            name_column, details_column = st.columns(column_widths, gap=None)
            with name_column:
                if st.button(
                    mineral_name,
                    key=f"chemical_mineral_image_{mineral_id}",
                    help=f"Pokaż zdjęcie minerału: {mineral_name}",
                ):
                    st.session_state[_ACTIVE_ELEMENT_TAB_KEY] = "Minerals"
                    st.session_state[_MINERAL_IMAGE_SELECTION_KEY] = mineral_id
                    st.session_state[_MINERAL_IMAGE_NAME_KEY] = mineral_name
                    image_path = image_paths.get(
                        _normalize_mineral_name(mineral_name)
                    )
                    st.session_state[_MINERAL_IMAGE_PATH_KEY] = (
                        str(image_path) if image_path is not None else None
                    )
                    st.rerun(scope="app")
            with details_column:
                detail_cells = []
                for column in detail_columns:
                    value = _format_value(mineral.get(column))
                    detail_cells.append(
                        '<div class="chemical-mineral-cell" '
                        f'title="{escape(value, quote=True)}">'
                        f"{escape(value)}</div>"
                    )
                st.markdown(
                    '<div class="chemical-mineral-data-grid">'
                    f'{"".join(detail_cells)}</div>',
                    unsafe_allow_html=True,
                )


def _render_interesting_facts(element: dict[str, object]) -> None:
    value = element.get("ciekawostka")
    facts = (
        tuple(fact.strip() for fact in str(value).split(";") if fact.strip())
        if value
        else ()
    )
    if facts:
        st.markdown("\n".join(f"- {fact}" for fact in facts))
    else:
        st.caption("Brak zapisanych ciekawostek dotyczących tego pierwiastka.")


def _render_selected_element(
    element: dict[str, object],
    connections: dict[str, tuple[dict[str, object], ...]],
    inventory_properties: dict[str, str],
) -> None:
    tab_labels = {
        "Overview": "Ogólne",
        "Interesting facts": "Ciekawostki",
        "Applications": "Zastosowania",
        "Compounds": "Związki chemiczne",
        "Minerals": "Minerały",
        "Alloys": "Stopy",
        "Isotopes": "Izotopy",
        "Notable records": "Rekordy",
    }
    active_tab = str(st.session_state.get(_ACTIVE_ELEMENT_TAB_KEY, "Overview"))
    tabs = st.tabs(
        list(tab_labels.values()),
        default=tab_labels.get(active_tab, "Ogólne"),
        on_change="rerun",
    )
    with tabs[0]:
        if tabs[0].open:
            summary_column, details_column = st.columns([1, 2], gap="medium")
            with summary_column:
                _render_element_summary(
                    element,
                    inventory_properties,
                    connections["isotopes"],
                )
            with details_column:
                with st.container(
                    height=760,
                    key="chemical-element-overview-scroll",
                ):
                    _render_overview(element)
    with tabs[1]:
        _render_interesting_facts(element)
    with tabs[2]:
        _render_records(
            connections["applications"],
            "Brak zarejestrowanych zastosowań tego pierwiastka.",
            hidden_columns=frozenset({"Z", "symbol", "pierwiastek"}),
        )
    with tabs[3]:
        _render_records(
            connections["compounds"],
            "Brak zarejestrowanych związków tego pierwiastka.",
            table_height=_ELEMENT_CONNECTION_TABLE_HEIGHT,
        )
    with tabs[4]:
        _render_mineral_inventory(connections["minerals"])
    with tabs[5]:
        _render_records(
            connections["alloys"],
            "Brak zarejestrowanych stopów tego pierwiastka.",
            table_height=_ELEMENT_CONNECTION_TABLE_HEIGHT,
        )
    with tabs[6]:
        _render_records(
            connections["isotopes"],
            "Brak informacji o izotopach tego pierwiastka.",
            hidden_columns=frozenset({"Z"}),
        )
    with tabs[7]:
        _render_records(
            connections["records"],
            "Brak rekordów dotyczących tego pierwiastka.",
            hidden_columns=frozenset({"Z", "symbol", "pierwiastek"}),
        )


def _dismiss_element_dialog() -> None:
    st.session_state.pop(_ACTIVE_ELEMENT_DIALOG_KEY, None)
    st.session_state.pop(_ACTIVE_ELEMENT_TAB_KEY, None)
    st.session_state.pop(_MINERAL_IMAGE_SELECTION_KEY, None)
    st.session_state.pop(_MINERAL_IMAGE_NAME_KEY, None)
    st.session_state.pop(_MINERAL_IMAGE_PATH_KEY, None)


def _dismiss_mineral_image_dialog() -> None:
    st.session_state.pop(_MINERAL_IMAGE_SELECTION_KEY, None)
    st.session_state.pop(_MINERAL_IMAGE_NAME_KEY, None)
    st.session_state.pop(_MINERAL_IMAGE_PATH_KEY, None)
    st.session_state[_ACTIVE_ELEMENT_TAB_KEY] = "Minerals"


def _show_mineral_image_dialog(
    mineral_name: str,
    image_path: Path | None,
) -> None:
    @st.dialog(
        mineral_name,
        width=_ELEMENT_DIALOG_WIDTH,
        dismissible=True,
        on_dismiss=_dismiss_mineral_image_dialog,
    )
    def show_mineral_image() -> None:
        if image_path is None:
            st.error(
                f"Nie znaleziono zdjęcia minerału {mineral_name} w "
                f"{_MINERAL_IMAGE_DIRECTORY}."
            )
        else:
            render_bounded_image(
                image_path,
                f"Minerał: {mineral_name}",
                frame_class="chemical-mineral-image-frame",
                error_prefix=(
                    f"Nie można przygotować zdjęcia minerału {mineral_name}"
                ),
                max_size=_MINERAL_IMAGE_MAX_SIZE,
            )

    show_mineral_image()


def _show_element_dialog(
    element: dict[str, object],
    *,
    on_dismiss: Callable[[], None] | None = None,
    render_footer: Callable[[], None] | None = None,
) -> None:
    atomic_number_value = int(element["Z"])
    atomic_number = str(element["Z"]).translate(_SUPERSCRIPT_DIGITS)
    wikipedia_url = get_element_wikipedia_url(atomic_number_value)
    title = (
        f"{atomic_number}{element['symbol']} - {element['nazwa_pl']} - "
        f"[Link do Wikipedii]({wikipedia_url})"
    )

    def handle_dismiss() -> None:
        _dismiss_element_dialog()
        if on_dismiss is not None:
            on_dismiss()

    @st.dialog(
        title,
        width=_ELEMENT_DIALOG_WIDTH,
        dismissible=render_footer is None,
        on_dismiss=handle_dismiss,
    )
    def show_element_details() -> None:
        connections = get_element_connections(atomic_number_value)
        inventory_properties = dict(
            get_element_inventory_properties(atomic_number_value)
        )
        with st.container(height=850, key="chemical-element-dialog-body"):
            _render_selected_element(
                element,
                connections,
                inventory_properties,
            )
        if render_footer is not None:
            render_footer()

    show_element_details()


def show_element_dialog(
    element: dict[str, object],
    *,
    on_dismiss: Callable[[], None] | None = None,
    render_footer: Callable[[], None] | None = None,
) -> None:
    _show_element_dialog(
        element,
        on_dismiss=on_dismiss,
        render_footer=render_footer,
    )


def render() -> None:
    ensure_database()
    elements = get_elements()
    if not elements:
        raise ValueError("The chemical-elements database contains no elements.")

    selected_atomic_number = st.session_state.get(_SELECTED_ELEMENT_KEY)
    element_by_number = {int(element["Z"]): element for element in elements}
    if selected_atomic_number not in element_by_number:
        selected_atomic_number = None
        st.session_state.pop(_SELECTED_ELEMENT_KEY, None)
        st.session_state.pop(_ACTIVE_ELEMENT_DIALOG_KEY, None)
        st.session_state.pop(_ACTIVE_ELEMENT_TAB_KEY, None)
        st.session_state.pop(_MINERAL_IMAGE_SELECTION_KEY, None)
        st.session_state.pop(_MINERAL_IMAGE_NAME_KEY, None)
        st.session_state.pop(_MINERAL_IMAGE_PATH_KEY, None)

    selected_families = render_family_filters()
    (
        button_height,
        button_width,
        symbol_font_size,
        table_scale,
    ) = render_display_settings()
    _render_styles(
        selected_families,
        button_height,
        button_width,
        symbol_font_size,
        table_scale=table_scale,
    )
    with st.container(key="chemical-periodic-table-scroll"):
        with st.container(key="chemical-periodic-table-canvas"):
            clicked_atomic_number = _render_periodic_table(
                elements,
            )
    if clicked_atomic_number is not None:
        st.session_state[_ACTIVE_ELEMENT_DIALOG_KEY] = clicked_atomic_number
        st.session_state[_ACTIVE_ELEMENT_TAB_KEY] = "Overview"
        st.session_state.pop(_MINERAL_IMAGE_SELECTION_KEY, None)
        st.session_state.pop(_MINERAL_IMAGE_NAME_KEY, None)
        st.session_state.pop(_MINERAL_IMAGE_PATH_KEY, None)

    active_element_number = st.session_state.get(_ACTIVE_ELEMENT_DIALOG_KEY)
    if active_element_number is not None:
        active_element_number = int(active_element_number)
        if active_element_number not in element_by_number:
            raise ValueError(
                f"Active element {active_element_number} is not in the database."
            )
        selected_mineral_id = st.session_state.get(_MINERAL_IMAGE_SELECTION_KEY)
        if selected_mineral_id is None:
            _show_element_dialog(element_by_number[active_element_number])
        else:
            mineral_name = st.session_state.get(_MINERAL_IMAGE_NAME_KEY)
            image_path_value = st.session_state.get(_MINERAL_IMAGE_PATH_KEY)
            if not isinstance(mineral_name, str):
                raise ValueError(
                    f"Mineral {selected_mineral_id} has no selected image name."
                )
            if image_path_value is not None and not isinstance(
                image_path_value,
                str,
            ):
                raise ValueError(
                    f"Mineral {selected_mineral_id} has an invalid image path."
                )
            image_path = Path(image_path_value) if image_path_value else None
            _show_mineral_image_dialog(mineral_name, image_path)
