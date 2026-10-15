from datetime import timedelta
from zoneinfo import ZoneInfo

from conftest import NOW, make_item
from newsfeed.fmt import format_item

TZ = ZoneInfo("Asia/Almaty")


def test_html_escaped_and_link():
    item = make_item("S&P <500> up", url="https://t.me/x/1")
    html = format_item(item, topic_title="📈 США / Насдак", urgent=False, now=NOW, tz=TZ)
    assert "S&amp;P &lt;500&gt; up" in html
    assert '<a href="https://t.me/x/1">' in html
    assert html.startswith("<b>Test</b>")


def test_note_shown():
    item = make_item("TARIFFS", note="неофиц., не Bloomberg")
    assert "неофиц., не Bloomberg" in format_item(item, "x", False, NOW, TZ)


def test_urgent_has_topic_prefix():
    html = format_item(make_item("CPI"), topic_title="🏦 Макро и ФРС", urgent=True, now=NOW, tz=TZ)
    assert html.startswith("🚨 <b>🏦 Макро и ФРС</b> · <b>Test</b>")


def test_old_post_shows_publication_time():
    item = make_item("old news", published_at=NOW - timedelta(minutes=10))
    assert "опубликовано 16:50" in format_item(item, "x", False, NOW, TZ)


def test_fresh_post_has_no_time():
    item = make_item("fresh", published_at=NOW - timedelta(seconds=20))
    assert "опубликовано" not in format_item(item, "x", False, NOW, TZ)


def test_long_text_truncated():
    html = format_item(make_item("A" * 5000), "x", False, NOW, TZ)
    assert len(html) < 2000
    assert "…" in html
