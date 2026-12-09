from __future__ import annotations

from copy import copy
from dataclasses import dataclass
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from openpyxl import load_workbook
from PIL import Image, UnidentifiedImageError

from features.paintings_world.data import (
    IMAGES_DIRECTORY,
    WORKBOOK_PATH,
    preferred_painting_image_path,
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
_INVENTORY_IMAGE_EXTENSIONS = {".bmp", ".jpg", ".jpeg", ".png", ".webp"}
_DEFAULT_BIN_DIRECTORY = Path(r"G:\Paintings_World_Bin")
_INVALID_FILENAME_CHARACTERS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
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


@dataclass(frozen=True)
class DeleteResult:
    painting_id: str
    archived_image_path: Path
    archived_info_path: Path
    additional_archived_image_paths: tuple[Path, ...] = ()
    quarantined_duplicate_image_paths: tuple[Path, ...] = ()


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


def _first_empty_row(sheet) -> int:
    for row_number in range(2, sheet.max_row + 1):
        if all(
            cell.value is None
            or (isinstance(cell.value, str) and not cell.value.strip())
            for cell in sheet[row_number][:8]
        ):
            return row_number
    return sheet.max_row + 1


def _is_blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _archive_component(value: str) -> str:
    return _INVALID_FILENAME_CHARACTERS.sub("_", value).strip(" .") or "unknown"


def _delete_archive_paths(
    bin_directory: Path,
    details: tuple[str, str, str, str, str, str],
    image_extension: str,
) -> tuple[Path, Path]:
    archive_stem = (
        f"{_archive_component(details[0])}_{_archive_component(details[2])}"
    )
    info_path = bin_directory / "Info" / f"{archive_stem}.txt"
    if info_path.exists():
        raise FileExistsError(f"An archived information file already exists: {info_path}")

    pictures_directory = bin_directory / "Pictures"
    image_path = pictures_directory / f"{archive_stem}{image_extension}"
    suffix = 2
    while image_path.exists():
        image_path = pictures_directory / (
            f"{archive_stem}_{suffix}{image_extension}"
        )
        suffix += 1
    return info_path, image_path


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

        new_row = _first_empty_row(sheet)
        _copy_row_style(sheet, new_row - 1, new_row)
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


def delete_painting(
    painting_id: str,
    *,
    bin_directory: Path = _DEFAULT_BIN_DIRECTORY,
) -> DeleteResult:
    numeric_painting_id = _numeric_id(painting_id)
    if numeric_painting_id is None:
        raise ValueError(f"Painting ID must be numeric: {painting_id!r}")
    if not WORKBOOK_PATH.is_file():
        raise ValueError(f"Paintings workbook not found: {WORKBOOK_PATH}")
    if not IMAGES_DIRECTORY.is_dir():
        raise ValueError(f"Painting image folder not found: {IMAGES_DIRECTORY}")

    workbook = load_workbook(WORKBOOK_PATH)
    workbook_temp_path: Path | None = None
    info_temp_path: Path | None = None
    workbook_is_open = True
    committed = False
    info_archived = False
    staged_images: list[tuple[Path, Path]] = []
    reindexed_images: list[tuple[Path, Path]] = []
    archived_image_staging: list[tuple[Path, Path, Path]] = []
    archived_image_finalized: list[tuple[Path, Path]] = []
    duplicate_image_staging: list[tuple[Path, Path, Path]] = []
    duplicate_image_finalized: list[tuple[Path, Path]] = []
    archived_info_path: Path | None = None
    archived_image_path: Path | None = None
    additional_archived_image_paths: tuple[Path, ...] = ()
    quarantined_duplicate_image_paths: tuple[Path, ...] = ()

    try:
        if not workbook.worksheets:
            raise ValueError("The paintings workbook does not contain a worksheet.")
        sheet = workbook.worksheets[0]
        column_count = max(8, sheet.max_column)
        original_max_row = sheet.max_row
        row_values = [
            (
                row_number,
                tuple(
                    sheet.cell(row=row_number, column=column).value
                    for column in range(1, column_count + 1)
                ),
            )
            for row_number in range(2, original_max_row + 1)
        ]
        last_inventory_row = max(
            (
                row_number
                for row_number, values in row_values
                if _numeric_id(values[0]) is not None
            ),
            default=1,
        )
        records: list[tuple[int, tuple[object, ...]]] = []
        seen_ids: set[int] = set()
        for row_number, values in row_values:
            if all(_is_blank(value) for value in values):
                continue
            row_id = _numeric_id(values[0])
            if row_id is None:
                is_category_metadata = (
                    row_number > last_inventory_row
                    and all(
                        _is_blank(value)
                        for column_index, value in enumerate(values)
                        if column_index != 6
                    )
                )
                if is_category_metadata:
                    continue
                raise ValueError(
                    f"Inventory row {row_number} has content but no numeric ID."
                )
            if row_id in seen_ids:
                raise ValueError(f"Duplicate painting ID in workbook: {row_id}")
            seen_ids.add(row_id)
            records.append((row_id, values))

        deleted_records = [
            record for record in records if record[0] == numeric_painting_id
        ]
        if len(deleted_records) != 1:
            raise ValueError(
                f"Expected one inventory row for painting ID "
                f"{numeric_painting_id}; found {len(deleted_records)}."
            )
        deleted_record = deleted_records[0]
        deleted_values = deleted_record[1]
        archived_details = tuple(
            "" if deleted_values[column - 1] is None
            else str(deleted_values[column - 1]).strip()
            for column in (2, 3, 4, 6, 7, 8)
        )
        if not archived_details[0] or not archived_details[2]:
            raise ValueError("The painting needs a Polish title and artist to archive.")

        inventory_ids = {record[0] for record in records}
        image_paths_by_id: dict[int, list[Path]] = {}
        numeric_image_paths: list[tuple[int, Path]] = []
        for image_path in IMAGES_DIRECTORY.iterdir():
            if (
                not image_path.is_file()
                or image_path.suffix.lower() not in _INVENTORY_IMAGE_EXTENSIONS
            ):
                continue
            image_id = _numeric_id(image_path.stem)
            if image_id is None:
                continue
            numeric_image_paths.append((image_id, image_path))
            image_paths_by_id.setdefault(image_id, []).append(image_path)

        missing_image_ids = sorted(inventory_ids - image_paths_by_id.keys())
        orphan_image_ids = sorted(image_paths_by_id.keys() - inventory_ids)
        if missing_image_ids:
            raise ValueError(
                f"Inventory paintings have no matching image files: {missing_image_ids}."
            )
        if orphan_image_ids:
            raise ValueError(
                f"Image files have no matching inventory rows: {orphan_image_ids}."
            )
        preferred_images = {
            image_id: preferred_painting_image_path(paths)
            for image_id, paths in image_paths_by_id.items()
        }
        original_image_path = preferred_images[numeric_painting_id]
        bin_directory = Path(bin_directory)
        info_directory = bin_directory / "Info"
        pictures_directory = bin_directory / "Pictures"
        info_directory.mkdir(parents=True, exist_ok=True)
        pictures_directory.mkdir(parents=True, exist_ok=True)
        archived_info_path, archived_image_path = _delete_archive_paths(
            bin_directory,
            archived_details,
            original_image_path.suffix,
        )
        archived_image_sources = [
            original_image_path,
            *(
                image_path
                for image_path in image_paths_by_id[numeric_painting_id]
                if image_path != original_image_path
            ),
        ]
        planned_archive_paths = {archived_image_path}
        extra_archived_paths: list[Path] = []
        for duplicate_number, image_path in enumerate(
            archived_image_sources[1:],
            start=1,
        ):
            suffix_number = duplicate_number
            candidate_path = pictures_directory / (
                f"{archived_image_path.stem}_duplicate_{suffix_number}"
                f"{image_path.suffix}"
            )
            while candidate_path.exists() or candidate_path in planned_archive_paths:
                suffix_number += 1
                candidate_path = pictures_directory / (
                    f"{archived_image_path.stem}_duplicate_{suffix_number}"
                    f"{image_path.suffix}"
                )
            extra_archived_paths.append(candidate_path)
            planned_archive_paths.add(candidate_path)
        additional_archived_image_paths = tuple(extra_archived_paths)

        survivors = [
            record for record in records if record[0] != numeric_painting_id
        ]
        duplicate_sources = [
            image_path
            for image_id, paths in image_paths_by_id.items()
            if image_id != numeric_painting_id
            for image_path in paths
            if image_path != preferred_images[image_id]
        ]
        duplicate_directory = IMAGES_DIRECTORY / "_duplicates"
        planned_quarantine_paths: set[Path] = set()
        quarantine_destinations: list[Path] = []
        for image_path in duplicate_sources:
            candidate_path = duplicate_directory / image_path.name
            suffix_number = 2
            while (
                candidate_path.exists()
                or candidate_path in planned_quarantine_paths
            ):
                candidate_path = duplicate_directory / (
                    f"{image_path.stem}_{suffix_number}{image_path.suffix}"
                )
                suffix_number += 1
            quarantine_destinations.append(candidate_path)
            planned_quarantine_paths.add(candidate_path)
        quarantined_duplicate_image_paths = tuple(quarantine_destinations)

        source_images = {
            image_path.resolve()
            for _, image_path in numeric_image_paths
        }
        image_moves: list[tuple[Path, Path]] = []
        for new_id, (old_id, _) in enumerate(survivors):
            source_path = preferred_images[old_id]
            target_path = IMAGES_DIRECTORY / f"{new_id}{source_path.suffix}"
            if target_path.exists() and target_path.resolve() not in source_images:
                raise FileExistsError(
                    f"Cannot reindex painting image; target already exists: "
                    f"{target_path}"
                )
            image_moves.append((source_path, target_path))

        for new_id, (_, values) in enumerate(survivors):
            new_row = new_id + 2
            for column in range(1, column_count + 1):
                value = new_id if column == 1 else values[column - 1]
                sheet.cell(row=new_row, column=column).value = value
        final_row = len(survivors) + 1
        for row_number in range(final_row + 1, last_inventory_row + 1):
            for column in range(1, column_count + 1):
                sheet.cell(row=row_number, column=column).value = None

        with tempfile.NamedTemporaryFile(
            prefix="paintings-workbook-delete-",
            suffix=".xlsx",
            dir=WORKBOOK_PATH.parent,
            delete=False,
        ) as workbook_temp:
            workbook_temp_path = Path(workbook_temp.name)
        workbook.save(workbook_temp_path)
        workbook.close()
        workbook_is_open = False

        info_temp_path = info_directory / f".delete-{uuid4().hex}.tmp"
        info_temp_path.write_text(
            json.dumps(list(archived_details), ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        archive_image_destinations = [
            archived_image_path,
            *additional_archived_image_paths,
        ]
        for source_path, target_path in zip(
            archived_image_sources,
            archive_image_destinations,
        ):
            staged_path = pictures_directory / (
                f".delete-{uuid4().hex}{source_path.suffix}"
            )
            os.replace(source_path, staged_path)
            archived_image_staging.append((source_path, staged_path, target_path))

        if quarantined_duplicate_image_paths:
            duplicate_directory.mkdir(parents=True, exist_ok=True)
            for source_path, target_path in zip(
                duplicate_sources,
                quarantined_duplicate_image_paths,
            ):
                staged_path = duplicate_directory / (
                    f".{source_path.name}.quarantine-{uuid4().hex}"
                )
                os.replace(source_path, staged_path)
                duplicate_image_staging.append(
                    (source_path, staged_path, target_path)
                )

        for source_path, _ in image_moves:
            staged_path = IMAGES_DIRECTORY / (
                f".{source_path.name}.reindex-{uuid4().hex}"
            )
            os.replace(source_path, staged_path)
            staged_images.append((source_path, staged_path))

        for (source_path, staged_path), (_, target_path) in zip(
            staged_images,
            image_moves,
        ):
            os.replace(staged_path, target_path)
            reindexed_images.append((staged_path, target_path))

        for _, staged_path, target_path in archived_image_staging:
            os.replace(staged_path, target_path)
            archived_image_finalized.append((staged_path, target_path))
        for _, staged_path, target_path in duplicate_image_staging:
            os.replace(staged_path, target_path)
            duplicate_image_finalized.append((staged_path, target_path))

        os.replace(info_temp_path, archived_info_path)
        info_temp_path = None
        info_archived = True
        os.replace(workbook_temp_path, WORKBOOK_PATH)
        workbook_temp_path = None
        committed = True
        return DeleteResult(
            painting_id=str(numeric_painting_id),
            archived_image_path=archived_image_path,
            archived_info_path=archived_info_path,
            additional_archived_image_paths=additional_archived_image_paths,
            quarantined_duplicate_image_paths=quarantined_duplicate_image_paths,
        )
    finally:
        if workbook_is_open:
            workbook.close()
        if not committed:
            if info_archived and archived_info_path is not None:
                _remove_temp_file(archived_info_path)
            for staged_path, target_path in reversed(reindexed_images):
                if target_path.exists():
                    os.replace(target_path, staged_path)
            for source_path, staged_path in reversed(staged_images):
                if staged_path.exists():
                    os.replace(staged_path, source_path)
            for staged_path, target_path in reversed(duplicate_image_finalized):
                if target_path.exists():
                    os.replace(target_path, staged_path)
            for source_path, staged_path, _ in reversed(duplicate_image_staging):
                if staged_path.exists():
                    os.replace(staged_path, source_path)
            for staged_path, target_path in reversed(archived_image_finalized):
                if target_path.exists():
                    os.replace(target_path, staged_path)
            for source_path, staged_path, _ in reversed(archived_image_staging):
                if staged_path.exists():
                    os.replace(staged_path, source_path)
        _remove_temp_file(info_temp_path)
        _remove_temp_file(workbook_temp_path)
