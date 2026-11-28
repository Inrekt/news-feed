"""Текст сообщения для Telegram (HTML)."""

from datetime import datetime, timedelta, tzinfo
from html import escape

from newsfeed.models import Item

MAX_TEXT_CHARS = 1200
SHOW_PUBLISHED_AFTER = timedelta(minutes=3)


def _truncate(text: str, limit: int = MAX_TEXT_CHARS) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def format_item(item: Item, topic_title: str, urgent: bool, now: datetime, tz: tzinfo) -> str:
    head = f"<b>{escape(item.source_name)}</b>"
    if item.note:
        head += f" <i>({escape(item.note)})</i>"
    if urgent:
        head = f"🚨 <b>{escape(topic_title)}</b> · {head}"
    footer = f'<a href="{escape(item.url, quote=True)}">Источник</a>'
    if now - item.published_at > SHOW_PUBLISHED_AFTER:
        footer += f" · опубликовано {item.published_at.astimezone(tz):%H:%M}"
    return f"{head}\n{escape(_truncate(item.text))}\n{footer}"


def format_article_line(item: Item) -> str:
    """Одна строка часовой подборки статей."""
    title = _truncate(item.text, 200)
    return f'• <b>{escape(item.source_name)}</b>: <a href="{escape(item.url, quote=True)}">{escape(title)}</a>'
