"""Конвейер: реклама → ветка → дубли → срочность → готовые сообщения."""

from datetime import datetime, tzinfo

from newsfeed.dedup import Deduper
from newsfeed.fmt import format_article_line, format_item
from newsfeed.models import Item, Outgoing
from newsfeed.rules import Rules
from newsfeed.stats import Stats

PRIORITY_URGENT = 0
PRIORITY_NORMAL = 1
PRIORITY_ARTICLES = 2
TRUMP_POST_GROUP = "trump_post"
LISTINGS_GROUP = "listings"  # эхо листинга из каналов не должно давать второй пуш после API биржи


class UrgentLimiter:
    """Глушит повторные пуши одной группы (CPI из пяти каналов → один пуш)."""

    def __init__(self, rules: Rules, last: dict[str, float] | None = None):
        self._rules = rules
        self._last: dict[str, float] = dict(last or {})

    def allow(self, group: str, now: datetime) -> bool:
        cooldown = self._rules.cooldown_seconds(group)
        now_ts = now.timestamp()
        previous = self._last.get(group)
        if previous is not None and now_ts - previous < cooldown:
            return False
        if cooldown:
            self._last[group] = now_ts
        return True

    def to_state(self) -> dict[str, float]:
        return dict(self._last)


class Pipeline:
    def __init__(self, rules: Rules, deduper: Deduper, limiter: UrgentLimiter, stats: Stats, tz: tzinfo):
        self.rules = rules
        self.deduper = deduper
        self.limiter = limiter
        self.stats = stats
        self.tz = tz

    def _urgent_group(self, item: Item) -> str | None:
        if not item.can_be_urgent:
            return None
        if item.force_urgent:
            # Листинг приходит и из API биржи, и из каналов — в каком бы порядке ни пришёл, пуш один.
            if item.kind == "exchange":
                return LISTINGS_GROUP
            return item.urgent_key or f"forced:{item.source_id}:{item.key}"
        if item.kind == "trump":
            return TRUMP_POST_GROUP if self.rules.trump_is_market(item.text) else None
        return self.rules.urgent_group(item.text)

    def process(self, item: Item, now: datetime) -> list[Outgoing]:
        sid = item.source_id
        self.stats.inc(sid, "in")
        self.stats.mark_seen(sid, now)
        if item.check_ads and self.rules.is_ad(item.text, item.categories, item.url):
            self.stats.inc(sid, "ads")
            return []
        topic = self.rules.route(item)
        if topic is None:
            self.stats.inc(sid, "offtopic")
            return []
        if self.deduper.check_and_remember(item.text, now):
            self.stats.inc(sid, "dups")
            return []

        title = self.rules.topics[topic].title
        key = f"{sid}:{item.key}"
        outs = [
            Outgoing(
                topic=topic,
                text_html=(format_article_line(item) if topic == "articles"
                           else format_item(item, title, urgent=False, now=now, tz=self.tz)),
                url=item.url,
                silent=True,
                priority=PRIORITY_ARTICLES if topic == "articles" else PRIORITY_NORMAL,
                key=key,
            )
        ]
        group = self._urgent_group(item)
        if group is not None and self.limiter.allow(group, now):
            outs.append(
                Outgoing(
                    topic="urgent",
                    text_html=format_item(item, title, urgent=True, now=now, tz=self.tz),
                    url=item.url,
                    silent=False,
                    priority=PRIORITY_URGENT,
                    key=f"{key}:urgent",
                )
            )
            self.stats.inc(sid, "urgent")
        self.stats.inc(sid, "sent")
        return outs
