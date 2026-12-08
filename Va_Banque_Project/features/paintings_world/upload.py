from __future__ import annotations

from copy import copy
from dataclasses import dataclass
from io import BytesIO
import math
import os
from pathlib import Path
import tempfile

from openpyxl import load_workbook
from PIL import Image, UnidentifiedImageError

from features.paintings_world.data import (
    IMAGES_DIRECTORY,
    WORKBOOK_PATH,
)
from features.paintings_world.matching import (
    levenshtein_distance,
    normalise_answer,
)


_SUPPORTED_IMAGE_FORMATS = {
    "JPEG": ".jpg",
    "PNG": ".png",
    "WEBP": ".webp",
}
_TITLE_COLUMNS = (2, 3)


@dataclass(frozen=True)
class PaintingDetails:
    polish_title: str
    english_title: str
    artist: str
    category: str
    subcategory: str
    year: str


@dataclass(frozen=True)
class SimilarPainting:
    painting_id: str
    polish_title: str
    english_title: str
    artist: str


@dataclass(frozen=True)
class UploadResult:
    painting_id: str
    image_path: Path


class ExactDuplicateError(ValueError):
    def __init__(self, paintings: tuple[SimilarPainting, ...]) -> None:
        self.paintings = paintings
        super().__init__("An exact painting title already exists in the database.")


class SimilarTitlesError(ValueError):
    def __init__(self, paintings: tuple[SimilarPainting, ...]) -> None:
        self.paintings = paintings
        super().__init__("Similar painting titles were found; confirmation is required.")


def _validate_details(details: PaintingDetails) -> None:
    required_fields = {
        "Polish title": details.polish_title,
        "English title": details.english_title,
        "Artist": details.artist,
        "Style / category": details.category,
        "Year painted": details.year,
    }
    missing = [
        label for label, value in required_fields.items() if not value.strip()
    ]
    if missing:
        raise ValueError(f"Please complete the required fields: {', '.join(missing)}.")
    if not all(
        normalise_answer(title)
        for title in (details.polish_title, details.english_title)
    ):
        raise ValueError("Painting titles must contain letters or numbers.")


def validate_image_upload(image_bytes: bytes) -> str:
    if not image_bytes:
        raise ValueError("Choose an image file before uploading.")
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            image_format = image.format
            image.verify()
    except (UnidentifiedImageError, OSError) as error:
        raise ValueError("The uploaded file is not a valid supported image.") from error
    if image_format not in _SUPPORTED_IMAGE_FORMATS:
        raise ValueError("Use a JPG, PNG, or WEBP image.")
    return _SUPPORTED_IMAGE_FORMATS[image_format]


def _normalised_titles(details: PaintingDetails) -> tuple[str, str]:
    return (
        normalise_answer(details.polish_title),
        normalise_answer(details.english_title),
    )


def _row_titles(sheet, row_number: int) -> tuple[str, str]:
    return tuple(
        str(sheet.cell(row=row_number, column=column).value or "").strip()
        for column in _TITLE_COLUMNS
    )


def _existing_matches(
    sheet,
    details: PaintingDetails,
) -> tuple[tuple[SimilarPainting, ...], tuple[SimilarPainting, ...]]:
    incoming_titles = _normalised_titles(details)
    exact_matches: list[SimilarPainting] = []
    similar_matches: list[tuple[int, SimilarPainting]] = []
    for row_number in range(2, sheet.max_row + 1):
        painting_id = sheet.cell(row=row_number, column=1).value
        if painting_id is None or not str(painting_id).strip():
            continue
        existing_titles = _row_titles(sheet, row_number)
        normalised_existing = tuple(
            normalise_answer(title) for title in existing_titles
        )
        if set(incoming_titles) & set(normalised_existing):
            exact_matches.append(
                SimilarPainting(
                    painting_id=str(painting_id),
                    polish_title=existing_titles[0],
                    english_title=existing_titles[1],
                    artist=str(sheet.cell(row=row_number, column=4).value or ""),
                )
            )
            continue

        distances = [
            levenshtein_distance(incoming_title, existing_title)
            for incoming_title in incoming_titles
            for existing_title in normalised_existing
            if incoming_title
            and existing_title
            and min(len(incoming_title), len(existing_title)) >= 5
        ]
        if not distances:
            continue
        distance = min(distances)
        title_length = min(
            len(title)
            for title in incoming_titles
            if title
        )
        tolerance = min(3, max(1, math.ceil(title_length * 0.2)))
        if distance <= tolerance:
            similar_matches.append(
                (
                    distance,
                    SimilarPainting(
                        painting_id=str(painting_id),
                        polish_title=existing_titles[0],
                        english_title=existing_titles[1],
                        artist=str(sheet.cell(row=row_number, column=4).value or ""),
                    ),
                )
            )

    similar_matches.sort(key=lambda match: match[0])
    return (
        tuple(exact_matches),
        tuple(match for _, match in similar_matches),
    )


def _numeric_id(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _next_painting_id(sheet) -> str:
    used_ids = {
        painting_id
        for row in sheet.iter_rows(min_row=2, min_col=1, max_col=1, values_only=True)
        if (painting_id := _numeric_id(row[0])) is not None
    }
    used_ids.update(
        image_id
        for image_path in IMAGES_DIRECTORY.iterdir()
        if image_path.is_file()
        and (image_id := _numeric_id(image_path.stem)) is not None
    )
    return str(max(used_ids, default=-1) + 1)


def _last_content_row(sheet) -> int:
    for row_number in range(sheet.max_row, 1, -1):
        if any(
            sheet.cell(row=row_number, column=column).value is not None
            for column in range(1, 9)
        ):
            return row_number
    return 1


def _copy_row_style(sheet, source_row: int, target_row: int) -> None:
    if source_row <= 1:
        return
    for column in range(1, 9):
        source = sheet.cell(row=source_row, column=column)
        target = sheet.cell(row=target_row, column=column)
        if source.has_style:
            target._style = copy(source._style)
        if source.number_format:
            target.number_format = source.number_format


def _remove_temp_file(path: Path | None) -> None:
    if path is None:
        return
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def add_painting(
    image_bytes: bytes,
    details: PaintingDetails,
    *,
    confirm_similar: bool = False,
) -> UploadResult:
    _validate_details(details)
    image_extension = validate_image_upload(image_bytes)
    if not IMAGES_DIRECTORY.is_dir():
        raise ValueError(f"Painting image folder not found: {IMAGES_DIRECTORY}")
    if not WORKBOOK_PATH.is_file():
        raise ValueError(f"Paintings workbook not found: {WORKBOOK_PATH}")

    workbook = load_workbook(WORKBOOK_PATH)
    image_temp_path: Path | None = None
    workbook_temp_path: Path | None = None
    image_path: Path | None = None
    try:
        if not workbook.worksheets:
            raise ValueError("The paintings workbook does not contain a worksheet.")
        sheet = workbook.worksheets[0]
        exact_matches, similar_matches = _existing_matches(sheet, details)
        if exact_matches:
            raise ExactDuplicateError(exact_matches)
        if similar_matches and not confirm_similar:
            raise SimilarTitlesError(similar_matches)

        painting_id = _next_painting_id(sheet)
        image_path = IMAGES_DIRECTORY / f"{painting_id}{image_extension}"
        if image_path.exists():
            raise FileExistsError(f"Image already exists for painting ID {painting_id}.")

        last_content_row = _last_content_row(sheet)
        new_row = last_content_row + 1
        _copy_row_style(sheet, last_content_row, new_row)
        row_values = (
            int(painting_id),
            details.polish_title.strip(),
            details.english_title.strip(),
            details.artist.strip(),
            None,
            details.category.strip(),
            details.subcategory.strip(),
            details.year.strip(),
        )
        for column, value in enumerate(row_values, start=1):
            sheet.cell(row=new_row, column=column, value=value)

        with tempfile.NamedTemporaryFile(
            prefix="painting-upload-",
            suffix=image_extension,
            dir=IMAGES_DIRECTORY,
            delete=False,
        ) as image_temp:
            image_temp_path = Path(image_temp.name)
            image_temp.write(image_bytes)
            image_temp.flush()
            os.fsync(image_temp.fileno())

        with tempfile.NamedTemporaryFile(
            prefix="paintings-workbook-",
            suffix=".xlsx",
            dir=WORKBOOK_PATH.parent,
            delete=False,
        ) as workbook_temp:
            workbook_temp_path = Path(workbook_temp.name)
        workbook.save(workbook_temp_path)
        workbook.close()

        if image_path.exists():
            raise FileExistsError(f"Image already exists for painting ID {painting_id}.")
        os.replace(image_temp_path, image_path)
        image_temp_path = None
        try:
            os.replace(workbook_temp_path, WORKBOOK_PATH)
            workbook_temp_path = None
        except OSError:
            _remove_temp_file(image_path)
            image_path = None
            raise

        return UploadResult(painting_id=painting_id, image_path=image_path)
    finally:
        _remove_temp_file(image_temp_path)
        _remove_temp_file(workbook_temp_path)
        workbook.close()
