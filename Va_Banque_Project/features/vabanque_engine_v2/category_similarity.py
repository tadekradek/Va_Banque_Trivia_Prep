from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher
import math
import re
import unicodedata
from pathlib import Path

from features.vabanque_engine.saved_categories import (
    DATABASE_PATH,
    SavedCategoryRecord,
    leaf_category_name,
    load_saved_categories,
)


SIMILARITY_THRESHOLD = 0.6
_STOPWORDS = {
    "w",
    "we",
    "na",
    "z",
    "ze",
    "o",
    "oraz",
    "dla",
    "do",
    "od",
    "po",
    "pod",
    "przy",
    "u",
    "a",
    "i",
    "inne",
    "inna",
    "inny",
}
_STEM_LENGTH = 5
_FUZZY_MINIMUM = 0.75


@dataclass(frozen=True)
class SimilarCategory:
    category_path: str
    similarity: float
    answers: tuple[str, ...]


def find_similar_categories(
    category_path: str,
    *,
    database_path: Path = DATABASE_PATH,
) -> tuple[SimilarCategory, ...]:
    if not category_path.strip():
        raise ValueError("A category path is required.")

    records = load_saved_categories(database_path)
    categories: dict[str, tuple[str, list[str]]] = {}
    answer_keys_by_category: dict[str, set[str]] = {}
    for record in records:
        path = _saved_category_path(record)
        key = normalize(path)
        if key not in categories:
            categories[key] = (path, [])
        seen_answers = answer_keys_by_category.setdefault(key, set())
        answers = categories[key][1]
        for question in reversed(record.questions):
            answer_key = normalize(question.answer)
            if answer_key and answer_key not in seen_answers:
                seen_answers.add(answer_key)
                answers.append(question.answer)

    if not categories:
        return ()

    paths = tuple(path for path, _answers in categories.values())
    similarity = Similarity(leaf(path) for path in paths)
    candidate_leaf = leaf(category_path)
    scored: list[tuple[float, str, tuple[str, ...]]] = []
    for _key, (path, answers) in categories.items():
        saved_leaf = leaf(path)
        if normalize(saved_leaf) == normalize(candidate_leaf):
            score = 1.0
        elif is_nested(path, category_path):
            score = 1.0
        else:
            score = similarity.score(saved_leaf, candidate_leaf)
        score = round(score, 3)
        if score >= SIMILARITY_THRESHOLD:
            scored.append((score, path, tuple(answers)))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return tuple(
        SimilarCategory(path, score, answers)
        for score, path, answers in scored
    )


def forbidden_answers_from_matches(
    matches: Iterable[SimilarCategory],
) -> tuple[str, ...]:
    answers: list[str] = []
    seen: set[str] = set()
    for match in matches:
        for answer in match.answers:
            key = normalize(answer)
            if key and key not in seen:
                seen.add(key)
                answers.append(answer)
    return tuple(answers)


def normalize(text: str) -> str:
    text = text.replace("ł", "l").replace("Ł", "L")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(
        character
        for character in text
        if not unicodedata.combining(character)
    )
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def leaf(path: str) -> str:
    return leaf_category_name(path)


def is_nested(first_path: str, second_path: str) -> bool:
    first = [normalize(part) for part in first_path.split(">")]
    second = [normalize(part) for part in second_path.split(">")]
    if len(first) > len(second):
        first, second = second, first
    return len(first) < len(second) and second[: len(first)] == first


class Similarity:
    def __init__(
        self,
        corpus: Iterable[str] = (),
        semantic_fn: Callable[[str, str], float] | None = None,
    ):
        documents = [set(tokens(text)) for text in corpus]
        self.document_count = len(documents)
        self.document_frequency = Counter(
            token for document in documents for token in document
        )
        self.semantic_fn = semantic_fn

    def weight(self, token: str) -> float:
        return (
            math.log(
                (self.document_count + 1)
                / (self.document_frequency.get(token, 0) + 1)
            )
            + 1.0
        )

    def score(self, first: str, second: str) -> float:
        first_tokens = tokens(first)
        second_tokens = tokens(second)
        first_coverage = coverage(
            first_tokens,
            second_tokens,
            self.weight,
        )
        second_coverage = coverage(
            second_tokens,
            first_tokens,
            self.weight,
        )
        containment = max(first_coverage, second_coverage)
        balance = min(first_coverage, second_coverage)
        if len(first_tokens) >= 2 and len(second_tokens) >= 2:
            first_bigrams = _bigrams(first_tokens)
            second_bigrams = _bigrams(second_tokens)
            phrase = len(first_bigrams & second_bigrams) / min(
                len(first_bigrams),
                len(second_bigrams),
            )
        else:
            phrase = containment
        character_similarity = _cosine(
            _character_ngrams(normalize(first)),
            _character_ngrams(normalize(second)),
        )
        score = (
            0.5 * containment
            + 0.2 * balance
            + 0.15 * phrase
            + 0.15 * character_similarity
        )
        if self.semantic_fn:
            score = max(score, self.semantic_fn(first, second))
        return min(score, 1.0)


def tokens(text: str) -> list[str]:
    words = normalize(text).split()
    words = [word for word in words if word not in _STOPWORDS] or words
    return [word[:_STEM_LENGTH] for word in words]


def _token_credit(first: str, second: str) -> float:
    if first == second:
        return 1.0
    if len(first) < _STEM_LENGTH or len(second) < _STEM_LENGTH:
        return 0.0
    ratio = SequenceMatcher(None, first, second).ratio()
    return ratio if ratio >= _FUZZY_MINIMUM else 0.0


def coverage(
    first: list[str],
    second: list[str],
    weight: Callable[[str], float] | None = None,
) -> float:
    token_weight = weight or (lambda _token: 1.0)
    total = sum(token_weight(token) for token in first)
    if not total:
        return 0.0
    matched_weight = sum(
        token_weight(token)
        * max(
            (_token_credit(token, other) for other in second),
            default=0.0,
        )
        for token in first
    )
    return matched_weight / total


def _bigrams(tokens_: list[str]) -> set[tuple[str, str]]:
    return set(zip(tokens_, tokens_[1:]))


def _character_ngrams(text: str, n: int = 3) -> Counter[str]:
    padded_text = f" {text} "
    return Counter(
        padded_text[index : index + n]
        for index in range(len(padded_text) - n + 1)
    )


def _cosine(first: Counter[str], second: Counter[str]) -> float:
    dot_product = sum(
        value * second.get(token, 0)
        for token, value in first.items()
    )
    first_norm = math.sqrt(sum(value * value for value in first.values()))
    second_norm = math.sqrt(sum(value * value for value in second.values()))
    return (
        dot_product / (first_norm * second_norm)
        if first_norm and second_norm
        else 0.0
    )


def _saved_category_path(record: SavedCategoryRecord) -> str:
    category = leaf_category_name(record.category)
    root = record.level_1_hierarchy.strip()
    if normalize(category) == normalize(root):
        return category
    return f"{root} > {category}"
