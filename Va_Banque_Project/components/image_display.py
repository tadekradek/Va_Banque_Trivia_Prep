from __future__ import annotations

import base64
from html import escape
from io import BytesIO
from pathlib import Path

import streamlit as st
from PIL import Image, ImageOps


DEFAULT_IMAGE_MAX_SIZE = (800, 600)
_IMAGE_MIME_TYPES = {
    "BMP": "image/bmp",
    "JPEG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
}


def fit_image(
    image: Image.Image,
    max_size: tuple[int, int] = DEFAULT_IMAGE_MAX_SIZE,
) -> Image.Image:
    oriented_image = ImageOps.exif_transpose(image)
    fitted_image = oriented_image.copy()
    fitted_image.thumbnail(max_size, Image.Resampling.LANCZOS)
    return fitted_image


@st.cache_data(show_spinner=False, max_entries=16)
def load_display_image(
    image_path: str,
    modified_at_ns: int,
    max_size: tuple[int, int] = DEFAULT_IMAGE_MAX_SIZE,
) -> tuple[str, str]:
    del modified_at_ns
    with Image.open(image_path) as source:
        image_format = source.format or "JPEG"
        fitted_image = fit_image(source, max_size)
        output = BytesIO()
        save_options = {"quality": 90} if image_format.upper() == "JPEG" else {}
        fitted_image.save(output, format=image_format, **save_options)
    mime_type = _IMAGE_MIME_TYPES.get(image_format.upper())
    if mime_type is None:
        raise ValueError(f"Unsupported image format: {image_format}")
    encoded_image = base64.b64encode(output.getvalue()).decode("ascii")
    return mime_type, encoded_image


def render_bounded_image(
    image_path: Path,
    alt_text: str,
    *,
    frame_class: str,
    error_prefix: str,
    max_size: tuple[int, int] = DEFAULT_IMAGE_MAX_SIZE,
) -> bool:
    try:
        mime_type, encoded_image = load_display_image(
            str(image_path),
            image_path.stat().st_mtime_ns,
            max_size,
        )
    except (OSError, ValueError, KeyError) as error:
        st.error(f"{error_prefix}: {error}")
        return False

    st.markdown(
        f'<div class="{escape(frame_class, quote=True)}">'
        f'<img src="data:{mime_type};base64,{encoded_image}" '
        f'alt="{escape(alt_text, quote=True)}">'
        "</div>",
        unsafe_allow_html=True,
    )
    return True
