from io import BytesIO

from openpyxl import load_workbook
from openpyxl import Workbook
from PIL import Image
import pytest

from features.paintings_world import upload
from features.paintings_world.upload import (
    ExactDuplicateError,
    PaintingDetails,
    SimilarTitlesError,
    add_painting,
)
from features.paintings_world.ui import (
    _build_upload_chat_request_input,
    _extract_upload_field_updates,
)


def _create_workbook(path) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(
        [
            "ID",
            "Polish title",
            "English title",
            "Artist",
            "Ignore",
            "Category",
            "Subcategory",
            "Year",
        ]
    )
    sheet.append(
        [
            0,
            "Pocałunek Judasza",
            "Kiss of Judas",
            "Giotto",
            "ignored",
            "Medieval",
            "Italian Gothic",
            "1305",
        ]
    )
    workbook.save(path)
    workbook.close()


def _image_bytes() -> bytes:
    output = BytesIO()
    Image.new("RGB", (4, 3), color="white").save(output, format="PNG")
    return output.getvalue()


def _details(
    polish_title: str = "Nowy obraz",
    english_title: str = "New painting",
) -> PaintingDetails:
    return PaintingDetails(
        polish_title=polish_title,
        english_title=english_title,
        artist="Example artist",
        category="Example category",
        subcategory="",
        year="1400",
    )


@pytest.fixture
def upload_paths(tmp_path, monkeypatch):
    workbook_path = tmp_path / "paintings.xlsx"
    images_path = tmp_path / "images"
    images_path.mkdir()
    _create_workbook(workbook_path)
    Image.new("RGB", (2, 2)).save(images_path / "0.jpg")
    monkeypatch.setattr(upload, "WORKBOOK_PATH", workbook_path)
    monkeypatch.setattr(upload, "IMAGES_DIRECTORY", images_path)
    return workbook_path, images_path


def test_add_painting_appends_inventory_and_numbered_image(upload_paths):
    workbook_path, images_path = upload_paths

    result = add_painting(_image_bytes(), _details())

    assert result.painting_id == "1"
    assert result.image_path == images_path / "1.png"
    assert result.image_path.is_file()
    workbook = load_workbook(workbook_path, data_only=True)
    row = list(workbook.active.iter_rows(min_row=3, max_row=3, values_only=True))[0]
    workbook.close()
    assert row == (
        1,
        "Nowy obraz",
        "New painting",
        "Example artist",
        None,
        "Example category",
        None,
        "1400",
    )


def test_exact_duplicate_title_is_blocked(upload_paths):
    with pytest.raises(ExactDuplicateError):
        add_painting(
            _image_bytes(),
            _details(polish_title="New title", english_title="Kiss of Judas"),
        )


def test_similar_title_requires_confirmation_then_saves(upload_paths):
    workbook_path, images_path = upload_paths
    details = _details(
        polish_title="Nowy obraz",
        english_title="Kiss of Judass",
    )
    with pytest.raises(SimilarTitlesError) as error:
        add_painting(_image_bytes(), details)

    assert error.value.paintings[0].english_title == "Kiss of Judas"
    result = add_painting(_image_bytes(), details, confirm_similar=True)

    assert result.painting_id == "1"
    assert (images_path / "1.png").is_file()
    workbook = load_workbook(workbook_path, data_only=True)
    assert workbook.active.cell(row=3, column=3).value == "Kiss of Judass"
    workbook.close()


def test_invalid_image_is_rejected_without_writing(upload_paths):
    workbook_path, images_path = upload_paths

    with pytest.raises(ValueError, match="valid supported image"):
        add_painting(b"not an image", _details())

    assert not (images_path / "1.png").exists()
    workbook = load_workbook(workbook_path, data_only=True)
    assert workbook.active.max_row == 2
    workbook.close()


def test_upload_chat_field_list_maps_to_form_inputs():
    answer = (
        "Znalazłem podstawowe informacje.\n"
        'PAINTING_FIELDS_JSON: ["Tytuł", "Title", "Artist", "Style", "", "1900"]'
    )

    assert _extract_upload_field_updates(answer) == {
        "paintings_world_upload_polish_title": "Tytuł",
        "paintings_world_upload_english_title": "Title",
        "paintings_world_upload_artist": "Artist",
        "paintings_world_upload_category": "Style",
        "paintings_world_upload_year": "1900",
    }


def test_upload_chat_rejects_malformed_field_list():
    assert _extract_upload_field_updates(
        'PAINTING_FIELDS_JSON: ["only one field"]'
    ) is None


def test_upload_chat_request_contains_current_question_without_history():
    assert _build_upload_chat_request_input("Find the title") == [
        {"role": "user", "content": "Find the title"},
    ]
