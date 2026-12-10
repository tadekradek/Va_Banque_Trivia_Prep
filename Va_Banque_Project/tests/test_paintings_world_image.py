from base64 import b64decode
from io import BytesIO

import pytest
from PIL import Image

from features.paintings_world.ui import _fit_image, _load_display_image


@pytest.mark.parametrize(
    ("source_size", "expected_size"),
    [
        ((2400, 1200), (800, 400)),
        ((900, 1800), (300, 600)),
        ((1800, 1800), (600, 600)),
        ((400, 300), (400, 300)),
    ],
)
def test_fit_image_preserves_aspect_ratio_without_upscaling(
    source_size: tuple[int, int],
    expected_size: tuple[int, int],
) -> None:
    source = Image.new("RGB", source_size)

    fitted = _fit_image(source)

    assert fitted.size == expected_size
    assert fitted.width <= 800
    assert fitted.height <= 600


def test_fit_image_applies_exif_orientation_before_scaling() -> None:
    source = Image.new("RGB", (1800, 900))
    exif = source.getexif()
    exif[274] = 6
    source.info["exif"] = exif.tobytes()

    fitted = _fit_image(source)

    assert fitted.size == (300, 600)


def test_small_image_is_not_upscaled(tmp_path) -> None:
    image_path = tmp_path / "small.png"
    Image.new("RGB", (240, 160)).save(image_path)

    mime_type, encoded_image = _load_display_image(
        str(image_path),
        image_path.stat().st_mtime_ns,
    )

    assert mime_type == "image/png"
    with Image.open(BytesIO(b64decode(encoded_image))) as result:
        assert result.size == (240, 160)


def test_large_image_is_scaled_to_frame(tmp_path) -> None:
    image_path = tmp_path / "large.png"
    Image.new("RGB", (1600, 900)).save(image_path)

    _, encoded_image = _load_display_image(
        str(image_path),
        image_path.stat().st_mtime_ns,
    )

    with Image.open(BytesIO(b64decode(encoded_image))) as result:
        assert result.size == (800, 450)


def test_image_can_be_scaled_to_a_feature_specific_bound(tmp_path) -> None:
    image_path = tmp_path / "large.png"
    Image.new("RGB", (2760, 1080)).save(image_path)

    _, encoded_image = _load_display_image(
        str(image_path),
        image_path.stat().st_mtime_ns,
        (1380, 540),
    )

    with Image.open(BytesIO(b64decode(encoded_image))) as result:
        assert result.size == (1380, 540)
