"""Замер источников до запуска: сообщений в день, % рекламы, % дублей, сколько пушей в 🚨.

Каналы читаются через публичное веб-превью (аккаунт не нужен), RSS и биржи — как в смене.
Вся история прогоняется через тот же конвейер, что и в ленте, в порядке времени публикации.

    uv run python scripts/check_sources.py [--days 3] [--max-pages 12]

Отчёт: reports/sources-ГГГГ-ММ-ДД.md
"""

import argparse
import asyncio
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import feedparser
import httpx

from newsfeed.config import TgSource, load_rules, load_sources
from newsfeed.dedup import Deduper
from newsfeed.models import Item
from newsfeed.pipeline import Pipeline, UrgentLimiter
from newsfeed.sources.common import USER_AGENT, telegram_item
from newsfeed.sources.exchanges import PARSERS
from newsfeed.sources.rss import entries_to_items
from newsfeed.sources.tg_web import next_before, parse_page
from newsfeed.stats import Stats

ROOT = Path(__file__).resolve().parent.parent
REQUEST_PAUSE = 0.4
CONCURRENCY = 4
MIN_SPAN_DAYS = 0.25

# Кандидаты, по которым решение «брать или нет» принимается по замеру.
CANDIDATES = (
    TgSource("banksta", "Банкста", "macro", "keywords_only", True, "", 48, 60),
    TgSource("Coin_Post", "Coin Post", "crypto", "keywords", True, "", 48, 60),
    TgSource("bitkogan", "bitkogan", "us", "keywords_only", True, "", 48, 60),
    TgSource("cbrstocks", "Сигналы РЦБ", "us", "keywords_only", True, "", 48, 60),
    TgSource("glassnode", "Glassnode", "whales", "fixed", False, "", 48, 60),
)


async def get(http: httpx.AsyncClient, sem: asyncio.Semaphore, url: str) -> httpx.Response:
    async with sem:
        response = await http.get(url)
        await asyncio.sleep(REQUEST_PAUSE)
        return response


async def channel_history(http, sem, source: TgSource, since: datetime, max_pages: int):
    items: list[Item] = []
    url = f"https://t.me/s/{source.handle}"
    oldest = None
    for _ in range(max_pages):
        response = await get(http, sem, url)
        if response.status_code != 200:
            return items, oldest, f"HTTP {response.status_code}"
        posts = parse_page(response.text)
        if not posts:
            break
        oldest = posts[0].date
        items += [telegram_item(source, p.id, p.text, p.date) for p in posts if p.text and p.date >= since]
        before = next_before(response.text)
        if oldest < since or before is None:
            break
        url = f"https://t.me/s/{source.handle}?before={before}"
    return items, oldest, ""


async def rss_history(http, sem, source, since: datetime, now: datetime):
    response = await get(http, sem, source.url)
    if response.status_code != 200:
        return [], None, f"HTTP {response.status_code}"
    items = entries_to_items(source, feedparser.parse(response.content), now)
    oldest = min((i.published_at for i in items), default=None)
    return [i for i in items if i.published_at >= since], oldest, ""


async def exchange_history(http, sem, source, since: datetime):
    urls, parser = PARSERS[source.id]
    items: list[Item] = []
    for url in urls:
        response = await get(http, sem, url)
        if response.status_code != 200:
            return items, None, f"HTTP {response.status_code}"
        try:
            items += parser(response.json())
        except ValueError:
            return items, None, "не JSON"
    oldest = min((i.published_at for i in items), default=None)
    return [i for i in items if i.published_at >= since], oldest, ""


def span_days(oldest: datetime | None, since: datetime, now: datetime) -> float:
    start = max(oldest, since) if oldest else since
    return max((now - start).total_seconds() / 86400, MIN_SPAN_DAYS)


async def collect(args, sources, now: datetime):
    since = now - timedelta(days=args.days)
    sem = asyncio.Semaphore(CONCURRENCY)
    jobs, names = [], []
    async with httpx.AsyncClient(timeout=25, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as http:
        for s in (*sources.telegram, *CANDIDATES):
            jobs.append(channel_history(http, sem, s, since, args.max_pages))
            names.append((s.source_id, s.name, "кандидат" if s in CANDIDATES else "telegram"))
        for s in sources.rss:
            jobs.append(rss_history(http, sem, s, since, now))
            names.append((s.source_id, s.name, "rss"))
        for s in sources.exchanges:
            jobs.append(exchange_history(http, sem, s, since))
            names.append((s.source_id, s.name, "биржа"))
        results = await asyncio.gather(*jobs, return_exceptions=True)
    collected = []
    for (sid, name, kind), result in zip(names, results):
        if isinstance(result, BaseException):
            collected.append((sid, name, kind, [], None, type(result).__name__))
        else:
            collected.append((sid, name, kind, *result))
    return collected, since


def run_pipeline(rules, tz, collected):
    stats = Stats()
    pipeline = Pipeline(rules, Deduper(), UrgentLimiter(rules), stats, tz)
    everything = sorted((i for c in collected for i in c[3]), key=lambda i: i.published_at)
    topics: Counter = Counter()
    urgent_examples, ad_examples = [], []
    for item in everything:
        before = stats.snapshot().get(item.source_id, {}).get("ads", 0)
        outs = pipeline.process(item, item.published_at)
        if stats.snapshot()[item.source_id].get("ads", 0) > before:
            ad_examples.append(item)
        for out in outs:
            topics[out.topic] += 1
            if out.topic == "urgent":
                urgent_examples.append(item)
    return stats.snapshot(), topics, urgent_examples, ad_examples


def pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "—"


def report(args, collected, since, now, rules, counters, topics, urgent_examples, ad_examples) -> str:
    days = args.days
    lines = [
        f"# Замер источников — {now:%Y-%m-%d %H:%M} UTC",
        "",
        f"Окно: последние {days} дн. (каналы — не больше {args.max_pages} страниц по 20 постов). "
        "«В день» — пересчёт на сутки по реально покрытому периоду.",
        "",
        "## Итог по веткам (сообщений в сутки)",
        "",
        "| Ветка | в сутки |",
        "|---|---|",
    ]
    covered = days
    for topic, count in topics.most_common():
        lines.append(f"| {rules.topics[topic].title} | {count / covered:.0f} |")
    lines += ["", f"**Пушей со звуком (🚨) в сутки: {topics['urgent'] / covered:.1f}**", "",
              "## По источникам", "",
              "| Источник | Тип | пришло/сут | реклама | дубли | не по теме | отправлено/сут | в 🚨/сут | ошибка |",
              "|---|---|---|---|---|---|---|---|---|"]
    rows = []
    for sid, name, kind, items, oldest, error in collected:
        c = counters.get(sid, {})
        span = span_days(oldest, since, now)
        n = c.get("in", 0)
        rows.append((kind, -(n / span), f"| {name} | {kind} | {n / span:.1f} | {pct(c.get('ads', 0), n)} | "
                     f"{pct(c.get('dups', 0), n)} | {pct(c.get('offtopic', 0), n)} | "
                     f"{c.get('sent', 0) / span:.1f} | {c.get('urgent', 0) / span:.1f} | {error} |"))
    lines += [r[2] for r in sorted(rows)]
    lines += ["", "## Что ушло бы в 🚨 (первые 25)", ""]
    lines += [f"- `{i.published_at:%d.%m %H:%M}` **{i.source_name}**: {i.text[:160].replace(chr(10), ' ')}"
              for i in urgent_examples[:25]]
    lines += ["", "## Что отрезано как реклама (первые 15)", ""]
    lines += [f"- **{i.source_name}**: {i.text[:160].replace(chr(10), ' ')}" for i in ad_examples[:15]]
    return "\n".join(lines) + "\n"


async def amain(args) -> int:
    rules = load_rules(ROOT / "config" / "rules.yaml")
    sources = load_sources(ROOT / "config" / "sources.yaml", set(rules.topics))
    tz = ZoneInfo(sources.calendar.timezone)
    now = datetime.now(timezone.utc)
    collected, since = await collect(args, sources, now)
    counters, topics, urgent_examples, ad_examples = run_pipeline(rules, tz, collected)
    text = report(args, collected, since, now, rules, counters, topics, urgent_examples, ad_examples)
    out = ROOT / "reports" / f"sources-{now:%Y-%m-%d}.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"Отчёт: {out}", file=sys.stderr)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=float, default=3)
    parser.add_argument("--max-pages", type=int, default=12)
    sys.exit(asyncio.run(amain(parser.parse_args())))


if __name__ == "__main__":
    main()
