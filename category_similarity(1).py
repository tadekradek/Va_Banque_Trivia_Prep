"""
category_similarity.py

Podobieństwo nazw kategorii (słowa, wyrażenia, odmiana, hierarchia) oraz baza
użytych odpowiedzi. Skrypt wybiera podobne kategorie i zwraca WSZYSTKIE ich
odpowiedzi jako "Zakazane odpowiedzi" (bez limitu i bez sprawdzania po generowaniu).
Zasada: lepiej wykluczyć za dużo tematów niż dopuścić powtórki, więc próg jest niski.
Tylko biblioteka standardowa. Opcjonalnie można podpiąć embeddingi (semantic_fn).
"""
from __future__ import annotations

import math
import re
import sqlite3
import unicodedata
from collections import Counter
from difflib import SequenceMatcher
from typing import Callable, Iterable

STOPWORDS = {"w", "we", "na", "z", "ze", "o", "oraz", "dla", "do", "od", "po",
             "pod", "przy", "u", "a", "i", "inne", "inna", "inny"}
STEM_LEN = 5       # "Francja", "Francji", "francuski" -> "franc"
FUZZY_MIN = 0.75   # próg miękkiego dopasowania słów (np. "rzeki" ~ "rzeka")


# --------------------------------------------------------------------------
# Normalizacja i tokenizacja
# --------------------------------------------------------------------------
def normalize(text: str) -> str:
    """Małe litery, bez polskich znaków i interpunkcji."""
    text = text.replace("ł", "l").replace("Ł", "L")  # ł nie rozkłada się w NFKD
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def tokens(text: str, drop_stop: bool = True) -> list[str]:
    """Słowa sprowadzone do prefiksu (tani 'stemmer' dla polskiej fleksji)."""
    words = normalize(text).split()
    if drop_stop:
        words = [w for w in words if w not in STOPWORDS] or words
    return [w[:STEM_LEN] for w in words]


def token_credit(a: str, b: str) -> float:
    """1.0 dla identycznych, ułamek dla podobnych (Levenshtein-like), 0 dla reszty."""
    if a == b:
        return 1.0
    if len(a) < STEM_LEN or len(b) < STEM_LEN:  # krótkie słowa tylko dokładnie (góry != gry)
        return 0.0
    r = SequenceMatcher(None, a, b).ratio()
    return r if r >= FUZZY_MIN else 0.0


def coverage(a: list[str], b: list[str], weight: Callable[[str], float] = lambda t: 1.0) -> float:
    """Jaka część wagi tokenów 'a' jest (miękko) pokryta przez tokeny 'b'."""
    total = sum(weight(t) for t in a)
    if not total:
        return 0.0
    got = sum(weight(t) * max((token_credit(t, u) for u in b), default=0.0) for t in a)
    return got / total


def _bigrams(toks: list[str]) -> set[tuple[str, str]]:
    return set(zip(toks, toks[1:]))


def _char_ngrams(s: str, n: int = 3) -> Counter:
    s = f" {s} "
    return Counter(s[i:i + n] for i in range(len(s) - n + 1))


def _cosine(c1: Counter, c2: Counter) -> float:
    dot = sum(v * c2.get(k, 0) for k, v in c1.items())
    n1 = math.sqrt(sum(v * v for v in c1.values()))
    n2 = math.sqrt(sum(v * v for v in c2.values()))
    return dot / (n1 * n2) if n1 and n2 else 0.0


# --------------------------------------------------------------------------
# Podobieństwo nazw kategorii
# --------------------------------------------------------------------------
class Similarity:
    """
    score = 0.50 * zawieranie   (czy jedna nazwa mieści się w drugiej: Francja ⊂ Geografia Francji)
          + 0.20 * wzajemność   (czy pokrycie działa w obie strony)
          + 0.15 * wyrażenia    (zgodność par sąsiednich słów: "wojna polsko")
          + 0.15 * znaki        (cosinus 3-gramów znaków: literówki, odmiana)
    Słowa są ważone IDF z korpusu nazw: rzadkie słowo (Francji) liczy się bardziej
    niż pospolite (Geografia, Historia).
    """

    def __init__(self, corpus: Iterable[str] = (),
                 semantic_fn: Callable[[str, str], float] | None = None):
        docs = [set(tokens(t)) for t in corpus]
        self.n = len(docs)
        self.df = Counter(t for d in docs for t in d)
        self.semantic_fn = semantic_fn

    def weight(self, tok: str) -> float:
        return math.log((self.n + 1) / (self.df.get(tok, 0) + 1)) + 1.0

    def score(self, x: str, y: str) -> float:
        a, b = tokens(x), tokens(y)
        cab, cba = coverage(a, b, self.weight), coverage(b, a, self.weight)
        contain, balance = max(cab, cba), min(cab, cba)
        if len(a) >= 2 and len(b) >= 2:
            ba, bb = _bigrams(a), _bigrams(b)
            phrase = len(ba & bb) / min(len(ba), len(bb))
        else:
            phrase = contain  # brak wyrażeń do porównania
        char = _cosine(_char_ngrams(normalize(x)), _char_ngrams(normalize(y)))
        s = 0.5 * contain + 0.2 * balance + 0.15 * phrase + 0.15 * char
        if self.semantic_fn:
            s = max(s, self.semantic_fn(x, y))
        return min(s, 1.0)


def leaf(path: str) -> str:
    return path.split(">")[-1].strip()


def is_nested(p: str, q: str) -> bool:
    """Czy jedna ścieżka jest przodkiem drugiej (zakresy się zawierają)."""
    a = [normalize(x) for x in p.split(">")]
    b = [normalize(x) for x in q.split(">")]
    if len(a) > len(b):
        a, b = b, a
    return len(a) < len(b) and b[:len(a)] == a


# --------------------------------------------------------------------------
# Baza użytych odpowiedzi
# --------------------------------------------------------------------------
class AnswerStore:
    def __init__(self, db_path: str = "vabanque_answers.sqlite", threshold: float = 0.4,
                 semantic_fn: Callable[[str, str], float] | None = None):
        self.db = sqlite3.connect(db_path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS used_answers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category_path TEXT NOT NULL,
            answer TEXT NOT NULL,
            clue TEXT,
            difficulty INTEGER,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_cat ON used_answers(category_path)")
        self.threshold = threshold
        self.semantic_fn = semantic_fn

    def save(self, category_path: str, answer: str, clue: str | None = None,
             difficulty: int | None = None) -> None:
        self.db.execute(
            "INSERT INTO used_answers (category_path, answer, clue, difficulty) VALUES (?,?,?,?)",
            (category_path, answer, clue, difficulty))
        self.db.commit()

    def similar_categories(self, category_path: str, top_k: int | None = None) -> list[tuple[float, str]]:
        paths = [r[0] for r in self.db.execute("SELECT DISTINCT category_path FROM used_answers")]
        sim = Similarity([leaf(p) for p in paths], self.semantic_fn)
        scored = []
        for p in paths:
            s = 1.0 if is_nested(p, category_path) else sim.score(leaf(p), leaf(category_path))
            if s >= self.threshold:
                scored.append((round(s, 3), p))
        return sorted(scored, reverse=True)[:top_k]

    def forbidden_answers(self, category_path: str, max_answers: int | None = None) -> list[str]:
        """Wszystkie odpowiedzi z podobnych kategorii (najpierw z najbardziej podobnych,
        od najnowszych). max_answers=None oznacza brak limitu."""
        out: list[str] = []
        seen: set[str] = set()
        for _, path in self.similar_categories(category_path):
            rows = self.db.execute(
                "SELECT answer FROM used_answers WHERE category_path = ? ORDER BY id DESC", (path,))
            for (ans,) in rows:
                key = normalize(ans)
                if key not in seen:
                    seen.add(key)
                    out.append(ans)
                    if max_answers and len(out) >= max_answers:
                        return out
        return out


def forbidden_line(answers: list[str]) -> str | None:
    """Linia do message albo None (wtedy pomiń pole całkowicie)."""
    return "Zakazane odpowiedzi: " + "; ".join(answers) if answers else None


def borderline_pairs(names: list[str], lo: float = 0.3, hi: float = 0.7) -> None:
    """Wypisuje pary nazw z przedziału [lo, hi]: pomoc przy doborze progu."""
    from itertools import combinations
    sim = Similarity(names)
    rows = sorted(((sim.score(a, b), a, b) for a, b in combinations(names, 2)), reverse=True)
    for sc, a, b in rows:
        if lo <= sc <= hi:
            print(f"{sc:.2f}  {a}  |  {b}")


# --------------------------------------------------------------------------
# Demo / kalibracja progu:  python category_similarity.py
# --------------------------------------------------------------------------
if __name__ == "__main__":
    names = ["Francja", "Geografia Francji", "Miasta Francji", "Rzeki Francji", "Rzeki Polski",
             "Wojny Rzeczypospolitej", "Wojna polsko-bolszewicka", "Epoka kamienia", "Kamień łupany",
             "Sporty rakietowe", "Inne sporty rakietowe", "Góry", "Gry", "Muzyka klasyczna",
             "Muzyka rozrywkowa", "Ptaki w Polsce", "Ptaki Polski", "Geografia Polski",
             "Geografia Europy", "Historia Polski", "Historia Francji", "Mitologia grecka",
             "Mitologia rzymska"]
    sim = Similarity(names)
    pairs = [("Francja", "Geografia Francji"), ("Francja", "Miasta Francji"),
             ("Geografia Francji", "Miasta Francji"), ("Rzeki Francji", "Rzeki Polski"),
             ("Wojny Rzeczypospolitej", "Wojna polsko-bolszewicka"),
             ("Epoka kamienia", "Kamień łupany"), ("Sporty rakietowe", "Inne sporty rakietowe"),
             ("Góry", "Gry"), ("Muzyka klasyczna", "Muzyka rozrywkowa"),
             ("Ptaki w Polsce", "Ptaki Polski"), ("Geografia Polski", "Geografia Europy"),
             ("Historia Polski", "Historia Francji"), ("Mitologia grecka", "Mitologia rzymska"),
             ("Francja", "Historia Francji")]
    print("--- podobieństwo kategorii ---")
    for x, y in pairs:
        print(f"{sim.score(x, y):.2f}  {x}  |  {y}")

    print("--- ścieżki zagnieżdżone ---")
    print(is_nested("Historia > Historia Polski", "Historia > Historia Polski > Wojny Rzeczypospolitej"))
    print(is_nested("Historia > Historia Polski", "Historia > Historia Francji"))

    print("--- baza ---")
    store = AnswerStore(":memory:")
    store.save("Geografia > Europa > Francja", "Paryż")
    store.save("Geografia > Europa > Francja > Miasta Francji", "Lyon")
    store.save("Geografia > Europa > Francja > Rzeki Francji", "Loara")
    store.save("Geografia > Polska > Rzeki Polski", "Wisła")
    store.save("Sport > Sporty rakietowe", "Badminton")
    print(store.similar_categories("Geografia > Europa > Francja"))
    print(store.forbidden_answers("Geografia > Europa > Francja"))
    print(store.forbidden_answers("Geografia > Europa > Rzeki Francji"))
    print(store.forbidden_answers("Sport > Sporty rakietowe > Inne sporty rakietowe"))
    print(forbidden_line(store.forbidden_answers("Geografia > Europa > Francja")))
    print(forbidden_line(store.forbidden_answers("Nauki przyrodnicze > Biologia")))  # None: brak podobnych
