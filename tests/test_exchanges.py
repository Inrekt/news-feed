import json

from conftest import FIXTURES
from newsfeed.sources.exchanges import parse_binance, parse_bithumb, parse_bybit, parse_upbit


def load(name):
    return json.loads((FIXTURES / name).read_text())


def test_upbit_items():
    items = parse_upbit(load("upbit.json"))
    by_key = {i.key: i for i in items}
    puffer = by_key["6659"]
    assert puffer.text.startswith("Upbit: PUFFER добавлен на рынок KRW")
    assert puffer.url == "https://upbit.com/service_center/notice?id=6659"
    assert puffer.force_urgent
    assert puffer.default_topic == "memes"
    assert puffer.route == "fixed"
    assert puffer.published_at.tzinfo is not None


def test_upbit_lifted_warning_not_urgent():
    items = {i.key: i for i in parse_upbit(load("upbit.json"))}
    assert not items["6636"].force_urgent


def test_binance_will_list_is_urgent_and_bstocks_go_to_us():
    items = {i.key: i for i in parse_binance(load("binance.json"))}
    rwusd = items["286557"]
    assert rwusd.force_urgent
    assert rwusd.default_topic == "memes"
    assert "binance.com" in rwusd.url
    bstocks = items["287541"]
    assert not bstocks.force_urgent
    assert bstocks.default_topic == "us"


def test_bybit_tradfi_perpetuals_are_skipped():
    items = parse_bybit(load("bybit.json"))
    assert all("TradFi" not in i.text for i in items)


def test_bybit_spot_listing_kept():
    payload = {"retCode": 0, "result": {"list": [{
        "title": "New listing: PEPE2USDT on Bybit Spot",
        "url": "https://announcements.bybit.com/article/new-listing-pepe2usdt-on-bybit-spot-abc/",
        "dateTimestamp": 1791878661000,
    }]}}
    items = parse_bybit(payload)
    assert len(items) == 1
    assert items[0].default_topic == "memes"


def test_bithumb_market_add():
    payload = [{"categories": ["마켓 추가"], "title": "[마켓 추가] 트리아(TRIA) 원화 마켓 추가",
                "pc_url": "https://feed.bithumb.com/notice/1655300", "published_at": "2026-10-15 19:05:09"}]
    items = parse_bithumb(payload)
    assert items[0].text.startswith("Bithumb: TRIA добавлен на рынок KRW")
    assert items[0].force_urgent
    assert items[0].key == "https://feed.bithumb.com/notice/1655300"


def test_bithumb_other_notices_skipped():
    payload = [{"categories": ["안내"], "title": "빗썸, 2026 올해의 브랜드 대상 선정",
                "pc_url": "https://feed.bithumb.com/notice/1655263", "published_at": "2026-10-15 19:05:09"}]
    assert parse_bithumb(payload) == []


def test_bad_payloads_return_empty():
    assert parse_upbit({"success": False}) == []
    assert parse_binance({}) == []
    assert parse_bybit({"retCode": 10001}) == []
    assert parse_bithumb("<html>302</html>") == []
