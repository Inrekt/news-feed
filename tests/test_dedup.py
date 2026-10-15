from datetime import timedelta

from conftest import NOW
from newsfeed.dedup import Deduper, normalize, numbers


def test_normalize_strips_source_suffix_and_markers():
    assert normalize("*CME GROUP TO LAUNCH UNISWAP FUTURES ON OCT. 19: BBG") == \
        normalize("CME Group to launch Uniswap futures on Oct. 19")


def test_numbers_extracted():
    assert numbers("U.S. CPI: +3.4% YoY (EST. +3.4%)") == ("3.4", "3.4")
    assert numbers("BTC above $120,000") == ("120000",)


def test_same_headline_from_two_channels_is_duplicate():
    dedup = Deduper()
    assert not dedup.check_and_remember("*CME GROUP TO LAUNCH BITCOIN CASH, UNISWAP FUTURES ON OCT. 19: BBG", NOW)
    assert dedup.check_and_remember("CME Group to launch Bitcoin Cash, Uniswap futures on Oct. 19", NOW)


def test_different_numbers_are_not_duplicates():
    dedup = Deduper()
    assert not dedup.check_and_remember("U.S. CPI: +3.4% YEAR-OVER-YEAR (EST. +3.4%)", NOW)
    assert not dedup.check_and_remember("U.S. CPI: +3.7% YEAR-OVER-YEAR (EST. +3.6%)", NOW)


def test_short_subset_is_not_duplicate():
    dedup = Deduper()
    assert not dedup.check_and_remember("BITCOIN ETF APPROVED BY SEC", NOW)
    assert not dedup.check_and_remember("BITCOIN", NOW)


def test_window_expires():
    dedup = Deduper(window_seconds=1800)
    dedup.check_and_remember("Coinbase lists new token XYZ for trading", NOW)
    later = NOW + timedelta(minutes=31)
    assert not dedup.check_and_remember("Coinbase lists new token XYZ for trading", later)


def test_state_roundtrip():
    dedup = Deduper()
    dedup.check_and_remember("Coinbase lists new token XYZ for trading", NOW)
    restored = Deduper.from_state(dedup.to_state(), NOW + timedelta(minutes=1))
    assert restored.check_and_remember("Coinbase lists new token XYZ for trading", NOW + timedelta(minutes=1))
