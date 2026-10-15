import feedparser

from conftest import FIXTURES, NOW
from newsfeed.config import RssSource
from newsfeed.sources.rss import clean_trump_text, entries_to_items

TRUMP = RssSource(id="trump", name="Трамп", url="https://www.trumpstruth.org/feed", topic="people",
                  route="fixed", kind="trump", interval=30, urgent=True, max_silence_hours=72)


def test_trump_media_only_posts_skipped():
    parsed = feedparser.parse((FIXTURES / "trump.xml").read_bytes())
    items = entries_to_items(TRUMP, parsed, NOW)
    assert all(i.text.strip() for i in items)
    assert all("View video" not in i.text and "View image" not in i.text for i in items)
    assert all(i.kind == "trump" for i in items)


def test_trump_link_points_to_truth_social():
    parsed = feedparser.parse((FIXTURES / "trump.xml").read_bytes())
    items = entries_to_items(TRUMP, parsed, NOW)
    assert items
    assert all(i.url.startswith("https://truthsocial.com/") or "trumpstruth.org" in i.url for i in items)


def test_clean_trump_text():
    html = "<p>China has been very unfair!</p>View image"
    assert clean_trump_text(html) == "China has been very unfair!"
    assert clean_trump_text("View video") == ""
    assert clean_trump_text("RT: https://truthsocial.com/users/realDonaldTrump/statuses/1View image") == ""


def test_generic_feed_uses_title_and_categories():
    source = RssSource(id="x", name="X", url="https://x", topic="articles", route="fixed", kind="rss",
                       interval=90, urgent=False, max_silence_hours=48)
    parsed = feedparser.parse("""<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>
      <item><title>Bitcoin hits record</title><link>https://x/a</link><guid>a1</guid>
      <category>Press Release</category><pubDate>Thu, 15 Oct 2026 11:00:00 +0000</pubDate></item>
    </channel></rss>""")
    items = entries_to_items(source, parsed, NOW)
    assert len(items) == 1
    assert items[0].text == "Bitcoin hits record"
    assert items[0].key == "a1"
    assert items[0].categories == ("Press Release",)
    assert items[0].can_be_urgent is False
