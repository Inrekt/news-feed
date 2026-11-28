"""Одна смена ленты: все источники → конвейер → очередь → группа с ветками.

Запуск: `uv run python -m newsfeed.main [--dry-run] [--max-runtime-minutes N]`.
Переменные окружения: BOT_TOKEN, GROUP_ID (без них — только --dry-run),
TG_API_ID, TG_API_HASH и TG_SESSION (строка) или TG_SESSION_FILE (локальный файл) для юзербота.
"""

import argparse
import asyncio
import logging
import os
import signal
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Awaitable
from zoneinfo import ZoneInfo

import httpx

from newsfeed.botapi import BotApiError, TopicsError, create_topic, ensure_topics
from newsfeed.config import Sources, TgSource, load_rules, load_sources
from newsfeed.dedup import Deduper
from newsfeed.digest import ArticleDigest
from newsfeed.logsetup import setup_logging
from newsfeed.models import Item, Outgoing
from newsfeed.pipeline import Pipeline, UrgentLimiter
from newsfeed.poster import Poster
from newsfeed.rules import Rules
from newsfeed.sources.common import USER_AGENT, Ctx, utcnow, wait_or_stop
from newsfeed.sources.econ_calendar import run_calendar
from newsfeed.sources.exchanges import run_exchange
from newsfeed.sources.rss import run_rss
from newsfeed.sources.tg_user import UserbotDown, UserListener
from newsfeed.sources.tg_web import run_tg_web
from newsfeed.state import StateStore
from newsfeed.stats import Stats
from newsfeed.summary import SourceMeta, run_daily_summary

log = logging.getLogger("newsfeed")

ROOT = Path(__file__).resolve().parents[2]
SAVE_EVERY_SECONDS = 60
PUSH_EVERY_SECONDS = 300
DIGEST_EVERY_SECONDS = 3600
DRAIN_SECONDS = 300  # смена 335 мин при потолке задания 350 — запас есть
SETUP_ATTEMPTS = 4
USERBOT_ALERT_EVERY = timedelta(hours=6)
KINDS = ("telegram", "rss", "exchanges", "calendar")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Лента новостей → Telegram-группа с ветками")
    parser.add_argument("--dry-run", action="store_true", help="печатать сообщения, ничего не отправлять")
    parser.add_argument("--max-runtime-minutes", type=float, default=0, help="длина смены; 0 — без конца")
    parser.add_argument("--only", default=",".join(KINDS), help=f"какие источники включить: {','.join(KINDS)}")
    parser.add_argument("--state-dir", default=str(ROOT / "state"))
    parser.add_argument("--config-dir", default=str(ROOT / "config"))
    return parser.parse_args(argv)


async def guarded(name: str, coro: Awaitable) -> None:
    """Падение одного источника не останавливает остальные."""
    try:
        await coro
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("задача %s упала", name)


def source_meta(sources: Sources) -> dict[str, SourceMeta]:
    meta = {s.source_id: SourceMeta(s.name, s.max_silence_hours, True) for s in sources.telegram}
    meta |= {s.source_id: SourceMeta(s.name, s.max_silence_hours, s.kind == "trump") for s in sources.rss}
    meta |= {s.source_id: SourceMeta(s.name, 10**6, False) for s in sources.exchanges}
    meta["cal:ff"] = SourceMeta("Календарь ForexFactory", 10**6, False)
    return meta


class Shift:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.only = {k.strip() for k in args.only.split(",") if k.strip()}
        config = Path(args.config_dir)
        self.rules: Rules = load_rules(config / "rules.yaml")
        self.sources: Sources = load_sources(config / "sources.yaml", set(self.rules.topics))
        self.tz = ZoneInfo(self.sources.calendar.timezone)
        self.state = StateStore(Path(args.state_dir))
        now = utcnow()
        self.stats = Stats(self.state.get("stats"))
        self.deduper = Deduper.from_state(self.state.get("dedup"), now)
        self.limiter = UrgentLimiter(self.rules, self.state.get("urgent_last"))
        self.pipeline = Pipeline(self.rules, self.deduper, self.limiter, self.stats, self.tz)
        self.stop = asyncio.Event()
        self.drain = asyncio.Event()  # поднимается после остановки источников и сброса подборки
        self.token = os.environ.get("BOT_TOKEN", "")
        self.chat_id = os.environ.get("GROUP_ID", "")
        self.locks: dict[str, asyncio.Lock] = {}
        self.web_tasks: list[asyncio.Task] = []
        self.digest = ArticleDigest()

    # --- состояние --------------------------------------------------------------------

    def persist(self) -> None:
        self.state.set_section("stats", self.stats.to_state())
        self.state.set_section("dedup", self.deduper.to_state())
        self.state.set_section("urgent_last", self.limiter.to_state())
        self.state.save()

    async def keep_state(self) -> None:
        last_push = 0.0
        while not self.stop.is_set():
            await wait_or_stop(self.stop, SAVE_EVERY_SECONDS)
            self.persist()
            now = utcnow()
            if now.timestamp() - last_push >= PUSH_EVERY_SECONDS:
                self.state.heartbeat(now)
                await self.state.push()
                last_push = now.timestamp()

    async def stop_after(self, minutes: float) -> None:
        await asyncio.sleep(minutes * 60)
        log.info("смена отработала %.0f мин — сворачиваюсь", minutes)
        self.stop.set()

    # --- отправка ---------------------------------------------------------------------

    def emit(self, item: Item) -> None:
        for out in self.pipeline.process(item, utcnow()):
            if out.topic == "articles":
                self.digest.add(out.text_html)
            else:
                self.poster.submit(out)

    def flush_digest(self) -> None:
        for i, text in enumerate(self.digest.flush(utcnow(), self.tz)):
            self.poster.submit(Outgoing("articles", text, "", silent=True, priority=2,
                                        key=f"digest:{utcnow().isoformat()}:{i}"))

    async def send_digests(self) -> None:
        while not self.stop.is_set():
            await wait_or_stop(self.stop, DIGEST_EVERY_SECONDS)
            self.flush_digest()

    async def recreate_topic(self, topic: str) -> int | None:
        try:
            thread = await create_topic(self.http, self.token, self.chat_id, self.rules, topic)
        except BotApiError as exc:
            log.error("ветку %r не удалось пересоздать: %s", topic, exc.description)
            return None
        except httpx.HTTPError as exc:
            log.error("ветку %r не удалось пересоздать: сеть, %s", topic, type(exc).__name__)
            return None
        self.state.set("topics", topic, thread)
        log.warning("ветка %r была удалена — создана заново", topic)
        return thread

    def alert_userbot_down(self, reason: str) -> None:
        last = self.state.get("alerts", "userbot_down_at")
        now = utcnow()
        if last and now - datetime.fromisoformat(last) < USERBOT_ALERT_EVERY:
            return
        self.state.set("alerts", "userbot_down_at", now.isoformat())
        text = (
            f"⚠️ <b>Юзербот отвалился</b> ({reason}).\n"
            "Каналы пока читаются через веб-превью — задержка до минуты, остальное работает.\n"
            "Чтобы вернуть мгновенную скорость: на маке <code>~/.venvs/news-feed/bin/python scripts/login.py</code>, "
            "код из Telegram, новую строку — в секрет GitHub <code>TG_SESSION</code>."
        )
        self.poster.submit(Outgoing("service", text, "", silent=False, priority=0, key=f"alert:{now.isoformat()}"))

    # --- Telegram-каналы ----------------------------------------------------------------

    def start_web(self, sources: list[TgSource]) -> None:
        for source in sources:
            name = f"web:{source.handle}"
            self.web_tasks.append(asyncio.create_task(
                guarded(name, run_tg_web(source, self.ctx, self.locks)), name=name))

    def userbot_session(self) -> str | Path | None:
        if os.environ.get("TG_SESSION_FILE"):
            return Path(os.environ["TG_SESSION_FILE"]).with_suffix("")
        return os.environ.get("TG_SESSION") or None

    async def run_telegram(self) -> None:
        sources = list(self.sources.telegram)
        session = self.userbot_session()
        api_id, api_hash = os.environ.get("TG_API_ID"), os.environ.get("TG_API_HASH")
        if not (session and api_id and api_hash):
            log.info("юзербот не настроен — %d каналов читаются через веб-превью", len(sources))
            self.start_web(sources)
            return
        listener = UserListener(sources, int(api_id), api_hash, session, self.ctx, self.locks,
                                on_uncovered=self.start_web)
        try:
            await listener.run()
            return
        except asyncio.CancelledError:
            raise
        except UserbotDown as exc:
            reason = str(exc)
        except Exception as exc:  # любая другая поломка юзербота — тот же запасной путь
            reason = type(exc).__name__
        log.error("юзербот отвалился: %s — перехожу на веб-превью", reason)
        self.alert_userbot_down(reason)
        covered = {t.get_name() for t in self.web_tasks}
        self.start_web([s for s in sources if f"web:{s.handle}" not in covered])

    # --- смена целиком ----------------------------------------------------------------

    async def setup_topics(self) -> dict[str, int]:
        """Ветки группы; сбой сети на старте не должен рвать цепочку смен."""
        if self.args.dry_run:
            return {}
        for attempt in range(SETUP_ATTEMPTS):
            try:
                topics = await ensure_topics(self.http, self.token, self.chat_id, self.rules,
                                             self.state.get("topics") or {})
                break
            except httpx.HTTPError as exc:
                if attempt == SETUP_ATTEMPTS - 1:
                    raise TopicsError(f"нет связи с Telegram: {type(exc).__name__}") from None
                log.warning("ветки: сеть (%s), повтор через %dс", type(exc).__name__, 5 * 2 ** attempt)
                await asyncio.sleep(5 * 2 ** attempt)
        self.state.set_section("topics", topics)
        self.state.save()
        return topics

    def source_tasks(self) -> list[Awaitable]:
        tasks: list[Awaitable] = []
        if "rss" in self.only:
            tasks += [guarded(s.source_id, run_rss(s, self.ctx)) for s in self.sources.rss]
        if "exchanges" in self.only:
            tasks += [guarded(s.source_id, run_exchange(s, self.ctx)) for s in self.sources.exchanges]
        if "calendar" in self.only:
            title = self.rules.topics["calendar"].title
            tasks.append(guarded("calendar", run_calendar(self.sources.calendar, self.ctx, self.poster.submit,
                                                          title, self.tz)))
        if "telegram" in self.only:
            tasks.append(guarded("telegram", self.run_telegram()))
        return tasks

    async def run(self) -> int:
        async with httpx.AsyncClient(timeout=20, follow_redirects=True,
                                     headers={"User-Agent": USER_AGENT}) as http:
            self.http = http
            self.poster = Poster(http, self.token, self.chat_id, self.stats, dry_run=self.args.dry_run,
                                 recreate=self.recreate_topic)
            try:
                self.poster.topics = await self.setup_topics()
            except (TopicsError, BotApiError) as exc:
                log.error("ветки группы не готовы: %s", exc)
                return 2
            self.ctx = Ctx(http=http, state=self.state, stats=self.stats, emit=self.emit, stop=self.stop)
            meta = source_meta(self.sources)
            background = [
                asyncio.create_task(guarded("state", self.keep_state())),
                asyncio.create_task(guarded("digest", self.send_digests())),
                asyncio.create_task(guarded("summary", run_daily_summary(
                    self.ctx, self.poster.submit, meta, self.tz, self.sources.calendar.morning_digest_hour))),
            ]
            if self.args.max_runtime_minutes > 0:
                background.append(asyncio.create_task(self.stop_after(self.args.max_runtime_minutes)))
            sources = [asyncio.create_task(t) for t in self.source_tasks()]
            poster = asyncio.create_task(self.poster.run(self.drain))
            log.info("смена началась: %s", ", ".join(sorted(self.only)))

            await self.stop.wait()
            for task in [*sources, *self.web_tasks]:
                task.cancel()
            await asyncio.gather(*sources, *self.web_tasks, return_exceptions=True)
            self.flush_digest()  # хвост подборки уходит до конца смены, а не теряется
            self.drain.set()
            try:
                await asyncio.wait_for(poster, DRAIN_SECONDS)
            except TimeoutError:
                log.warning("очередь не успела опустеть, осталось %d сообщений", self.poster.pending())
            except Exception as exc:
                log.error("отправка упала: %s", type(exc).__name__)
            for task in background:
                task.cancel()
            await asyncio.gather(*background, return_exceptions=True)
            self.persist()
            self.state.heartbeat(utcnow())
            await self.state.push()
        return 0


async def amain(args: argparse.Namespace) -> int:
    if not args.dry_run and not (os.environ.get("BOT_TOKEN") and os.environ.get("GROUP_ID")):
        log.error("нет BOT_TOKEN или GROUP_ID — запустите с --dry-run или задайте переменные")
        return 2
    shift = Shift(args)
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, shift.stop.set)
        except NotImplementedError:
            pass
    return await shift.run()


def main(argv: list[str] | None = None) -> None:
    setup_logging()
    sys.exit(asyncio.run(amain(parse_args(argv))))


if __name__ == "__main__":
    main()
