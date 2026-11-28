from datetime import timedelta
from zoneinfo import ZoneInfo

from conftest import NOW
from newsfeed.stats import Stats
from newsfeed.summary import SourceMeta, summary_text

TZ = ZoneInfo("Asia/Almaty")
META = {
    "tg:markettwits": SourceMeta("MarketTwits", 48, True),
    "tg:TreeNewsFeed": SourceMeta("Tree News", 720, True),
    "tg:oilfly": SourceMeta("Oilfly", 48, True),
    "ex:bithumb": SourceMeta("Bithumb", 48, False),
}


def build_stats():
    stats = Stats()
    for _ in range(5):
        stats.inc("tg:markettwits", "in")
    stats.inc("tg:markettwits", "sent", 3)
    stats.inc("tg:markettwits", "ads", 2)
    stats.mark_seen("tg:markettwits", NOW - timedelta(hours=1))
    stats.mark_seen("tg:TreeNewsFeed", NOW - timedelta(hours=100))
    stats.mark_seen("tg:oilfly", NOW - timedelta(hours=60))
    for _ in range(4):
        stats.fetch_failed("ex:bithumb", "HTTPStatusError", NOW)
    return stats


def test_totals_and_top():
    text = summary_text(build_stats(), META, NOW, TZ)
    assert "Пришло 5 · отправлено 3" in text
    assert "реклама 2" in text
    assert "MarketTwits 3" in text


def test_silence_respects_per_source_limit():
    text = summary_text(build_stats(), META, NOW, TZ)
    assert "Oilfly — 60 ч" in text
    assert "Tree News" not in text.split("Молчат")[1]


def test_failing_source_listed():
    text = summary_text(build_stats(), META, NOW, TZ)
    assert "Bithumb — HTTPStatusError, 4 раз подряд" in text


def test_never_seen_channel_flagged_after_silence_limit():
    stats = build_stats()
    meta = {**META, "tg:ghost": SourceMeta("Ghost", 48, True)}
    early = summary_text(stats, meta, NOW, TZ)
    assert "Ghost" not in early
    late = summary_text(stats, meta, NOW + timedelta(hours=200), TZ)
    assert "Ghost — ни одного сообщения" in late


def test_started_survives_daily_reset():
    stats = build_stats()
    started = stats.started()
    stats.reset_counters(NOW)
    assert stats.started() == started
    assert Stats(stats.to_state()).started() == started
