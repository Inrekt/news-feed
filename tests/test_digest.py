from zoneinfo import ZoneInfo

from conftest import NOW, make_item
from newsfeed.digest import ArticleDigest, MAX_MESSAGE_CHARS
from newsfeed.fmt import format_article_line

TZ = ZoneInfo("Asia/Almaty")


def test_article_line_is_compact_link():
    item = make_item("Bitcoin <hits> record", url="https://coindesk.com/a?x=1&y=2", topic="articles")
    line = format_article_line(item)
    assert line == '• <b>Test</b>: <a href="https://coindesk.com/a?x=1&amp;y=2">Bitcoin &lt;hits&gt; record</a>'


def test_empty_digest_gives_nothing():
    assert ArticleDigest().flush(NOW, TZ) == []


def test_flush_groups_lines_and_clears():
    digest = ArticleDigest()
    digest.add("• one")
    digest.add("• two")
    messages = digest.flush(NOW, TZ)
    assert len(messages) == 1
    assert messages[0].startswith("📰 <b>Статьи</b>")
    assert "• one\n• two" in messages[0]
    assert digest.flush(NOW, TZ) == []


def test_long_digest_split_under_limit():
    digest = ArticleDigest()
    for i in range(200):
        digest.add(f"• <b>Source</b>: <a href=\"https://x/{i}\">{'headline ' * 8}{i}</a>")
    messages = digest.flush(NOW, TZ)
    assert len(messages) > 1
    assert all(len(m) <= MAX_MESSAGE_CHARS for m in messages)
    assert sum(m.count("• ") for m in messages) == 200


def test_pipeline_articles_use_compact_line(rules):
    from newsfeed.dedup import Deduper
    from newsfeed.pipeline import Pipeline, UrgentLimiter
    from newsfeed.stats import Stats

    pipeline = Pipeline(rules, Deduper(), UrgentLimiter(rules), Stats(), TZ)
    item = make_item("Ethereum upgrade goes live", topic="articles", route="fixed", kind="rss", can_be_urgent=False)
    outs = pipeline.process(item, NOW)
    assert outs[0].text_html.startswith("• <b>Test</b>: <a href=")
