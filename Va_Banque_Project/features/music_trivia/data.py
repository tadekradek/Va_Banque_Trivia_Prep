import re
import sqlite3
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from shared.config import DATABASE_DIR


DATABASE_PATH = DATABASE_DIR / "music_trivia_world.sqlite3"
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
def load_songs(database_path: Path = DATABASE_PATH) -> tuple[Song, ...]:
    if not database_path.is_file():
        raise ValueError(f"Music trivia database not found: {database_path}")
    try:
        with closing(sqlite3.connect(database_path)) as connection:
            connection.row_factory = sqlite3.Row
            reader = connection.execute('SELECT * FROM "records"')
            headers = {
                str(header).strip().casefold()
                for header in (
                    row[1]
                    for row in connection.execute(
                        'PRAGMA table_info("records")'
                    )
                )
            }
            if not {"position", "artist", "name", "year"} <= headers:
                raise ValueError(
                    "Music trivia database must contain position, artist, name, "
                    f"and year columns: {database_path}"
                )

            songs: list[Song] = []
            seen_positions: set[int] = set()
            for row_number, row in enumerate(reader, start=2):
                normalized_row = {
                    str(key).strip().casefold(): (value or "").strip()
                    for key, value in dict(row).items()
                }
                if not any(normalized_row.values()):
                    continue
                try:
                    position = int(normalized_row["position"])
                    year = int(normalized_row["year"])
                except (KeyError, ValueError) as error:
                    raise ValueError(
                        f"Music trivia database row {row_number} has an invalid "
                        "position or year."
                    ) from error

                artist = normalized_row.get("artist", "")
                title = normalized_row.get("name", "")
                if not artist or not title:
                    raise ValueError(
                        f"Music trivia database row {row_number} must include an "
                        "artist and song title."
                    )
                if position in seen_positions:
                    raise ValueError(
                        f"Music trivia database contains duplicate position "
                        f"{position}."
                    )
                seen_positions.add(position)
                songs.append(Song(position, artist, title, year))
    except sqlite3.Error as error:
        raise ValueError(
            f"Could not read the music trivia database: {database_path}"
        ) from error

    if not songs:
        raise ValueError(f"Music trivia database contains no songs: {database_path}")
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
