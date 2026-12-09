import ast
from io import BytesIO
from pathlib import Path

from openpyxl import load_workbook
from openpyxl import Workbook
from PIL import Image
import pytest

from features.paintings_world import data
from features.paintings_world import upload
from features.paintings_world.upload import (
    ExactDuplicateError,
    PaintingDetails,
    SimilarTitlesError,
    add_painting,
    delete_painting,
)
from features.paintings_world.ui import (
    _build_upload_fixed_prompt,
    _parse_upload_gpt_response,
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


def test_add_painting_uses_first_empty_row_before_later_inventory_entries(
    upload_paths,
):
    workbook_path, images_path = upload_paths
    workbook = load_workbook(workbook_path)
    sheet = workbook.active
    existing_row = (
        1,
        "Existing title",
        "Existing English title",
        "Existing artist",
        "Existing title Existing artist",
        "Existing category",
        "Existing subcategory",
        "1500",
    )
    for column, value in enumerate(existing_row, start=1):
        sheet.cell(row=4, column=column, value=value)
    workbook.save(workbook_path)
    workbook.close()
    Image.new("RGB", (2, 2)).save(images_path / "1.jpg")

    result = add_painting(_image_bytes(), _details())

    assert result.painting_id == "2"
    workbook = load_workbook(workbook_path, data_only=True)
    sheet = workbook.active
    inserted_row = tuple(
        sheet.cell(row=3, column=column).value for column in range(1, 9)
    )
    assert inserted_row == (
        2,
        "Nowy obraz",
        "New painting",
        "Example artist",
        None,
        "Example category",
        None,
        "1400",
    )
    assert tuple(
        sheet.cell(row=4, column=column).value for column in range(1, 9)
    ) == existing_row
    workbook.close()


def test_delete_archives_reindexes_and_allows_upload_at_end(upload_paths, tmp_path):
    workbook_path, images_path = upload_paths
    workbook = load_workbook(workbook_path)
    sheet = workbook.active
    survivor_row = (
        1,
        "Survivor title",
        "Survivor English title",
        "Survivor artist",
        None,
        "Survivor category",
        "Survivor subcategory",
        "1500",
    )
    for column, value in enumerate(survivor_row, start=1):
        sheet.cell(row=3, column=column, value=value)
    sheet.cell(row=10, column=7, value="Ruch i polozenie")
    sheet.cell(row=11, column=7, value="Urzad")
    workbook.save(workbook_path)
    workbook.close()
    survivor_image = BytesIO()
    Image.new("RGB", (3, 3), color="blue").save(survivor_image, format="JPEG")
    (images_path / "1.jpg").write_bytes(survivor_image.getvalue())
    deleted_image_bytes = (images_path / "0.jpg").read_bytes()
    deleted_image_variant_bytes = b"additional image variant"
    (images_path / "0.jpeg").write_bytes(deleted_image_variant_bytes)
    survivor_image_bytes = (images_path / "1.jpg").read_bytes()
    bin_directory = tmp_path / "paintings-bin"

    deleted = delete_painting("0", bin_directory=bin_directory)

    assert deleted.archived_image_path.read_bytes() == deleted_image_bytes
    assert len(deleted.additional_archived_image_paths) == 1
    assert (
        deleted.additional_archived_image_paths[0].read_bytes()
        == deleted_image_variant_bytes
    )
    assert ast.literal_eval(
        deleted.archived_info_path.read_text(encoding="utf-8")
    ) == [
        "Pocałunek Judasza",
        "Kiss of Judas",
        "Giotto",
        "Medieval",
        "Italian Gothic",
        "1305",
    ]
    assert (images_path / "0.jpg").read_bytes() == survivor_image_bytes
    assert not (images_path / "1.jpg").exists()

    workbook = load_workbook(workbook_path, data_only=True)
    sheet = workbook.active
    assert tuple(
        sheet.cell(row=2, column=column).value for column in range(1, 9)
    ) == (0, *survivor_row[1:])
    assert all(
        sheet.cell(row=3, column=column).value is None
        for column in range(1, 9)
    )
    assert sheet.cell(row=10, column=7).value == "Ruch i polozenie"
    assert sheet.cell(row=11, column=7).value == "Urzad"
    workbook.close()

    uploaded = add_painting(_image_bytes(), _details())

    assert uploaded.painting_id == "1"
    workbook = load_workbook(workbook_path, data_only=True)
    assert workbook.active.cell(row=3, column=1).value == 1
    workbook.close()


def test_delete_quarantines_duplicate_survivor_image_and_reindexes_canonical(
    upload_paths,
    tmp_path,
):
    workbook_path, images_path = upload_paths
    workbook = load_workbook(workbook_path)
    sheet = workbook.active
    survivor_row = (
        1,
        "Survivor title",
        "Survivor English title",
        "Survivor artist",
        None,
        "Survivor category",
        "Survivor subcategory",
        "1500",
    )
    for column, value in enumerate(survivor_row, start=1):
        sheet.cell(row=3, column=column, value=value)
    workbook.save(workbook_path)
    workbook.close()
    smaller_variant = b"smaller image variant"
    canonical_variant = b"canonical image variant with more bytes"
    (images_path / "1.jpg").write_bytes(smaller_variant)
    (images_path / "1.jpeg").write_bytes(canonical_variant)

    deleted = delete_painting(
        "0",
        bin_directory=tmp_path / "paintings-bin",
    )

    assert (images_path / "0.jpeg").read_bytes() == canonical_variant
    assert not (images_path / "1.jpg").exists()
    assert not (images_path / "1.jpeg").exists()
    assert len(deleted.quarantined_duplicate_image_paths) == 1
    assert deleted.quarantined_duplicate_image_paths[0].read_bytes() == (
        smaller_variant
    )
    workbook = load_workbook(workbook_path, data_only=True)
    assert tuple(
        workbook.active.cell(row=2, column=column).value
        for column in range(1, 9)
    ) == (0, *survivor_row[1:])
    workbook.close()


def test_load_painting_images_selects_largest_duplicate(tmp_path, monkeypatch):
    images_path = tmp_path / "images"
    images_path.mkdir()
    smaller_variant = images_path / "12.jpg"
    larger_variant = images_path / "12.jpeg"
    smaller_variant.write_bytes(b"small")
    larger_variant.write_bytes(b"larger image file")
    monkeypatch.setattr(data, "IMAGES_DIRECTORY", images_path)
    data.load_painting_images.cache_clear()

    try:
        assert data.load_painting_images()["12"] == larger_variant
    finally:
        data.load_painting_images.cache_clear()


def test_delete_still_rejects_unidentified_inventory_rows(upload_paths):
    workbook_path, _ = upload_paths
    workbook = load_workbook(workbook_path)
    workbook.active.cell(row=3, column=2, value="Unidentified inventory content")
    workbook.save(workbook_path)
    workbook.close()

    with pytest.raises(
        ValueError,
        match="Inventory row 3 has content but no numeric ID",
    ):
        delete_painting("0")


def test_delete_does_not_change_inventory_if_archive_name_exists(
    upload_paths,
    tmp_path,
):
    workbook_path, images_path = upload_paths
    info_directory = tmp_path / "paintings-bin" / "Info"
    info_directory.mkdir(parents=True)
    archive_path = info_directory / "Pocałunek Judasza_Giotto.txt"
    archive_path.write_text("existing backup", encoding="utf-8")
    image_before = (images_path / "0.jpg").read_bytes()

    with pytest.raises(FileExistsError, match="archived information"):
        delete_painting("0", bin_directory=tmp_path / "paintings-bin")

    assert (images_path / "0.jpg").read_bytes() == image_before
    assert archive_path.read_text(encoding="utf-8") == "existing backup"
    workbook = load_workbook(workbook_path, data_only=True)
    assert workbook.active.cell(row=2, column=2).value == "Pocałunek Judasza"
    workbook.close()


def test_delete_rolls_back_files_if_workbook_commit_fails(
    upload_paths,
    tmp_path,
    monkeypatch,
):
    workbook_path, images_path = upload_paths
    workbook = load_workbook(workbook_path)
    sheet = workbook.active
    for column, value in enumerate(
        (
            1,
            "Survivor title",
            "Survivor English title",
            "Survivor artist",
            "Survivor title Survivor artist",
            "Survivor category",
            "Survivor subcategory",
            "1500",
        ),
        start=1,
    ):
        sheet.cell(row=3, column=column, value=value)
    workbook.save(workbook_path)
    workbook.close()
    Image.new("RGB", (2, 2), color="blue").save(images_path / "1.jpg")
    duplicate_image_bytes = b"duplicate image variant" * 10
    (images_path / "1.jpeg").write_bytes(duplicate_image_bytes)
    image_bytes_before = {
        image.name: image.read_bytes()
        for image in images_path.iterdir()
        if image.is_file()
    }

    original_replace = upload.os.replace

    def fail_workbook_commit(source, target):
        if (
            Path(target) == workbook_path
            and Path(source).name.startswith("paintings-workbook-delete-")
        ):
            raise OSError("workbook commit failed")
        original_replace(source, target)

    monkeypatch.setattr(upload.os, "replace", fail_workbook_commit)

    with pytest.raises(OSError, match="workbook commit failed"):
        delete_painting("0", bin_directory=tmp_path / "paintings-bin")

    assert {
        image.name: image.read_bytes()
        for image in images_path.iterdir()
        if image.is_file()
    } == image_bytes_before
    assert (images_path / "_duplicates" / "1.jpeg").is_file() is False
    assert not list((images_path / "_duplicates").glob("*"))
    assert not list((tmp_path / "paintings-bin" / "Info").glob("*.txt"))
    assert not list((tmp_path / "paintings-bin" / "Pictures").glob("*"))
    workbook = load_workbook(workbook_path, data_only=True)
    assert workbook.active.cell(row=2, column=2).value == "Pocałunek Judasza"
    assert workbook.active.cell(row=3, column=2).value == "Survivor title"
    workbook.close()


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


def test_fixed_upload_prompt_inserts_the_supplied_painting_title():
    template = (
        "Identify the following information for the user-provided painting: "
        "{user_title_text_input}\n\nFormat: [\"\", \"\", \"\", \"\", \"\", \"\"]"
    )

    assert _build_upload_fixed_prompt(template, "Mona Lisa") == (
        'Identify the following information for the user-provided painting: '
        'Mona Lisa\n\nFormat: ["", "", "", "", "", ""]'
    )


def test_upload_gpt_response_parses_six_strings():
    assert _parse_upload_gpt_response(
        '["Mona Lisa", "Mona Lisa", "Leonardo da Vinci", '
        '"Renaissance", "High Renaissance", "1503"]'
    ) == (
        "Mona Lisa",
        "Mona Lisa",
        "Leonardo da Vinci",
        "Renaissance",
        "High Renaissance",
        "1503",
    )


@pytest.mark.parametrize(
    "answer",
    [
        '["title", "English", "artist", "category", "subcategory"]',
        '["title", "English", "artist", "category", "subcategory", 1503]',
        '["title", "English", "artist", "category", "subcategory", "1503"] extra',
    ],
)
def test_upload_gpt_response_rejects_invalid_shapes(answer):
    with pytest.raises(ValueError):
        _parse_upload_gpt_response(answer)


