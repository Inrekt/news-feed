from conftest import FIXTURES
from newsfeed.sources.tg_web import next_before, parse_page


def test_parse_tree_page():
    html = (FIXTURES / "tg_tree.html").read_text()
    posts = parse_page(html)
    assert len(posts) == 20
    last = posts[-1]
    assert last.id == 8177
    assert last.text.startswith("U.S. CPI: +3.7% YEAR-OVER-YEAR")
    assert last.date.isoformat() == "2026-10-14T12:30:04+00:00"
    assert [p.id for p in posts] == sorted(p.id for p in posts)


def test_parse_keeps_line_breaks():
    html = (FIXTURES / "tg_tree.html").read_text()
    cpi = parse_page(html)[-1]
    assert "\nU.S. CORE CPI" in cpi.text


def test_next_before():
    html = (FIXTURES / "tg_tree.html").read_text()
    assert next_before(html) == 8157


def test_empty_page():
    assert parse_page("<html></html>") == []
    assert next_before("<html></html>") is None
