import csv
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from shared.config import PROJECT_DIR


CSV_PATH = PROJECT_DIR.parent / "music_trivia_world.csv"
_ARTIST_SEPARATOR = re.compile(
    r"\s*(?:,|&|\band\b|\bfeat(?:uring)?\.?|\bft\.?)\s*",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Song:
    position: int
    artist: str
    title: str
    year: int


@lru_cache(maxsize=1)
def load_songs(path: Path = CSV_PATH) -> tuple[Song, ...]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as csv_file:
            reader = csv.DictReader(csv_file)
            headers = {
                header.strip().casefold()
                for header in (reader.fieldnames or [])
                if header is not None
            }
            if not {"position", "artist", "name", "year"} <= headers:
                raise ValueError(
                    "Music trivia CSV must contain position, artist, name, and "
                    f"year columns: {path}"
                )

            songs: list[Song] = []
            seen_positions: set[int] = set()
            for row_number, row in enumerate(reader, start=2):
                if None in row:
                    raise ValueError(
                        f"Music trivia CSV row {row_number} has more values "
                        "than its header."
                    )
                normalized_row = {
                    key.strip().casefold(): (value or "").strip()
                    for key, value in row.items()
                    if key is not None
                }
                if not any(normalized_row.values()):
                    continue
                try:
                    position = int(normalized_row["position"])
                    year = int(normalized_row["year"])
                except (KeyError, ValueError) as error:
                    raise ValueError(
                        f"Music trivia CSV row {row_number} has an invalid "
                        "position or year."
                    ) from error

                artist = normalized_row.get("artist", "")
                title = normalized_row.get("name", "")
                if not artist or not title:
                    raise ValueError(
                        f"Music trivia CSV row {row_number} must include an "
                        "artist and song title."
                    )
                if position in seen_positions:
                    raise ValueError(
                        f"Music trivia CSV contains duplicate position "
                        f"{position}."
                    )
                seen_positions.add(position)
                songs.append(Song(position, artist, title, year))
    except FileNotFoundError as error:
        raise ValueError(f"Music trivia CSV not found: {path}") from error
    except UnicodeDecodeError as error:
        raise ValueError(f"Music trivia CSV is not valid UTF-8: {path}") from error

    if not songs:
        raise ValueError(f"Music trivia CSV contains no songs: {path}")
    return tuple(songs)


def normalize_answer(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    normalized = re.sub(r"[^\w]+", " ", normalized, flags=re.UNICODE)
    return " ".join(normalized.split())


def artist_credits(artist_names: tuple[str, ...]) -> tuple[str, ...]:
    credits = {
        part.strip()
        for artist_name in artist_names
        for part in _ARTIST_SEPARATOR.split(artist_name)
        if part.strip()
    }
    return tuple(sorted(credits, key=str.casefold))


def matches_artist_guess(guess: str, artist_names: tuple[str, ...]) -> bool:
    normalized_guess = normalize_answer(guess)
    if not normalized_guess:
        return False
    return any(
        normalize_answer(credit) == normalized_guess
        for credit in artist_credits(artist_names)
    )
