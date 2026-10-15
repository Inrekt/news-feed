"""Объявления бирж о листингах напрямую из их API (без ключей)."""

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from newsfeed.config import ExchangeSource
from newsfeed.models import Item
from newsfeed.sources.common import Ctx, SeenSet, poll_forever, utcnow
from newsfeed.sources.korean import classify_korean, describe

BINANCE_URLS = tuple(
    "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"
    f"?type=1&catalogId={catalog}&pageNo=1&pageSize=20"
    for catalog in (48, 161)  # 48 — новые листинги, 161 — делистинги
)
UPBIT_URLS = ("https://api-manager.upbit.com/api/v1/announcements?os=web&page=1&per_page=20&category=trade",)
BYBIT_URLS = tuple(
    f"https://api.bybit.com/v5/announcements/index?locale=en-US&type={kind}&limit=20"
    for kind in ("new_crypto", "delistings")
)
BITHUMB_URLS = ("https://api.bithumb.com/v1/notices?count=10",)

_BINANCE_STOCKS = re.compile(r"\b(bStocks?|Stock Trading|Tokenized Securities|TradFi)\b", re.IGNORECASE)
_BINANCE_URGENT = re.compile(r"\bWill (List|Delist)\b|\bDelisting\b|\bWill Remove\b", re.IGNORECASE)
KST = timezone(timedelta(hours=9))


def _ms(value: Any) -> datetime:
    return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc)


def _exchange_item(exchange: str, key: str, text: str, url: str, when: datetime,
                   topic: str = "memes", urgent: bool = False) -> Item:
    return Item(
        source_id=f"ex:{exchange.lower()}",
        source_name=exchange,
        kind="exchange",
        key=key,
        text=text,
        url=url,
        published_at=when,
        default_topic=topic,
        route="fixed",
        can_be_urgent=True,
        force_urgent=urgent,
        urgent_key=f"{exchange.lower()}:{key}",
    )


def parse_binance(payload: Any) -> list[Item]:
    try:
        articles = payload["data"]["catalogs"][0]["articles"]
    except (KeyError, IndexError, TypeError):
        return []
    items = []
    for a in articles:
        title = str(a.get("title", "")).strip()
        if not title:
            continue
        stocks = bool(_BINANCE_STOCKS.search(title))
        items.append(_exchange_item(
            "Binance", str(a["id"]), f"Binance: {title}",
            f"https://www.binance.com/en/support/announcement/detail/{a.get('code', '')}",
            _ms(a.get("releaseDate", 0)),
            topic="us" if stocks else "memes",
            urgent=not stocks and bool(_BINANCE_URGENT.search(title)),
        ))
    return items


def _korean_items(exchange: str, rows: list[tuple[str, str, str, datetime]],
                  listings_only_urgent: bool = False) -> list[Item]:
    items = []
    for key, title, url, when in rows:
        notice = classify_korean(title)
        if notice.action == "other":
            continue
        urgent = notice.is_listing if listings_only_urgent else notice.is_urgent
        text = f"{describe(exchange, notice)}\n{title}"
        items.append(_exchange_item(exchange, key, text, url, when, urgent=urgent))
    return items


def parse_upbit(payload: Any) -> list[Item]:
    try:
        notices = payload["data"]["notices"]
    except (KeyError, TypeError):
        return []
    rows = [
        (str(n["id"]), str(n.get("title", "")),
         f"https://upbit.com/service_center/notice?id={n['id']}",
         datetime.fromisoformat(n["listed_at"]).astimezone(timezone.utc))
        for n in notices
    ]
    return _korean_items("Upbit", rows)


def _parse_kst(value: str) -> datetime:
    """Bithumb отдаёт «2026-10-15 19:05:09» по Сеулу без зоны."""
    return datetime.fromisoformat(value).replace(tzinfo=KST).astimezone(timezone.utc)


def parse_bithumb(payload: Any) -> list[Item]:
    if not isinstance(payload, list):
        return []
    rows = [
        (str(n["pc_url"]), str(n.get("title", "")), str(n["pc_url"]), _parse_kst(n["published_at"]))
        for n in payload
        if isinstance(n, dict) and n.get("pc_url") and n.get("published_at")
    ]
    # У Bithumb предупреждений и делистингов много, пушим только листинги.
    return _korean_items("Bithumb", rows, listings_only_urgent=True)


def parse_bybit(payload: Any) -> list[Item]:
    try:
        rows = payload["result"]["list"]
    except (KeyError, TypeError):
        return []
    items = []
    for a in rows:
        title = str(a.get("title", "")).strip()
        if not title or "tradfi" in title.lower():
            continue
        items.append(_exchange_item("Bybit", str(a["url"]), f"Bybit: {title}", str(a["url"]),
                                    _ms(a.get("dateTimestamp", 0))))
    return items


PARSERS: dict[str, tuple[tuple[str, ...], Callable[[Any], list[Item]]]] = {
    "binance": (BINANCE_URLS, parse_binance),
    "upbit": (UPBIT_URLS, parse_upbit),
    "bybit": (BYBIT_URLS, parse_bybit),
    "bithumb": (BITHUMB_URLS, parse_bithumb),
}


async def run_exchange(source: ExchangeSource, ctx: Ctx) -> None:
    urls, parser = PARSERS[source.id]
    seen = SeenSet(ctx.state.get("seen", source.source_id))

    async def once() -> None:
        items: list[Item] = []
        for url in urls:
            response = await ctx.http.get(url, headers={"Accept": "application/json"})
            response.raise_for_status()
            items.extend(parser(response.json()))
        for item in seen.filter_new(items, utcnow()):
            ctx.emit(item)
        ctx.state.set("seen", source.source_id, seen.to_state())

    await poll_forever(source.source_id, source.interval, once, ctx)
