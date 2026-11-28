"""Суточная сводка в ⚙️: сколько пришло и ушло, кто молчит, кто не отвечает."""

from dataclasses import dataclass
from datetime import datetime, tzinfo
from html import escape
from typing import Callable

from newsfeed.models import Outgoing
from newsfeed.sources.common import Ctx, utcnow, wait_or_stop
from newsfeed.stats import Stats

TOP_SOURCES = 7
FAILING_AFTER = 3
SUMMARY_MINUTE = 5
TICK_SECONDS = 60
LATE_HOURS = 4


@dataclass(frozen=True)
class SourceMeta:
    name: str
    max_silence_hours: int
    watch_silence: bool  # молчание важно для каналов и Трампа; RSS и биржи проверяются по ошибкам


def _local(iso: str | None, tz: tzinfo) -> str:
    return datetime.fromisoformat(iso).astimezone(tz).strftime("%d.%m %H:%M") if iso else "?"


def summary_text(stats: Stats, meta: dict[str, SourceMeta], now: datetime, tz: tzinfo) -> str:
    counters = stats.snapshot()
    poster = counters.pop("poster", {})
    total = {k: sum(c.get(k, 0) for c in counters.values()) for k in ("in", "sent", "urgent", "ads", "dups", "offtopic")}
    lines = [
        f"⚙️ <b>Сводка</b> с {_local(stats.since(), tz)}",
        f"Пришло {total['in']} · отправлено {total['sent']} · в 🚨 {total['urgent']}",
        f"Отрезано: реклама {total['ads']}, дубли {total['dups']}, не по теме {total['offtopic']}",
    ]
    if poster.get("failed") or poster.get("dropped_backlog"):
        lines.append(f"Не доставлено: {poster.get('failed', 0)}, выброшено из переполненной очереди статей: "
                     f"{poster.get('dropped_backlog', 0)}")

    top = sorted(counters.items(), key=lambda kv: kv[1].get("sent", 0), reverse=True)[:TOP_SOURCES]
    top = [(sid, c) for sid, c in top if c.get("sent")]
    if top:
        names = ", ".join(f"{escape(meta[sid].name if sid in meta else sid)} {c['sent']}" for sid, c in top)
        lines.append(f"\nБольше всего: {names}")

    last_seen = stats.last_seen()
    started = stats.started()
    silent = []
    for sid, m in meta.items():
        if not m.watch_silence:
            continue
        if sid in last_seen:
            hours = (now - datetime.fromisoformat(last_seen[sid])).total_seconds() / 3600
            if hours > m.max_silence_hours:
                silent.append(f"{escape(m.name)} — {hours:.0f} ч")
        elif started and (now - datetime.fromisoformat(started)).total_seconds() / 3600 > m.max_silence_hours:
            silent.append(f"{escape(m.name)} — ни одного сообщения с {_local(started, tz)}")
    if silent:
        lines.append("\n🔇 Молчат: " + "; ".join(silent))

    failing = [
        f"{escape(meta[sid].name if sid in meta else sid)} — {escape(e.get('reason', '?'))}, "
        f"{e['count']} раз подряд с {_local(e.get('first_at'), tz)}"
        for sid, e in stats.errors().items()
        if e.get("count", 0) >= FAILING_AFTER
    ]
    if failing:
        lines.append("\n❗ Не отвечают:\n" + "\n".join(f"• {f}" for f in failing))
    return "\n".join(lines)


async def run_daily_summary(ctx: Ctx, send: Callable[[Outgoing], None], meta: dict[str, SourceMeta],
                            tz: tzinfo, hour: int) -> None:
    while not ctx.stop.is_set():
        now = utcnow()
        local = now.astimezone(tz)
        today = local.date().isoformat()
        due = (local.hour, local.minute) >= (hour, SUMMARY_MINUTE) and local.hour < hour + LATE_HOURS
        if due and ctx.state.get("summary", "date") != today:
            send(Outgoing("service", summary_text(ctx.stats, meta, now, tz), "", silent=True, priority=1,
                          key=f"summary:{today}"))
            ctx.stats.reset_counters(now)
            ctx.state.set("summary", "date", today)
        await wait_or_stop(ctx.stop, TICK_SECONDS)
