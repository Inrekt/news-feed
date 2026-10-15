"""Правила: реклама, раскладка по веткам, срочность."""

import re
from dataclasses import dataclass, field
from typing import Iterable

from newsfeed.models import Item

FLAGS = re.IGNORECASE | re.UNICODE


HEADLINE_CHARS = 300


def headline(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:HEADLINE_CHARS]
    return ""


def compile_all(patterns: Iterable[str]) -> tuple[re.Pattern, ...]:
    return tuple(re.compile(p, FLAGS) for p in patterns)


def any_match(patterns: Iterable[re.Pattern], text: str) -> bool:
    return any(p.search(text) for p in patterns)


@dataclass(frozen=True)
class TopicSpec:
    key: str
    title: str
    icon_color: int


@dataclass(frozen=True)
class UrgentGroup:
    name: str
    patterns: tuple[re.Pattern, ...]
    cooldown_seconds: int


@dataclass(frozen=True)
class Rules:
    topics: dict[str, TopicSpec]
    ad_text: tuple[re.Pattern, ...]
    ad_categories: tuple[re.Pattern, ...]
    ad_url: tuple[re.Pattern, ...]
    hard: tuple[str, ...]
    order: tuple[str, ...]
    keywords: dict[str, tuple[re.Pattern, ...]]
    urgent_groups: tuple[UrgentGroup, ...]
    trump_market: tuple[re.Pattern, ...]
    _cooldowns: dict[str, int] = field(default_factory=dict)

    def is_ad(self, text: str, categories: Iterable[str] = (), url: str = "") -> bool:
        if any_match(self.ad_text, text):
            return True
        if any(any_match(self.ad_categories, c.strip()) for c in categories):
            return True
        return bool(url) and any_match(self.ad_url, url)

    def matches(self, topic: str, text: str) -> bool:
        return any_match(self.keywords.get(topic, ()), text)

    def first_match(self, item: Item) -> str | None:
        text = item.text
        for topic in self.hard:
            if self.matches(topic, text):
                return topic
        if self.matches(item.default_topic, text):
            return item.default_topic
        for topic in self.order:
            if self.matches(topic, text):
                return topic
        return None

    def route(self, item: Item) -> str | None:
        """Ветка для новости или None, если её надо выбросить."""
        if item.route == "fixed":
            return item.default_topic
        matched = self.first_match(item)
        if item.route == "filter_only":
            return item.default_topic if matched else None
        if matched:
            return matched
        return item.default_topic if item.route == "keywords" else None

    def urgent_group(self, text: str) -> str | None:
        """Группа срочности по заголовку (первая непустая строка) или None."""
        line = headline(text)
        for group in self.urgent_groups:
            if any_match(group.patterns, line):
                return group.name
        return None

    def cooldown_seconds(self, group: str) -> int:
        return self._cooldowns.get(group, 0)

    def trump_is_market(self, text: str) -> bool:
        return any_match(self.trump_market, text)


def build_rules(raw: dict) -> Rules:
    topics = {
        key: TopicSpec(key=key, title=spec["title"], icon_color=int(spec["icon_color"]))
        for key, spec in raw["topics"].items()
    }
    ads = raw.get("ads", {})
    routing = raw["routing"]
    urgent = raw.get("urgent", {})
    default_cd = int(urgent.get("default_cooldown_minutes", 10)) * 60
    groups = tuple(
        UrgentGroup(
            name=name,
            patterns=compile_all(spec["patterns"]),
            cooldown_seconds=int(spec.get("cooldown_minutes", default_cd // 60)) * 60,
        )
        for name, spec in urgent.get("groups", {}).items()
    )
    unknown = set(routing["keywords"]) - set(topics)
    if unknown:
        raise ValueError(f"в routing.keywords есть ветки, которых нет в topics: {sorted(unknown)}")
    return Rules(
        topics=topics,
        ad_text=compile_all(ads.get("text", ())),
        ad_categories=compile_all(ads.get("categories", ())),
        ad_url=compile_all(ads.get("url", ())),
        hard=tuple(routing.get("hard", ())),
        order=tuple(routing.get("order", ())),
        keywords={t: compile_all(p) for t, p in routing["keywords"].items()},
        urgent_groups=groups,
        trump_market=compile_all(urgent.get("trump_market", ())),
        _cooldowns={g.name: g.cooldown_seconds for g in groups},
    )
