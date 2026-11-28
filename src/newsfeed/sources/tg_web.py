"""Публичное веб-превью каналов (t.me/s/<канал>).

Запасной путь без аккаунта: задержка до минуты вместо секунд. Работает, пока юзербот
не настроен или отвалился, и для замера источников.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime

from bs4 import BeautifulSoup

from newsfeed.config import TgSource
from newsfeed.sources.common import Ctx, is_fresh, poll_forever, telegram_item

log = logging.getLogger(__name__)

MAX_CATCHUP_PAGES = 5


@dataclass(frozen=True)
class WebPost:
    id: int
    date: datetime
    text: str


def parse_page(page_html: str) -> list[WebPost]:
    soup = BeautifulSoup(page_html, "html.parser")
    posts = []
    for node in soup.select("div.tgme_widget_message[data-post]"):
        try:
            post_id = int(node["data-post"].rsplit("/", 1)[1])
        except (IndexError, ValueError):
            continue
        time_node = node.select_one("a.tgme_widget_message_date time[datetime]")
        if time_node is None:
            continue
        text_node = node.select_one("div.tgme_widget_message_text.js-message_text")
        text = ""
        if text_node is not None:
            for br in text_node.find_all("br"):
                br.replace_with("\n")
            text = text_node.get_text().strip()
        posts.append(WebPost(id=post_id, date=datetime.fromisoformat(time_node["datetime"]), text=text))
    return sorted(posts, key=lambda p: p.id)


def next_before(page_html: str) -> int | None:
    more = BeautifulSoup(page_html, "html.parser").select_one("a.tme_messages_more[data-before]")
    return int(more["data-before"]) if more else None


async def fetch_since(ctx: Ctx, handle: str, last_id: int) -> list[WebPost]:
    """Посты новее last_id; при большом разрыве листает назад до MAX_CATCHUP_PAGES страниц."""
    collected: dict[int, WebPost] = {}
    url = f"https://t.me/s/{handle}"
    for _ in range(MAX_CATCHUP_PAGES):
        response = await ctx.http.get(url)
        response.raise_for_status()
        page = parse_page(response.text)
        collected.update({p.id: p for p in page if p.id > last_id})
        before = next_before(response.text)
        if not page or page[0].id <= last_id or before is None:
            break
        url = f"https://t.me/s/{handle}?before={before}"
    return sorted(collected.values(), key=lambda p: p.id)


async def latest_id(ctx: Ctx, handle: str) -> int | None:
    response = await ctx.http.get(f"https://t.me/s/{handle}")
    response.raise_for_status()
    page = parse_page(response.text)
    return page[-1].id if page else None


async def run_tg_web(source: TgSource, ctx: Ctx, locks: dict[str, asyncio.Lock]) -> None:
    lock = locks.setdefault(source.handle, asyncio.Lock())

    async def once() -> None:
        async with lock:
            last = ctx.state.get("tg", source.handle)
            if last is None:
                newest = await latest_id(ctx, source.handle)
                if newest is not None:
                    ctx.state.set("tg", source.handle, newest)
                return
            for post in await fetch_since(ctx, source.handle, last):
                if post.text and is_fresh(post.date):
                    ctx.emit(telegram_item(source, post.id, post.text, post.date))
                ctx.state.set("tg", source.handle, post.id)

    await poll_forever(source.source_id, source.interval, once, ctx)
