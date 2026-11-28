"""Счётчики по источникам для суточной сводки и тревоги «источник молчит»."""

from copy import deepcopy
from datetime import datetime

COUNTERS = ("in", "ads", "offtopic", "dups", "sent", "urgent")


class Stats:
    def __init__(self, data: dict | None = None):
        data = deepcopy(data or {})
        self._counters: dict[str, dict[str, int]] = data.get("counters", {})
        self._last_seen: dict[str, str] = data.get("last_seen", {})
        self._errors: dict[str, dict] = data.get("errors", {})
        self._since: str | None = data.get("since")
        self._started: str | None = data.get("started")  # начало учёта, не сбрасывается сводкой

    def _bucket(self, source_id: str) -> dict[str, int]:
        return self._counters.setdefault(source_id, {name: 0 for name in COUNTERS})

    def inc(self, source_id: str, field: str, n: int = 1) -> None:
        bucket = self._bucket(source_id)
        bucket[field] = bucket.get(field, 0) + n

    def mark_seen(self, source_id: str, when: datetime) -> None:
        self._last_seen[source_id] = when.isoformat()
        self._since = self._since or when.isoformat()
        self._started = self._started or when.isoformat()

    def fetch_ok(self, source_id: str) -> None:
        self._errors.pop(source_id, None)

    def fetch_failed(self, source_id: str, reason: str, when: datetime) -> int:
        """Возвращает число неудач подряд."""
        entry = self._errors.get(source_id, {"count": 0, "first_at": when.isoformat()})
        updated = {**entry, "count": entry["count"] + 1, "reason": reason[:200], "last_at": when.isoformat()}
        self._errors[source_id] = updated
        return updated["count"]

    def snapshot(self) -> dict[str, dict[str, int]]:
        return deepcopy(self._counters)

    def last_seen(self) -> dict[str, str]:
        return dict(self._last_seen)

    def errors(self) -> dict[str, dict]:
        return deepcopy(self._errors)

    def since(self) -> str | None:
        return self._since

    def started(self) -> str | None:
        return self._started

    def reset_counters(self, when: datetime) -> None:
        self._counters = {}
        self._since = when.isoformat()

    def to_state(self) -> dict:
        return {
            "counters": deepcopy(self._counters),
            "last_seen": dict(self._last_seen),
            "errors": deepcopy(self._errors),
            "since": self._since,
            "started": self._started,
        }
