import math
import re
import unicodedata

from features.paintings_world.data import Painting


def normalise_answer(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    without_accents = "".join(
        character
        for character in decomposed
        if not unicodedata.combining(character)
    )
    return re.sub(r"[^a-z0-9]+", " ", without_accents).strip()


def levenshtein_distance(first: str, second: str) -> int:
    if len(first) < len(second):
        first, second = second, first
    previous_row = list(range(len(second) + 1))
    for row_index, first_character in enumerate(first, start=1):
        current_row = [row_index]
        for column_index, second_character in enumerate(second, start=1):
            current_row.append(
                min(
                    current_row[-1] + 1,
                    previous_row[column_index] + 1,
                    previous_row[column_index - 1]
                    + (first_character != second_character),
                )
            )
        previous_row = current_row
    return previous_row[-1]


def matches_answer(guess: str, expected: str) -> bool:
    normalised_guess = normalise_answer(guess)
    normalised_expected = normalise_answer(expected)
    if not normalised_guess or not normalised_expected:
        return False
    if normalised_guess == normalised_expected:
        return True
    if min(len(normalised_guess), len(normalised_expected)) < 5:
        return False
    tolerance = min(8, max(2, math.ceil(len(normalised_expected) * 0.3)))
    return levenshtein_distance(normalised_guess, normalised_expected) <= tolerance


def matching_title(guess: str, painting: Painting) -> str | None:
    normalised_guess = normalise_answer(guess)
    polish_title = normalise_answer(painting.polish_title)
    english_title = normalise_answer(painting.english_title)
    polish_distance = levenshtein_distance(normalised_guess, polish_title)
    english_distance = levenshtein_distance(normalised_guess, english_title)
    polish_matches = matches_answer(guess, painting.polish_title)
    english_matches = matches_answer(guess, painting.english_title)
    if not polish_matches and not english_matches:
        return None
    if polish_matches and (
        not english_matches or polish_distance <= english_distance
    ):
        return painting.polish_title
    return painting.english_title
