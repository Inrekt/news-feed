"""RSS сайтов, ведомств и архива постов Трампа."""

import calendar
import html
import re
from datetime import datetime, timezone

import feedparser
from bs4 import BeautifulSoup

from newsfeed.config import RssSource
from newsfeed.models import Item
from newsfeed.sources.common import Ctx, SeenSet, poll_forever, utcnow

_MEDIA_MARKERS = re.compile(r"View (image|video)s?", re.IGNORECASE)
_RT_URL = re.compile(r"\bRT:?\s*https?://\S+")
_SERVICE_LINES = re.compile(r"^\s*(RT|Reposted|Quoted\b.*)\s*$", re.MULTILINE)
_HAS_WORDS = re.compile(r"[A-Za-zА-Яа-яЁё]{3}")


def clean_trump_text(summary_html: str) -> str:
    """Текст поста без ссылок на медиа, репостов и служебных строк. Пустая строка — постить нечего."""
    soup = BeautifulSoup(summary_html, "html.parser")
    for link in soup.find_all("a"):
        link.decompose()
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for p in soup.find_all("p"):
        p.insert_after("\n")
    text = _MEDIA_MARKERS.sub(" ", soup.get_text())
    text = _RT_URL.sub(" ", text)
    text = _SERVICE_LINES.sub("", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    return text if _HAS_WORDS.search(text) else ""


def _published(entry, fallback: datetime) -> datetime:
    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
    if not parsed:
        return fallback
    return datetime.fromtimestamp(calendar.timegm(parsed), tz=timezone.utc)


def _entry_text(source: RssSource, entry) -> str:
    if source.kind == "trump":
        return clean_trump_text(entry.get("summary", ""))
    return html.unescape(entry.get("title", "")).strip()


def entries_to_items(source: RssSource, parsed, now: datetime) -> list[Item]:
    items = []
    for entry in parsed.entries:
        text = _entry_text(source, entry)
        link = entry.get("truth_originalurl") if source.kind == "trump" else None
        link = link or entry.get("link", "")
        key = entry.get("id") or link
        if not text or not key:
            continue
        items.append(Item(
            source_id=source.source_id,
            source_name=source.name,
            kind=source.kind,
            key=key,
            text=text,
            url=link,
            published_at=_published(entry, now),
            default_topic=source.topic,
            route=source.route,
            can_be_urgent=source.urgent,
            categories=tuple(t.get("term", "") for t in entry.get("tags", []) if t.get("term")),
            check_ads=source.check_ads,
        ))
    return items


async def run_rss(source: RssSource, ctx: Ctx) -> None:
    seen = SeenSet(ctx.state.get("seen", source.source_id))
    cache = ctx.state.get("http_cache", source.source_id, {})

    async def once() -> None:
        headers = {}
        if cache.get("etag"):
            headers["If-None-Match"] = cache["etag"]
        if cache.get("modified"):
            headers["If-Modified-Since"] = cache["modified"]
        response = await ctx.http.get(source.url, headers=headers)
        if response.status_code == 304:
            return
        response.raise_for_status()
        cache.update(etag=response.headers.get("etag"), modified=response.headers.get("last-modified"))
        ctx.state.set("http_cache", source.source_id, cache)
        parsed = feedparser.parse(response.content)
        for item in seen.filter_new(entries_to_items(source, parsed, utcnow()), utcnow()):
            ctx.emit(item)
        ctx.state.set("seen", source.source_id, seen.to_state())

    await poll_forever(source.source_id, source.interval, once, ctx)
