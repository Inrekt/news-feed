import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pytest

from newsfeed.config import TgSource
from newsfeed.sources.common import Ctx
from newsfeed.sources.tg_user import UserListener
from newsfeed.state import StateStore
from newsfeed.stats import Stats

SOURCE = TgSource(handle="TreeNewsFeed", name="Tree News", topic="crypto", route="keywords", urgent=True,
                  note="", max_silence_hours=48, interval=60)


@dataclass
class FakeMessage:
    id: int
    raw_text: str
    date: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@pytest.fixture
def listener(tmp_path):
    emitted = []
    ctx = Ctx(http=None, state=StateStore(tmp_path), stats=Stats(), emit=emitted.append, stop=asyncio.Event())
    lst = UserListener([SOURCE], 1, "hash", "session", ctx, locks={}, on_uncovered=lambda s: None)
    return lst, ctx, emitted


def test_process_emits_only_newer_messages_in_order(listener):
    lst, ctx, emitted = listener
    ctx.state.set("tg", "TreeNewsFeed", 10)
    lst.process("treenewsfeed", [FakeMessage(12, "B"), FakeMessage(9, "old"), FakeMessage(11, "A")])
    assert [i.text for i in emitted] == ["A", "B"]
    assert emitted[0].url == "https://t.me/TreeNewsFeed/11"
    assert ctx.state.get("tg", "TreeNewsFeed") == 12


def test_process_skips_media_without_text_but_advances(listener):
    lst, ctx, emitted = listener
    ctx.state.set("tg", "TreeNewsFeed", 10)
    lst.process("treenewsfeed", [FakeMessage(11, "")])
    assert emitted == []
    assert ctx.state.get("tg", "TreeNewsFeed") == 11


def test_same_message_from_event_and_sweep_emitted_once(listener):
    lst, ctx, emitted = listener
    ctx.state.set("tg", "TreeNewsFeed", 10)
    lst.process("treenewsfeed", [FakeMessage(11, "CPI")])
    lst.process("treenewsfeed", [FakeMessage(11, "CPI")])
    assert len(emitted) == 1


def test_stale_messages_after_long_gap_not_emitted(listener):
    lst, ctx, emitted = listener
    ctx.state.set("tg", "TreeNewsFeed", 10)
    old = datetime.now(timezone.utc) - timedelta(hours=12)
    lst.process("treenewsfeed", [FakeMessage(11, "old CPI", old), FakeMessage(12, "fresh")])
    assert [i.text for i in emitted] == ["fresh"]
    assert ctx.state.get("tg", "TreeNewsFeed") == 12
