"""Общие типы: что пришло из источника и что уходит в Telegram."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class Item:
    """Одна новость из любого источника, до фильтров."""

    source_id: str  # "tg:markettwits", "rss:coindesk", "ex:upbit"
    source_name: str  # как подписать в сообщении
    kind: str  # telegram | rss | trump | exchange
    key: str  # уникальный id внутри источника
    text: str
    url: str
    published_at: datetime  # с часовым поясом
    default_topic: str
    route: str = "keywords"  # fixed | keywords | keywords_only | filter_only
    can_be_urgent: bool = True
    force_urgent: bool = False
    urgent_key: str = ""
    categories: tuple[str, ...] = ()
    note: str = ""
    check_ads: bool = True  # у ведомств рубрика «Press Release» — не реклама


@dataclass(frozen=True, slots=True)
class Outgoing:
    """Готовое сообщение для бота."""

    topic: str
    text_html: str
    url: str
    silent: bool
    priority: int  # 0 — срочное, 1 — обычное, 2 — статьи
    key: str
