"""Общее для всех источников: контекст, учёт увиденного, цикл опроса с паузами при ошибках."""

import asyncio
import hashlib
import logging
import random
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Iterable

import httpx

from newsfeed.config import TgSource
from newsfeed.models import Item
from newsfeed.state import StateStore
from newsfeed.stats import Stats

log = logging.getLogger(__name__)

USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
SEEN_LIMIT = 500
MAX_ITEM_AGE = timedelta(hours=6)
MAX_BACKOFF_SECONDS = 600


@dataclass
class Ctx:
    http: httpx.AsyncClient
    state: StateStore
    stats: Stats
    emit: Callable[[Item], None]
    stop: asyncio.Event


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def key_hash(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


class SeenSet:
    """Ключи, уже отправленные источником. Самый первый опрос только запоминает — без лавины старья."""

    def __init__(self, keys: Iterable[str] | None, limit: int = SEEN_LIMIT):
        self._initialized = keys is not None
        self._order: deque[str] = deque(keys or (), maxlen=limit)
        self._set = set(self._order)

    def filter_new(self, items: Iterable[Item], now: datetime) -> list[Item]:
        fresh = []
        for item in items:
            h = key_hash(item.key)
            if h in self._set:
                continue
            if len(self._order) == self._order.maxlen:
                self._set.discard(self._order[0])
            self._order.append(h)
            self._set.add(h)
            fresh.append(item)
        first_time = not self._initialized
        self._initialized = True
        if first_time:
            return []
        recent = [i for i in fresh if now - i.published_at <= MAX_ITEM_AGE]
        return sorted(recent, key=lambda i: i.published_at)

    def to_state(self) -> list[str]:
        return list(self._order)


async def wait_or_stop(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def poll_forever(source_id: str, interval: float, once: Callable[[], Awaitable[None]], ctx: Ctx) -> None:
    """Вызывает once() раз в interval секунд; при ошибках удлиняет паузу до 10 минут."""
    await wait_or_stop(ctx.stop, random.uniform(0, min(interval, 15)))
    while not ctx.stop.is_set():
        delay = interval
        try:
            await once()
            ctx.stats.fetch_ok(source_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # источник не должен ронять всю смену
            failures = ctx.stats.fetch_failed(source_id, type(exc).__name__, utcnow())
            delay = min(MAX_BACKOFF_SECONDS, interval * 2 ** min(failures, 6))
            log.warning("%s: %s (подряд %d), следующая попытка через %ds",
                        source_id, type(exc).__name__, failures, delay)
        await wait_or_stop(ctx.stop, delay)


def is_fresh(when: datetime, now: datetime | None = None) -> bool:
    """После долгого простоя старые посты не шлём (и не пушим), но id сдвигаем."""
    return (now or utcnow()) - when <= MAX_ITEM_AGE


def telegram_item(source: TgSource, message_id: int, text: str, date: datetime) -> Item:
    return Item(
        source_id=source.source_id,
        source_name=source.name,
        kind="telegram",
        key=f"{source.handle}/{message_id}",
        text=text,
        url=f"https://t.me/{source.handle}/{message_id}",
        published_at=date,
        default_topic=source.topic,
        route=source.route,
        can_be_urgent=source.urgent,
        note=source.note,
    )
