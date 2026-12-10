from __future__ import annotations

import unicodedata
from html import escape
from pathlib import Path

import streamlit as st

from components.image_display import render_bounded_image
from features.chemical_elements.data import (
    ensure_database,
    get_element_connections,
    get_elements,
)


_SELECTED_ELEMENT_KEY = "chemical_elements_selected_atomic_number"
_SELECTED_FAMILIES_KEY = "chemical_elements_selected_families"
_BUTTON_HEIGHT_KEY = "chemical_elements_button_height"
_BUTTON_WIDTH_KEY = "chemical_elements_button_width"
_FAMILY_SCALE_KEY = "chemical_elements_family_scale"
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
    "metal alkaliczny": "Alkali metals",
    "metal ziem alkalicznych": "Alkaline earth metals",
    "metal przejściowy": "Transition metals",
    "metal bloku p": "Post-transition metals",
    "półmetal": "Metalloids",
    "niemetal": "Other nonmetals",
    "fluorowiec": "Halogens",
    "gaz szlachetny": "Noble gases",
    "lantanowiec": "Lanthanides",
    "aktynowiec": "Actinides",
}


def _select_element(atomic_number: int) -> None:
    st.session_state[_SELECTED_ELEMENT_KEY] = atomic_number


def _toggle_family(category: str) -> None:
    selected_families = set(st.session_state.get(_SELECTED_FAMILIES_KEY, ()))
    if category in selected_families:
        selected_families.remove(category)
    else:
        selected_families.add(category)
    st.session_state[_SELECTED_FAMILIES_KEY] = tuple(
        family for family in _CATEGORY_LABELS if family in selected_families
    )


def _clear_family_selection() -> None:
    st.session_state[_SELECTED_FAMILIES_KEY] = ()


def _render_display_settings() -> tuple[int, int, float]:
    with st.sidebar.expander("Chemical table settings", expanded=False):
        button_height = st.slider(
            "Element button height (px)",
            min_value=28,
            max_value=512,
            value=40,
            step=2,
            key=_BUTTON_HEIGHT_KEY,
        )
        button_width = st.slider(
            "Element button width (px)",
            min_value=28,
            max_value=512,
            value=40,
            step=2,
            key=_BUTTON_WIDTH_KEY,
        )
        family_scale = st.slider(
            "Selected-family size multiplier",
            min_value=1.0,
            max_value=2.0,
            value=1.2,
            step=0.05,
            format="%.2f",
            help="Selected families expand while the table grows to prevent overlap.",
            key=_FAMILY_SCALE_KEY,
        )
    return button_height, button_width, family_scale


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


@st.cache_data(show_spinner=False)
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
    family_scale: float,
) -> None:
    unselected_button_width = 100 / family_scale
    table_width_px = button_width * 19.5
    atomic_number_font_size = min(button_height * 0.22, 14)
    symbol_font_size = min(button_height * 0.52, 30)
    element_name_font_size = min(button_height * 0.16, 10)
    category_rules = "\n".join(
        f'.st-key-chemical-periodic-table '
        f'[class*="st-key-chemical-element-{slug}-"] button '
        f'{{ background-color: {background} !important; '
        f'border-color: {border} !important; }}'
        for slug, background, border in _CATEGORY_STYLES.values()
    )
    family_filter_rules = []
    family_highlight_rules = []
    for category, (slug, background, border) in _CATEGORY_STYLES.items():
        filter_selector = (
            ".st-key-chemical-family-filters "
            f'[class*="st-key-chemical-family-filter-{slug}"] button'
        )
        family_filter_rules.append(
            f"{filter_selector} {{ background-color: {background} !important; "
            f"border-color: {border} !important; }}"
        )

        element_selector = (
            ".st-key-chemical-periodic-table "
            f'[class*="st-key-chemical-element-{slug}-"]'
        )
        if category in selected_families:
            family_highlight_rules.append(
                f"{element_selector} {{ filter: saturate(1.5) "
                "brightness(0.88); }"
                f"{element_selector} button {{ "
                "width: 100% !important; "
                f"height: {button_height * family_scale:.1f}px !important; "
                f"min-height: {button_height * family_scale:.1f}px !important; "
                "box-shadow: 0 0 0 2px rgba(255, 255, 255, 0.95), "
                "0 0.35rem 0.45rem rgba(0, 0, 0, 0.75), "
                "inset 0 0 0 1px #000000 !important; }"
            )
        elif selected_families:
            family_highlight_rules.append(
                f"{element_selector} {{ opacity: 0.22; "
                "filter: saturate(0.2) brightness(1.35); }"
            )

    table_expansion_rules = ""
    if selected_families:
        table_expansion_rules = (
            ".st-key-chemical-periodic-table { "
            f"width: {table_width_px * family_scale:.1f}px !important; "
            "max-width: none !important; }"
            ".st-key-chemical-periodic-table .stButton button { "
            f"width: {unselected_button_width:.2f}% !important; "
            f"height: {button_height}px !important; "
            f"min-height: {button_height}px !important; }}"
        )

    selected_filter_rules = "\n".join(
        ".st-key-chemical-family-filters "
        f'[class*="st-key-chemical-family-filter-'
        f'{_CATEGORY_STYLES[category][0]}"] button[kind="primary"] '
        "{ filter: saturate(1.5) brightness(0.88); "
        "box-shadow: inset 0 0 0 2px #ffffff, 0 3px 8px "
        "rgba(0, 0, 0, 0.35) !important; }"
        for category in selected_families
    )
    st.markdown(
        f"""
        <style>
        .st-key-chemical-periodic-table-scroll {{
            width: 100% !important;
            max-width: 100% !important;
            overflow-x: auto !important;
            overflow-y: hidden;
        }}
        .st-key-chemical-periodic-table {{
            width: {table_width_px:.1f}px !important;
            max-width: none !important;
            margin-left: 0 !important;
            margin-right: auto !important;
        }}
        .st-key-chemical-periodic-table .stButton {{
            width: 100%;
        }}
        .st-key-chemical-periodic-table .stButton > div:first-child {{
            display: flex;
            justify-content: center;
            width: 100%;
        }}
        .st-key-chemical-periodic-table
        .stButton > div:first-child > span,
        .st-key-chemical-periodic-table
        .stButton > div:first-child > span > span {{
            width: 100%;
        }}
        .st-key-chemical-periodic-table .stButton button {{
            position: relative;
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
            height: auto !important;
            min-height: 1.4rem !important;
            padding: 0.1rem 0.15rem !important;
            border: 1px solid #000000 !important;
            border-radius: 0 !important;
            color: #000000 !important;
            font-size: 0.64rem !important;
            font-weight: 800 !important;
            line-height: 1 !important;
            white-space: normal;
        }}
        .st-key-chemical-family-filters {{
            gap: 0.1rem !important;
        }}
        .st-key-chemical-family-filters
        [data-testid="stMarkdownContainer"] p {{
            margin: 0 0 0.2rem !important;
            font-size: 0.9rem;
            line-height: 1.1;
        }}
        .st-key-chemical-family-filters .stButton button p {{
            margin: 0 !important;
            line-height: 1 !important;
        }}
        .st-key-chemical-periodic-table .stButton button p {{
            position: absolute;
            margin: 0 !important;
            line-height: 1.05;
            font-weight: 700;
            white-space: normal;
        }}
        .st-key-chemical-periodic-table .stButton button p:first-of-type {{
            top: 0.12rem;
            left: 0.2rem;
            text-align: left;
            font-size: {atomic_number_font_size:.1f}px;
            font-weight: 900;
        }}
        .st-key-chemical-periodic-table .stButton button p:nth-of-type(2) {{
            top: 50%;
            left: 0;
            width: 100%;
            transform: translateY(-50%);
            text-align: center;
            font-size: {symbol_font_size:.1f}px;
            font-weight: 900;
        }}
        .st-key-chemical-periodic-table .stButton button p:last-of-type {{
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
        .st-key-chemical-f-block-rows {{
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
        .st-key-chemical-periodic-table .stButton button[kind="primary"] {{
            border: 4px solid #000000 !important;
            box-shadow:
                0 0 0 1px rgba(255, 255, 255, 0.55),
                inset 0 0 0 1px #000000;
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
            grid-template-rows: 3rem 4rem;
            margin-bottom: 0.4rem;
        }}
        .chemical-overview-label,
        .chemical-overview-value {{
            display: flex;
            align-items: center;
            justify-content: flex-start;
            box-sizing: border-box;
            overflow-wrap: anywhere;
            padding: 0.35rem 0.65rem;
            text-align: left;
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
        {category_rules}
        {table_expansion_rules}
        {"\n".join(family_filter_rules)}
        {selected_filter_rules}
        {"\n".join(family_highlight_rules)}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_family_filters(selected_families: tuple[str, ...]) -> None:
    with st.sidebar.container(key="chemical-family-filters"):
        st.markdown("**Families**")
        if selected_families:
            st.button(
                "Clear selection",
                key="chemical_family_filters_reset",
                on_click=_clear_family_selection,
                use_container_width=True,
            )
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
                            key=f"chemical_family_filter_{slug}",
                            type=(
                                "primary"
                                if category in selected_families
                                else "secondary"
                            ),
                            use_container_width=True,
                            on_click=_toggle_family,
                            args=(category,),
                        )


def _element_category(element: dict[str, object]) -> str:
    return str(element.get("kategoria") or "")


def _render_element_button(
    element: dict[str, object],
    selected_atomic_number: int | None,
) -> bool:
    atomic_number = int(element["Z"])
    category = _element_category(element)
    slug = _CATEGORY_STYLES.get(category, ("other", "#e5e7eb", "#6b7280"))[0]
    with st.container(key=f"chemical-element-{slug}-{atomic_number}"):
        return st.button(
            f"**{atomic_number}**\n\n**{element['symbol']}**\n\n"
            f"{element['nazwa_pl']}",
            key=f"chemical_elements_element_{atomic_number}",
            help=str(element["nazwa_pl"]),
            type=(
                "primary"
                if atomic_number == selected_atomic_number
                else "secondary"
            ),
            use_container_width=True,
            on_click=_select_element,
            args=(atomic_number,),
        )


def _render_periodic_table(
    elements: tuple[dict[str, object], ...],
    selected_atomic_number: int | None,
) -> int | None:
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

    column_widths = [1.5] + [1.0] * 18
    clicked_atomic_number = None
    with st.container(key="chemical-periodic-table"):
        with st.container(key="chemical-group-index-main"):
            group_columns = st.columns(column_widths, gap=None)
            group_columns[0].caption("Period")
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
                                selected_atomic_number,
                            ):
                                clicked_atomic_number = int(element["Z"])

        with st.container(key="chemical-f-block-rows"):
            for label, series in (
                ("Lanthanides", lanthanides),
                ("Actinides", actinides),
            ):
                with st.container(
                    key=f"chemical-group-index-{label.lower()}"
                ):
                    group_columns = st.columns(column_widths, gap=None)
                    for group, column in enumerate(group_columns[1:], start=1):
                        column.caption(str(group))
                series_columns = st.columns(column_widths, gap=None)
                series_columns[0].caption(label)
                for group, element in enumerate(series, start=4):
                    with series_columns[group]:
                        if _render_element_button(element, selected_atomic_number):
                            clicked_atomic_number = int(element["Z"])
    return clicked_atomic_number


def _format_value(value: object) -> str:
    return "Not recorded" if value is None or value == "" else str(value)


def _render_overview(element: dict[str, object]) -> None:
    properties = (
        ("Atomic Number", element.get("Z")),
        ("Atomic Mass (u)", element.get("masa_atomowa_u")),
        ("Period", element.get("okres")),
        ("Group Number", element.get("grupa")),
        ("Group", element.get("nazwa_grupy")),
        (
            "Category",
            _CATEGORY_LABELS.get(
                str(element.get("kategoria")),
                element.get("kategoria"),
            ),
        ),
        ("Color", element.get("barwa")),
        ("Latin Name", element.get("nazwa_lac")),
        ("Name Origin", element.get("pochodzenie_nazwy")),
        ("Discovery Year", element.get("rok_odkrycia")),
        ("Toxicity", element.get("toksycznosc")),
        ("Radioactive", element.get("promieniotworczy")),
        ("Synthetic", element.get("syntetyczny")),
        ("English name", element.get("nazwa_en")),
        ("Character", element.get("charakter")),
        ("Block", element.get("blok")),
        ("Electronegativity", element.get("elektroujemnosc")),
        ("Melting point (C)", element.get("t_topnienia_C")),
        ("Boiling point (C)", element.get("t_wrzenia_C")),
        ("Density (g/cm3)", element.get("gestosc_g_cm3")),
        ("State at 20 C", element.get("stan_skupienia_20C")),
        ("Flame color", element.get("barwa_plomienia")),
        ("Discoverer", element.get("odkrywca")),
        ("Biological role", element.get("rola_biologiczna")),
    )
    columns = st.columns(4)
    items_per_column = len(properties) // len(columns)
    for column_index, column in enumerate(columns):
        start = column_index * items_per_column
        with column:
            for label, value in properties[start : start + items_per_column]:
                st.markdown(
                    '<div class="chemical-overview-field">'
                    f'<div class="chemical-overview-label">{escape(label)}</div>'
                    f'<div class="chemical-overview-value">'
                    f'{escape(_format_value(value))}</div>'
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
        st.caption("No minerals or ores are recorded for this element.")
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
                    help=f"Show image for {mineral_name}",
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
        st.caption("No interesting facts are recorded.")


def _render_selected_element(element: dict[str, object]) -> None:
    atomic_number = int(element["Z"])
    connections = get_element_connections(atomic_number)
    tabs = st.tabs(
        [
            "Overview",
            "Interesting facts",
            "Applications",
            "Compounds",
            "Minerals",
            "Alloys",
            "Isotopes",
            "Notable records",
        ],
        default=str(st.session_state.get(_ACTIVE_ELEMENT_TAB_KEY, "Overview")),
    )
    with tabs[0]:
        _render_overview(element)
    with tabs[1]:
        _render_interesting_facts(element)
    with tabs[2]:
        _render_records(
            connections["applications"],
            "No applications are recorded for this element.",
            hidden_columns=frozenset({"Z", "symbol", "pierwiastek"}),
        )
    with tabs[3]:
        _render_records(
            connections["compounds"],
            "No compounds are recorded for this element.",
            table_height=_ELEMENT_CONNECTION_TABLE_HEIGHT,
        )
    with tabs[4]:
        _render_mineral_inventory(connections["minerals"])
    with tabs[5]:
        _render_records(
            connections["alloys"],
            "No alloys are recorded for this element.",
            table_height=_ELEMENT_CONNECTION_TABLE_HEIGHT,
        )
    with tabs[6]:
        _render_records(
            connections["isotopes"],
            "No isotope information is recorded for this element.",
            hidden_columns=frozenset({"Z"}),
        )
    with tabs[7]:
        _render_records(
            connections["records"],
            "No notable records are recorded for this element.",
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
                f"No image found for {mineral_name} in "
                f"{_MINERAL_IMAGE_DIRECTORY}."
            )
        else:
            render_bounded_image(
                image_path,
                f"Mineral {mineral_name}",
                frame_class="chemical-mineral-image-frame",
                error_prefix=f"Could not prepare mineral image {mineral_name}",
                max_size=_MINERAL_IMAGE_MAX_SIZE,
            )

    show_mineral_image()


def _show_element_dialog(element: dict[str, object]) -> None:
    atomic_number = str(element["Z"]).translate(_SUPERSCRIPT_DIGITS)
    title = f"{atomic_number}{element['symbol']} - {element['nazwa_pl']}"

    @st.dialog(
        title,
        width=_ELEMENT_DIALOG_WIDTH,
        dismissible=True,
        on_dismiss=_dismiss_element_dialog,
    )
    def show_element_details() -> None:
        with st.container(height=798, key="chemical-element-dialog-body"):
            _render_selected_element(element)

    show_element_details()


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

    selected_families = tuple(
        st.session_state.get(_SELECTED_FAMILIES_KEY, ())
    )
    _render_family_filters(selected_families)
    button_height, button_width, family_scale = _render_display_settings()
    _render_styles(
        selected_families,
        button_height,
        button_width,
        family_scale,
    )
    with st.container(key="chemical-periodic-table-scroll"):
        clicked_atomic_number = _render_periodic_table(
            elements,
            selected_atomic_number,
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
