from datetime import datetime, timezone
from pathlib import Path

import pytest

from newsfeed.config import load_rules
from newsfeed.models import Item

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = datetime(2026, 10, 15, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="session")
def rules():
    return load_rules(ROOT / "config" / "rules.yaml")


def make_item(text, *, topic="crypto", route="keywords", kind="telegram", source="tg:test",
              can_be_urgent=True, force_urgent=False, urgent_key="", categories=(), url="https://t.me/test/1",
              published_at=NOW, key=None, note=""):
    return Item(
        source_id=source,
        source_name="Test",
        kind=kind,
        key=key or text[:40],
        text=text,
        url=url,
        published_at=published_at,
        default_topic=topic,
        route=route,
        can_be_urgent=can_be_urgent,
        force_urgent=force_urgent,
        urgent_key=urgent_key,
        categories=tuple(categories),
        note=note,
    )
