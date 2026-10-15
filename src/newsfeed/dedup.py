"""Удаление дублей: одна новость приходит из нескольких каналов почти одинаковым текстом."""

import re
from collections import deque
from datetime import datetime, timezone

from rapidfuzz import fuzz

_URL = re.compile(r"https?://\S+")
_SOURCE_SUFFIX = re.compile(
    r"(\s*[:\-–—|]+\s*(bbg|bloomberg|wsj|reuters|cnbc|ft|axios|cnn|ap|afp|the information|semafor))+\s*$",
    re.IGNORECASE,
)
_MARKER_PREFIX = re.compile(r"^\W*(breaking|just in|срочно|молния)\b\s*[:\-–—]?\s*", re.IGNORECASE)
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")

MIN_TOKENS_FOR_FUZZY = 4
SORT_RATIO_THRESHOLD = 85
SET_RATIO_THRESHOLD = 95
SET_RATIO_MIN_TOKENS = 6
SET_RATIO_MIN_LENGTH_SHARE = 0.6


def normalize(text: str) -> str:
    t = _URL.sub(" ", text).strip()
    t = _SOURCE_SUFFIX.sub("", t)
    t = _MARKER_PREFIX.sub("", t)
    t = re.sub(r"[^\w\s]", " ", t.lower())
    return re.sub(r"\s+", " ", t).strip()


def numbers(text: str) -> tuple[str, ...]:
    """Числа в тексте как мультимножество: 3.4% и 3.7% — разные новости."""
    found = (n.replace(",", "") for n in _NUMBER.findall(_URL.sub(" ", text)))
    return tuple(sorted(found))


def _similar(a: tuple[str, tuple[str, ...]], b: tuple[str, tuple[str, ...]]) -> bool:
    text_a, nums_a = a
    text_b, nums_b = b
    if nums_a and nums_b and nums_a != nums_b:
        return False
    if not text_a or not text_b:
        return False
    if text_a == text_b:
        return True
    len_a, len_b = len(text_a.split()), len(text_b.split())
    shorter, longer = min(len_a, len_b), max(len_a, len_b)
    if shorter < MIN_TOKENS_FOR_FUZZY:
        return False
    if fuzz.token_sort_ratio(text_a, text_b) >= SORT_RATIO_THRESHOLD:
        return True
    return (
        shorter >= SET_RATIO_MIN_TOKENS
        and shorter / longer >= SET_RATIO_MIN_LENGTH_SHARE
        and fuzz.token_set_ratio(text_a, text_b) >= SET_RATIO_THRESHOLD
    )


class Deduper:
    """Помнит, что ушло за последние window_seconds, и отвечает, повтор ли это."""

    def __init__(self, window_seconds: int = 1800):
        self._window = window_seconds
        self._recent: deque[tuple[float, str, tuple[str, ...]]] = deque()

    def _prune(self, now_ts: float) -> None:
        while self._recent and now_ts - self._recent[0][0] > self._window:
            self._recent.popleft()

    def check_and_remember(self, text: str, now: datetime) -> bool:
        """True — это повтор (и ничего не запоминается). False — новое, запомнено."""
        now_ts = now.timestamp()
        self._prune(now_ts)
        candidate = (normalize(text), numbers(text))
        if any(_similar(candidate, (t, n)) for _, t, n in self._recent):
            return True
        self._recent.append((now_ts, *candidate))
        return False

    def to_state(self) -> list:
        return [[ts, text, list(nums)] for ts, text, nums in self._recent]

    @classmethod
    def from_state(cls, data: list | None, now: datetime, window_seconds: int = 1800) -> "Deduper":
        dedup = cls(window_seconds)
        for ts, text, nums in data or ():
            dedup._recent.append((float(ts), str(text), tuple(nums)))
        dedup._prune(now.astimezone(timezone.utc).timestamp())
        return dedup
