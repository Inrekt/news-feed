from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest

from conftest import NOW, make_item
from newsfeed.dedup import Deduper
from newsfeed.pipeline import Pipeline, UrgentLimiter
from newsfeed.stats import Stats

TZ = ZoneInfo("Asia/Almaty")


@pytest.fixture
def pipeline(rules):
    return Pipeline(rules=rules, deduper=Deduper(), limiter=UrgentLimiter(rules), stats=Stats(), tz=TZ)


def test_cpi_goes_to_macro_and_urgent_copy(pipeline):
    outs = pipeline.process(make_item("U.S. CPI: +3.7% YEAR-OVER-YEAR (EST. +3.6%)"), NOW)
    assert [o.topic for o in outs] == ["macro", "urgent"]
    assert outs[0].silent and not outs[1].silent
    assert outs[1].priority < outs[0].priority


def test_second_cpi_headline_no_second_push(pipeline):
    pipeline.process(make_item("U.S. CPI: +3.7% YEAR-OVER-YEAR (EST. +3.6%)", key="a"), NOW)
    outs = pipeline.process(make_item("US CPI RISES 3.7% Y/Y, ABOVE 3.6% FORECAST AS ENERGY JUMPS", key="b"),
                            NOW + timedelta(seconds=30))
    assert [o.topic for o in outs] == ["macro"]


def test_ad_is_dropped_and_counted(pipeline):
    outs = pipeline.process(make_item("Реклама. ООО «Ромашка», erid: 2SDnjc7abc"), NOW)
    assert outs == []
    assert pipeline.stats.snapshot()["tg:test"]["ads"] == 1


def test_duplicate_dropped(pipeline):
    pipeline.process(make_item("Coinbase lists new token XYZ for trading", key="a"), NOW)
    outs = pipeline.process(make_item("Coinbase lists new token XYZ for trading!", key="b", source="tg:other"), NOW)
    assert outs == []
    assert pipeline.stats.snapshot()["tg:other"]["dups"] == 1


def test_offtopic_dropped(pipeline):
    outs = pipeline.process(make_item("В Москве открылся новый парк", route="keywords_only"), NOW)
    assert outs == []


def test_forced_urgent_exchange_listing(pipeline):
    item = make_item("Upbit: PUFFER добавлен на рынок KRW", topic="memes", route="fixed", kind="exchange",
                     force_urgent=True, urgent_key="upbit:6659")
    assert [o.topic for o in pipeline.process(item, NOW)] == ["memes", "urgent"]


def test_trump_post_urgent_only_if_market(pipeline):
    market = make_item("China has been very unfair on Tariffs!", topic="people", route="fixed", kind="trump", key="1")
    other = make_item("Happy birthday to a great American patriot!", topic="people", route="fixed",
                      kind="trump", key="2")
    assert [o.topic for o in pipeline.process(market, NOW)] == ["people", "urgent"]
    assert [o.topic for o in pipeline.process(other, NOW)] == ["people"]


def test_articles_lowest_priority_and_never_urgent(pipeline):
    item = make_item("Bitcoin hack: exchange drained of $300M", topic="articles", route="fixed", kind="rss",
                     can_be_urgent=False)
    outs = pipeline.process(item, NOW)
    assert [o.topic for o in outs] == ["articles"]
    assert outs[0].priority == 2


def test_listing_from_api_and_channel_gives_one_push(pipeline):
    api = make_item("Binance: Binance Will List RWUSD", topic="memes", route="fixed", kind="exchange",
                    force_urgent=True, key="1", source="ex:binance")
    echo = make_item("Binance EN: Binance Will List RWUSD and Introduce Zero Fee Promotion\n币安将上线", key="2",
                     source="tg:BWEnews")
    assert "urgent" in [o.topic for o in pipeline.process(api, NOW)]
    assert "urgent" not in [o.topic for o in pipeline.process(echo, NOW + timedelta(seconds=40))]


def test_official_press_release_not_filtered_as_ad(pipeline):
    item = make_item("SEC Charges Crypto Firm With Fraud", topic="us", route="fixed", kind="rss",
                     categories=("Press Release",), source="rss:sec_press")
    item = item.__class__(**{**{f: getattr(item, f) for f in item.__slots__}, "check_ads": False})
    assert [o.topic for o in pipeline.process(item, NOW)][0] == "us"
