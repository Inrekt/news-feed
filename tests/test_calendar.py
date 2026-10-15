import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from conftest import FIXTURES
from newsfeed.sources.econ_calendar import due_reminders, group_by_time, morning_digest_text, parse_events, reminder_text

TZ = ZoneInfo("Asia/Almaty")


def events():
    payload = json.loads((FIXTURES / "ff_calendar.json").read_text())
    return parse_events(payload, countries=("USD",), impacts=("High",))


def test_parse_filters_usd_high():
    evs = events()
    assert evs
    assert all(e.country == "USD" and e.impact == "High" for e in evs)
    cpi = [e for e in evs if e.title == "CPI m/m"][0]
    assert cpi.at == datetime(2026, 10, 14, 12, 30, tzinfo=timezone.utc)


def test_group_by_time_merges_cpi_slot():
    slots = group_by_time(events())
    cpi_slot = [s for s in slots if s.at == datetime(2026, 10, 14, 12, 30, tzinfo=timezone.utc)][0]
    assert {"CPI m/m", "Core CPI m/m"} <= {e.title for e in cpi_slot.events}


def test_due_reminder_fires_once_15_min_before():
    slots = group_by_time(events())
    at = datetime(2026, 10, 14, 12, 30, tzinfo=timezone.utc)
    now = at - timedelta(minutes=14)
    due = due_reminders(slots, now, minutes_before=15, already=frozenset())
    assert [s.at for s in due] == [at]
    assert due_reminders(slots, now, minutes_before=15, already=frozenset({due[0].key})) == []


def test_no_reminder_too_early_or_after():
    slots = group_by_time(events())
    at = datetime(2026, 10, 14, 12, 30, tzinfo=timezone.utc)
    assert due_reminders(slots, at - timedelta(minutes=20), 15, frozenset()) == []
    assert due_reminders(slots, at + timedelta(minutes=1), 15, frozenset()) == []


def test_reminder_text_local_time():
    slots = group_by_time(events())
    slot = [s for s in slots if s.at == datetime(2026, 10, 14, 12, 30, tzinfo=timezone.utc)][0]
    text = reminder_text(slot, TZ, minutes_before=15)
    assert "17:30" in text
    assert "CPI m/m" in text
    assert "прогноз 0.6%" in text


def test_morning_digest_for_day():
    text = morning_digest_text(events(), datetime(2026, 10, 14).date(), TZ, fear_greed=("53", "Neutral"))
    assert "CPI m/m" in text
    assert "17:30" in text
    assert "53" in text


def test_morning_digest_empty_day():
    text = morning_digest_text(events(), datetime(2026, 10, 17).date(), TZ, fear_greed=None)
    assert "нет" in text
