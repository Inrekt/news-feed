"""Календарь событий США (ForexFactory): утренний список и напоминание перед выходом данных."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from html import escape
from itertools import groupby
from typing import Any, Callable, Iterable

from newsfeed.models import Outgoing
from newsfeed.sources.common import utcnow, wait_or_stop


@dataclass(frozen=True)
class Event:
    at: datetime
    title: str
    country: str
    impact: str
    forecast: str
    previous: str


@dataclass(frozen=True)
class Slot:
    at: datetime
    events: tuple[Event, ...]

    @property
    def key(self) -> str:
        return self.at.isoformat()


def parse_events(payload: Any, countries: Iterable[str], impacts: Iterable[str]) -> list[Event]:
    if not isinstance(payload, list):
        return []
    countries, impacts = set(countries), set(impacts)
    events = []
    for row in payload:
        try:
            if row["country"] not in countries or row["impact"] not in impacts:
                continue
            at = datetime.fromisoformat(row["date"]).astimezone(timezone.utc)
        except (KeyError, TypeError, ValueError):
            continue
        events.append(Event(at=at, title=row.get("title", "?"), country=row["country"], impact=row["impact"],
                            forecast=row.get("forecast") or "", previous=row.get("previous") or ""))
    return sorted(events, key=lambda e: e.at)


def group_by_time(events: Iterable[Event]) -> list[Slot]:
    ordered = sorted(events, key=lambda e: e.at)
    return [Slot(at=at, events=tuple(group)) for at, group in groupby(ordered, key=lambda e: e.at)]


def due_reminders(slots: Iterable[Slot], now: datetime, minutes_before: int, already: frozenset[str]) -> list[Slot]:
    window = timedelta(minutes=minutes_before)
    return [s for s in slots if s.at - window <= now < s.at and s.key not in already]


def _event_line(event: Event) -> str:
    details = []
    if event.forecast:
        details.append(f"прогноз {event.forecast}")
    if event.previous:
        details.append(f"было {event.previous}")
    suffix = f" — {', '.join(details)}" if details else ""
    return f"• {escape(event.title)}{suffix}"


def reminder_text(slot: Slot, tz: tzinfo, minutes_before: int) -> str:
    lines = [f"⏰ <b>Через {minutes_before} минут</b> ({slot.at.astimezone(tz):%H:%M}), США:"]
    lines.extend(_event_line(e) for e in slot.events)
    return "\n".join(lines)


def morning_digest_text(events: Iterable[Event], day: date, tz: tzinfo,
                        fear_greed: tuple[str, str] | None) -> str:
    todays = [e for e in events if e.at.astimezone(tz).date() == day]
    header = f"📅 <b>Сегодня, {day:%d.%m}</b> — важные события США (время Алматы):"
    if not todays:
        lines = [f"📅 <b>Сегодня, {day:%d.%m}</b>: важных событий США нет."]
    else:
        lines = [header]
        for slot in group_by_time(todays):
            lines.append(f"\n<b>{slot.at.astimezone(tz):%H:%M}</b>")
            lines.extend(_event_line(e) for e in slot.events)
    if fear_greed:
        value, label = fear_greed
        lines.append(f"\nИндекс страха и жадности (крипта): <b>{escape(value)}</b> ({escape(label)})")
    return "\n".join(lines)


# --- Запуск внутри смены -----------------------------------------------------------------

FEAR_GREED_URL = "https://api.alternative.me/fng/?limit=1"
FF_PAGE_URL = "https://www.forexfactory.com/calendar"
CALENDAR_FETCH_SECONDS = 3600
CALENDAR_TICK_SECONDS = 20
REMINDED_KEEP = 100
DIGEST_LATE_HOURS = 4  # позже этого утренний список уже не шлём


async def fetch_fear_greed(http) -> tuple[str, str] | None:
    try:
        response = await http.get(FEAR_GREED_URL)
        response.raise_for_status()
        row = response.json()["data"][0]
        return str(row["value"]), str(row["value_classification"])
    except Exception:  # индекс — приятное дополнение, без него список всё равно уходит
        return None


async def run_calendar(cfg, ctx, send: Callable[[Outgoing], None], topic_title: str, tz: tzinfo) -> None:
    """Раз в час обновляет календарь; напоминает за N минут; утром шлёт список на день."""
    events: list[Event] = []
    loaded = False  # без удачной загрузки утренний список соврал бы «событий нет»
    fetched_at: datetime | None = None
    while not ctx.stop.is_set():
        now = utcnow()
        if fetched_at is None or (now - fetched_at).total_seconds() >= CALENDAR_FETCH_SECONDS:
            try:
                response = await ctx.http.get(cfg.url)
                response.raise_for_status()
                events = parse_events(response.json(), cfg.countries, cfg.impacts)
                ctx.stats.fetch_ok("cal:ff")
                loaded = True
                fetched_at = now
            except Exception as exc:  # календарь не должен ронять смену
                ctx.stats.fetch_failed("cal:ff", type(exc).__name__, now)
                fetched_at = now  # следующая попытка через час, ForexFactory не любит частых запросов

        reminded = ctx.state.get("calendar", "reminded", [])
        for slot in due_reminders(group_by_time(events), now, cfg.remind_minutes_before, frozenset(reminded)):
            text = reminder_text(slot, tz, cfg.remind_minutes_before)
            send(Outgoing("calendar", text, FF_PAGE_URL, silent=True, priority=1, key=f"cal:{slot.key}"))
            send(Outgoing("urgent", f"🚨 <b>{escape(topic_title)}</b>\n{text}", FF_PAGE_URL, silent=False,
                          priority=0, key=f"cal:{slot.key}:urgent"))
            reminded = [*reminded, slot.key][-REMINDED_KEEP:]
            ctx.state.set("calendar", "reminded", reminded)

        local = now.astimezone(tz)
        today = local.date().isoformat()
        hour = cfg.morning_digest_hour
        if hour <= local.hour < hour + DIGEST_LATE_HOURS and ctx.state.get("calendar", "digest_date") != today \
                and loaded:
            text = morning_digest_text(events, local.date(), tz, await fetch_fear_greed(ctx.http))
            send(Outgoing("calendar", text, FF_PAGE_URL, silent=True, priority=1, key=f"digest:{today}"))
            ctx.state.set("calendar", "digest_date", today)
        await wait_or_stop(ctx.stop, CALENDAR_TICK_SECONDS)
