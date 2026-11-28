"""Юзербот: отдельный аккаунт читает каналы как обычный подписчик и видит посты сразу.

Догон после пересменки — по последнему увиденному id каждого канала (общий с веб-превью).
Каналы, которые не удалось открыть, отдаются веб-превью через on_uncovered.
"""

import asyncio
import logging
from pathlib import Path
from typing import Callable, Iterable

from telethon import TelegramClient, errors, events, utils
from telethon.sessions import StringSession
from telethon.tl.functions.channels import JoinChannelRequest

from newsfeed.config import TgSource
from newsfeed.sources.common import Ctx, is_fresh, telegram_item, wait_or_stop

log = logging.getLogger(__name__)

SWEEP_SECONDS = 120
JOIN_PAUSE_SECONDS = 5
CHANNEL_PAUSE_SECONDS = 0.3
MAX_FLOOD_WAIT_SECONDS = 300
MAX_SWEEP_FAILURES = 3
FETCH_LIMIT = 100

FATAL_ERRORS = (
    errors.AuthKeyUnregisteredError,
    errors.AuthKeyDuplicatedError,
    errors.AuthKeyInvalidError,
    errors.SessionRevokedError,
    errors.SessionExpiredError,
    errors.UserDeactivatedError,
    errors.UserDeactivatedBanError,
)


class UserbotDown(Exception):
    """Сессия больше не работает — нужен новый вход (scripts/login.py)."""


class UserListener:
    def __init__(self, sources: Iterable[TgSource], api_id: int, api_hash: str, session: str | Path,
                 ctx: Ctx, locks: dict[str, asyncio.Lock], on_uncovered: Callable[[list[TgSource]], None]):
        self._sources = {s.handle.lower(): s for s in sources}
        self._api_id = api_id
        self._api_hash = api_hash
        self._session = session
        self._ctx = ctx
        self._locks = locks
        self._on_uncovered = on_uncovered
        self._by_peer: dict[int, str] = {}

    def _client(self) -> TelegramClient:
        session = self._session if isinstance(self._session, Path) else StringSession(self._session)
        return TelegramClient(session, self._api_id, self._api_hash, device_model="news-feed",
                              system_version="Linux", app_version="1.0", flood_sleep_threshold=60)

    def _lock(self, handle: str) -> asyncio.Lock:
        return self._locks.setdefault(self._sources[handle].handle, asyncio.Lock())

    async def run(self) -> None:
        client = self._client()
        try:
            await client.connect()
            if not await client.is_user_authorized():
                raise UserbotDown("сессия не авторизована")
            entities = await self._entities(client)
            uncovered = [s for h, s in self._sources.items() if h not in entities]
            if uncovered:
                self._on_uncovered(uncovered)
            self._by_peer = {utils.get_peer_id(e): h for h, e in entities.items()}
            client.add_event_handler(self._on_new, events.NewMessage(chats=list(entities.values())))
            log.info("юзербот читает %d каналов, через веб-превью — %d", len(entities), len(uncovered))
            await self._sweep_loop(client, entities)
        except FATAL_ERRORS as exc:
            raise UserbotDown(type(exc).__name__) from exc
        finally:
            await client.disconnect()

    async def _sweep_loop(self, client: TelegramClient, entities: dict) -> None:
        failures = 0
        while not self._ctx.stop.is_set():
            try:
                await self._sweep(client, entities)
                failures = 0
            except FATAL_ERRORS:
                raise
            except (ConnectionError, OSError, errors.RPCError) as exc:
                failures += 1
                log.warning("юзербот: проверка каналов не прошла (%s), подряд %d", type(exc).__name__, failures)
                if failures >= MAX_SWEEP_FAILURES:
                    raise UserbotDown(f"нет связи: {type(exc).__name__}") from exc
            await wait_or_stop(self._ctx.stop, SWEEP_SECONDS)

    async def _entities(self, client: TelegramClient) -> dict:
        """Каналы из диалогов (без лишних запросов имени), недостающие — найти и вступить."""
        found = {}
        async for dialog in client.iter_dialogs():
            username = (getattr(dialog.entity, "username", None) or "").lower()
            if username in self._sources:
                found[username] = dialog.entity
        for handle in [h for h in self._sources if h not in found]:
            entity = await self._join(client, handle)
            if entity is not None:
                found[handle] = entity
        return found

    async def _join(self, client: TelegramClient, handle: str):
        try:
            entity = await client.get_entity(handle)
            await client(JoinChannelRequest(entity))
            log.info("юзербот вступил в @%s", handle)
            await asyncio.sleep(JOIN_PAUSE_SECONDS)
            return entity
        except errors.FloodWaitError as exc:
            log.warning("вступление в @%s: Telegram просит подождать %dс — канал пойдёт через веб-превью",
                        handle, exc.seconds)
        except (ValueError, errors.RPCError) as exc:
            log.warning("канал @%s не открылся (%s)", handle, type(exc).__name__)
        return None

    async def _sweep(self, client: TelegramClient, entities: dict) -> None:
        for handle, entity in list(entities.items()):
            if self._ctx.stop.is_set():
                return
            try:
                await self._catch_up(client, handle, entity)
            except FATAL_ERRORS:
                raise
            except errors.FloodWaitError as exc:
                if exc.seconds > MAX_FLOOD_WAIT_SECONDS:
                    log.warning("FloodWait %dс — пропускаю круг проверки", exc.seconds)
                    return
                await asyncio.sleep(exc.seconds)
            except errors.RPCError as exc:
                # Канал закрылся или забанен: отдаём его веб-превью, остальные каналы не трогаем.
                log.warning("@%s недоступен юзерботу (%s) — переходит на веб-превью", handle, type(exc).__name__)
                entities.pop(handle, None)
                self._by_peer = {k: v for k, v in self._by_peer.items() if v != handle}
                self._on_uncovered([self._sources[handle]])
            await asyncio.sleep(CHANNEL_PAUSE_SECONDS)

    async def _catch_up(self, client: TelegramClient, handle: str, entity) -> None:
        source = self._sources[handle]
        async with self._lock(handle):
            last = self._ctx.state.get("tg", source.handle)
            if last is None:
                newest = await client.get_messages(entity, limit=1)
                if newest:
                    self._ctx.state.set("tg", source.handle, newest[0].id)
                return
            messages = await client.get_messages(entity, min_id=last, limit=FETCH_LIMIT)
            self.process(handle, messages)

    async def _on_new(self, event) -> None:
        handle = self._by_peer.get(event.chat_id)
        if handle is None:
            return
        async with self._lock(handle):
            self.process(handle, [event.message])

    def process(self, handle: str, messages: Iterable) -> None:
        """Отдаёт в ленту сообщения новее последнего увиденного; вызывать под замком канала."""
        source = self._sources[handle]
        last = self._ctx.state.get("tg", source.handle) or 0
        for message in sorted(messages, key=lambda m: m.id):
            if message.id <= last:
                continue
            last = message.id
            text = (message.raw_text or "").strip()
            if text and is_fresh(message.date):
                self._ctx.emit(telegram_item(source, message.id, text, message.date))
        self._ctx.state.set("tg", source.handle, last)
