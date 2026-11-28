"""Очередь отправки: срочное вперёд, не больше 20 сообщений в минуту в группу (лимит Telegram)."""

import asyncio
import itertools
import logging
import re
from html import unescape
from typing import Awaitable, Callable

import httpx

from newsfeed.botapi import BotApiError, bot_call
from newsfeed.models import Outgoing
from newsfeed.pipeline import PRIORITY_ARTICLES
from newsfeed.stats import Stats

log = logging.getLogger(__name__)

SPACING_SECONDS = 3.1  # 60 / 3.1 ≈ 19 сообщений в минуту
ARTICLE_BACKLOG_LIMIT = 300
MAX_ATTEMPTS = 5
STATS_ID = "poster"
_TAGS = re.compile(r"<[^>]+>")


def plain_text(html_text: str) -> str:
    return unescape(_TAGS.sub("", html_text))


class Poster:
    def __init__(self, http: httpx.AsyncClient, token: str, chat_id: str, stats: Stats,
                 topics: dict[str, int] | None = None, dry_run: bool = False,
                 spacing: float = SPACING_SECONDS,
                 recreate: Callable[[str], Awaitable[int | None]] | None = None):
        self._http = http
        self._token = token
        self._chat_id = chat_id
        self._stats = stats
        self.topics = dict(topics or {})
        self._dry_run = dry_run
        self._spacing = spacing
        self._recreate = recreate
        self._queue: asyncio.PriorityQueue = asyncio.PriorityQueue()
        self._seq = itertools.count()

    def pending(self) -> int:
        return self._queue.qsize()

    def submit(self, out: Outgoing) -> None:
        if out.priority >= PRIORITY_ARTICLES and self._queue.qsize() > ARTICLE_BACKLOG_LIMIT:
            self._stats.inc(STATS_ID, "dropped_backlog")
            return
        self._queue.put_nowait((out.priority, next(self._seq), out))

    async def run(self, drain: asyncio.Event) -> None:
        """Работает, пока не поднят drain И очередь не пуста — так смена дописывает хвост.

        drain поднимается только после того, как источники остановлены и подборка статей сброшена.
        """
        while not (drain.is_set() and self._queue.empty()):
            try:
                _, _, out = await asyncio.wait_for(self._queue.get(), timeout=1.0)
            except TimeoutError:
                continue
            try:
                await self.deliver(out)
            except Exception as exc:  # одно сообщение не должно останавливать всю отправку
                log.error("отправка в %r упала: %s", out.topic, type(exc).__name__)
                self._stats.inc(STATS_ID, "failed")
            await asyncio.sleep(self._spacing)

    async def deliver(self, out: Outgoing) -> bool:
        if self._dry_run:
            bell = " 🔔" if not out.silent else ""
            print(f"\n[{out.topic}{bell}]\n{plain_text(out.text_html)}", flush=True)
            return True
        thread = self.topics.get(out.topic)
        if thread is None:
            log.error("нет ветки %r — сообщение пропущено", out.topic)
            self._stats.inc(STATS_ID, "failed")
            return False
        payload = {
            "chat_id": self._chat_id,
            "message_thread_id": thread,
            "text": out.text_html,
            "parse_mode": "HTML",
            "disable_notification": out.silent,
            "link_preview_options": {"is_disabled": not out.url, "url": out.url, "prefer_small_media": True},
        }
        return await self._send_with_retries(out, payload)

    async def _send_with_retries(self, out: Outgoing, payload: dict) -> bool:
        for attempt in range(MAX_ATTEMPTS):
            try:
                await bot_call(self._http, self._token, "sendMessage", payload)
                self._stats.inc(STATS_ID, "delivered")
                return True
            except BotApiError as exc:
                fixed = await self._fix_payload(out, payload, exc)
                if fixed is None:
                    log.error("sendMessage в %r не прошёл: %s %s", out.topic, exc.code, exc.description)
                    self._stats.inc(STATS_ID, "failed")
                    return False
                payload = fixed
            except httpx.HTTPError as exc:
                log.warning("сеть: %s, попытка %d", type(exc).__name__, attempt + 1)
                await asyncio.sleep(2 ** attempt)
        self._stats.inc(STATS_ID, "failed")
        return False

    async def _fix_payload(self, out: Outgoing, payload: dict, exc: BotApiError) -> dict | None:
        """Как поправить запрос после ошибки Telegram; None — сдаёмся."""
        description = exc.description.lower()
        if exc.retry_after is not None or exc.code == 429:
            await asyncio.sleep((exc.retry_after or 0) + 1)
            return payload
        if "thread not found" in description and self._recreate is not None:
            new_thread = await self._recreate(out.topic)
            if new_thread is None:
                return None
            self.topics[out.topic] = new_thread
            return {**payload, "message_thread_id": new_thread}
        if "can't parse entities" in description and payload.get("parse_mode"):
            return {k: v for k, v in payload.items() if k != "parse_mode"} | {"text": plain_text(out.text_html)}
        return None
