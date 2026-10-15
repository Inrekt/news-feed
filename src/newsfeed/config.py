"""Чтение config/*.yaml в неизменяемые структуры."""

from dataclasses import dataclass
from pathlib import Path

import yaml

from newsfeed.rules import Rules, build_rules

ROUTES = {"fixed", "keywords", "keywords_only", "filter_only"}


@dataclass(frozen=True)
class TgSource:
    handle: str
    name: str
    topic: str
    route: str
    urgent: bool
    note: str
    max_silence_hours: int
    interval: int

    @property
    def source_id(self) -> str:
        return f"tg:{self.handle}"


@dataclass(frozen=True)
class RssSource:
    id: str
    name: str
    url: str
    topic: str
    route: str
    kind: str
    interval: int
    urgent: bool
    max_silence_hours: int
    check_ads: bool = True

    @property
    def source_id(self) -> str:
        return f"rss:{self.id}"


@dataclass(frozen=True)
class ExchangeSource:
    id: str
    name: str
    interval: int

    @property
    def source_id(self) -> str:
        return f"ex:{self.id}"


@dataclass(frozen=True)
class CalendarConfig:
    url: str
    countries: tuple[str, ...]
    impacts: tuple[str, ...]
    remind_minutes_before: int
    timezone: str
    morning_digest_hour: int


@dataclass(frozen=True)
class Sources:
    telegram: tuple[TgSource, ...]
    rss: tuple[RssSource, ...]
    exchanges: tuple[ExchangeSource, ...]
    calendar: CalendarConfig


def load_rules(path: Path) -> Rules:
    return build_rules(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def _check_route(route: str, where: str) -> str:
    if route not in ROUTES:
        raise ValueError(f"{where}: неизвестный route {route!r}, допустимы {sorted(ROUTES)}")
    return route


def load_sources(path: Path, topics: set[str]) -> Sources:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    defaults = raw.get("defaults", {})
    silence = int(defaults.get("max_silence_hours", 48))

    def topic_of(entry: dict, where: str) -> str:
        topic = entry["topic"]
        if topic not in topics:
            raise ValueError(f"{where}: ветки {topic!r} нет в rules.yaml")
        return topic

    telegram = tuple(
        TgSource(
            handle=e["handle"],
            name=e.get("name", e["handle"]),
            topic=topic_of(e, e["handle"]),
            route=_check_route(e.get("route", "keywords"), e["handle"]),
            urgent=bool(e.get("urgent", True)),
            note=e.get("note", ""),
            max_silence_hours=int(e.get("max_silence_hours", silence)),
            interval=int(e.get("interval", defaults.get("tg_web_interval", 60))),
        )
        for e in raw.get("telegram", ())
    )
    rss = tuple(
        RssSource(
            id=e["id"],
            name=e.get("name", e["id"]),
            url=e["url"],
            topic=topic_of(e, e["id"]),
            route=_check_route(e.get("route", "fixed"), e["id"]),
            kind=e.get("kind", "rss"),
            interval=int(e.get("interval", defaults.get("rss_interval", 90))),
            urgent=bool(e.get("urgent", e.get("kind") == "trump")),
            max_silence_hours=int(e.get("max_silence_hours", silence)),
            check_ads=bool(e.get("ads", True)),
        )
        for e in raw.get("rss", ())
    )
    exchanges = tuple(
        ExchangeSource(id=e["id"], name=e.get("name", e["id"]), interval=int(e.get("interval", 15)))
        for e in raw.get("exchanges", ())
    )
    cal = raw["calendar"]
    calendar = CalendarConfig(
        url=cal["url"],
        countries=tuple(cal.get("countries", ("USD",))),
        impacts=tuple(cal.get("impact", ("High",))),
        remind_minutes_before=int(cal.get("remind_minutes_before", 15)),
        timezone=cal.get("timezone", "UTC"),
        morning_digest_hour=int(cal.get("morning_digest_hour", 8)),
    )
    _check_unique([s.source_id for s in (*telegram, *rss, *exchanges)])
    return Sources(telegram=telegram, rss=rss, exchanges=exchanges, calendar=calendar)


def _check_unique(ids: list[str]) -> None:
    seen: set[str] = set()
    dups = {i for i in ids if i in seen or seen.add(i)}
    if dups:
        raise ValueError(f"повторяющиеся источники: {sorted(dups)}")
