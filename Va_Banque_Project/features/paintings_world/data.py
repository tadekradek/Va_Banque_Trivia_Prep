import posixpath
import re
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree


WORKBOOK_PATH = Path(__file__).resolve().parents[3] / "paintings_world_final.xlsx"
IMAGES_DIRECTORY = Path(r"G:\Paintings_World")

_MAIN_NAMESPACE = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_DOCUMENT_RELATIONSHIPS = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
)
_PACKAGE_RELATIONSHIPS = (
    "http://schemas.openxmlformats.org/package/2006/relationships"
)
_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


@dataclass(frozen=True)
class Painting:
    painting_id: str
    polish_title: str
    english_title: str
    artist: str
    category: str
    details: tuple[tuple[str, str], ...]


def _column_index(cell_reference: str) -> int:
    letters = re.match(r"[A-Z]+", cell_reference)
    if letters is None:
        raise ValueError(f"Invalid spreadsheet cell reference: {cell_reference!r}")

    column = 0
    for letter in letters.group():
        column = column * 26 + ord(letter) - ord("A") + 1
    return column - 1


def _read_cell_value(
    cell: ElementTree.Element,
    shared_strings: list[str],
) -> str:
    cell_type = cell.get("t")
    if cell_type == "inlineStr":
        return "".join(
            text.text or ""
            for text in cell.iter(f"{{{_MAIN_NAMESPACE}}}t")
        )

    value = cell.find(f"{{{_MAIN_NAMESPACE}}}v")
    if value is None or value.text is None:
        return ""
    if cell_type == "s":
        try:
            return shared_strings[int(value.text)]
        except (IndexError, ValueError) as error:
            raise ValueError("The workbook contains an invalid shared string index.") from error
    return value.text


def _worksheet_path(archive: zipfile.ZipFile) -> str:
    workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    relationships = ElementTree.fromstring(
        archive.read("xl/_rels/workbook.xml.rels")
    )
    targets = {
        relationship.get("Id"): relationship.get("Target")
        for relationship in relationships.findall(
            f"{{{_PACKAGE_RELATIONSHIPS}}}Relationship"
        )
    }
    sheet = workbook.find(
        f"{{{_MAIN_NAMESPACE}}}sheets/{{{_MAIN_NAMESPACE}}}sheet"
    )
    if sheet is None:
        raise ValueError("The paintings workbook does not contain a worksheet.")

    relationship_id = sheet.get(f"{{{_DOCUMENT_RELATIONSHIPS}}}id")
    target = targets.get(relationship_id)
    if not target:
        raise ValueError("Could not locate the first worksheet in the workbook.")
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join("xl", target))


@lru_cache(maxsize=1)
def load_paintings() -> tuple[Painting, ...]:
    try:
        with zipfile.ZipFile(WORKBOOK_PATH) as archive:
            shared_strings: list[str] = []
            if "xl/sharedStrings.xml" in archive.namelist():
                shared_string_root = ElementTree.fromstring(
                    archive.read("xl/sharedStrings.xml")
                )
                shared_strings = [
                    "".join(
                        text.text or ""
                        for text in item.iter(f"{{{_MAIN_NAMESPACE}}}t")
                    )
                    for item in shared_string_root.findall(
                        f"{{{_MAIN_NAMESPACE}}}si"
                    )
                ]

            worksheet = ElementTree.fromstring(
                archive.read(_worksheet_path(archive))
            )
    except FileNotFoundError as error:
        raise ValueError(f"Paintings workbook not found: {WORKBOOK_PATH}") from error
    except zipfile.BadZipFile as error:
        raise ValueError(f"Paintings workbook is not a valid .xlsx file: {WORKBOOK_PATH}") from error

    rows = worksheet.findall(
        f".//{{{_MAIN_NAMESPACE}}}sheetData/{{{_MAIN_NAMESPACE}}}row"
    )
    if len(rows) < 2:
        raise ValueError("The paintings workbook does not contain any painting rows.")

    headers: dict[int, str] = {}
    for cell in rows[0].findall(f"{{{_MAIN_NAMESPACE}}}c"):
        headers[_column_index(cell.get("r", ""))] = _read_cell_value(
            cell, shared_strings
        ).strip()

    paintings: list[Painting] = []
    seen_ids: set[str] = set()
    for row in rows[1:]:
        row_values = {
            _column_index(cell.get("r", "")): _read_cell_value(
                cell, shared_strings
            ).strip()
            for cell in row.findall(f"{{{_MAIN_NAMESPACE}}}c")
        }
        painting_id = row_values.get(0, "")
        if not painting_id:
            continue
        if painting_id in seen_ids:
            raise ValueError(f"Duplicate painting ID in workbook: {painting_id}")
        seen_ids.add(painting_id)

        polish_title = row_values.get(1, "")
        english_title = row_values.get(2, "")
        artist = row_values.get(3, "")
        if not polish_title or not english_title or not artist:
            raise ValueError(
                f"Painting {painting_id} must have Polish and English titles and an artist."
            )

        details: list[tuple[str, str]] = []
        for column, value in sorted(row_values.items()):
            if column in (0, 1, 2, 3, 4) or not value:
                continue
            details.append((headers.get(column) or f"Column {column + 1}", value))
        paintings.append(
            Painting(
                painting_id=painting_id,
                polish_title=polish_title,
                english_title=english_title,
                artist=artist,
                category=row_values.get(5, ""),
                details=tuple(details),
            )
        )

    if not paintings:
        raise ValueError("No complete painting records were found in the workbook.")
    return tuple(paintings)


@lru_cache(maxsize=1)
def load_painting_images() -> dict[str, Path]:
    if not IMAGES_DIRECTORY.is_dir():
        raise ValueError(f"Painting image folder not found: {IMAGES_DIRECTORY}")
    image_paths_by_id: dict[str, list[Path]] = {}
    for image_path in IMAGES_DIRECTORY.iterdir():
        if image_path.is_file() and image_path.suffix.lower() in _IMAGE_EXTENSIONS:
            image_paths_by_id.setdefault(image_path.stem, []).append(image_path)
    return {
        painting_id: preferred_painting_image_path(image_paths)
        for painting_id, image_paths in image_paths_by_id.items()
    }


def preferred_painting_image_path(image_paths: tuple[Path, ...] | list[Path]) -> Path:
    """Choose the largest file as canonical when an ID has duplicate images."""
    if not image_paths:
        raise ValueError("At least one painting image path is required.")
    return max(
        image_paths,
        key=lambda image_path: (
            image_path.stat().st_size,
            image_path.suffix.casefold() == ".jpg",
            image_path.name.casefold(),
        ),
    )
