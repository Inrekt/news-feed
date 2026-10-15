"""Разбор корейских заголовков Upbit и Bithumb по шаблону — без переводчика."""

import re
from dataclasses import dataclass

_SINGLE_TICKER = re.compile(r"\(([A-Z0-9]{2,15})\)")
_TICKER_LIST = re.compile(r"\(([A-Z0-9]{2,15}(?:,\s?[A-Z0-9]{2,15})+)\)")
_MARKETS = re.compile(r"([A-Z]{3,4}(?:,\s?[A-Z]{3,4})*)\s*마켓")

# Порядок важен: «거래지원 종료» содержит «거래지원», «지정 해제» содержит «지정».
_ACTIONS = (
    ("delisting", ("거래지원 종료",)),
    ("warning_lifted", ("유의 종목 지정 해제",)),
    ("warning_extended", ("유의 종목 지정 기간 연장",)),
    ("warning", ("유의 종목 지정", "투자유의")),
    ("caution", ("유의 촉구",)),
    ("listing", ("신규 거래지원",)),
    ("market_add", ("마켓 추가", "마켓 디지털 자산 추가")),
)

_DESCRIPTIONS = {
    "listing": "листинг {tickers}{markets}",
    "market_add": "{tickers} {added} на {market_word} {market_list}",
    "delisting": "делистинг {tickers}",
    "warning": "предупреждение по {tickers} (риск делистинга)",
    "warning_lifted": "снято предупреждение с {tickers}",
    "warning_extended": "продлено предупреждение по {tickers}",
    "caution": "призыв к осторожности по {tickers}",
    "other": "объявление",
}


@dataclass(frozen=True)
class KoreanNotice:
    action: str
    tickers: tuple[str, ...]
    markets: tuple[str, ...]
    has_change_note: bool

    @property
    def is_urgent(self) -> bool:
        return self.is_listing or self.action in ("delisting", "warning")

    @property
    def is_listing(self) -> bool:
        """Новый листинг или выход на рынок KRW — то, что двигает цену сильнее всего."""
        return self.action == "listing" or (self.action == "market_add" and "KRW" in self.markets)


def _unique(values: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


def _tickers(title: str) -> tuple[str, ...]:
    found = list(_SINGLE_TICKER.findall(title))
    for group in _TICKER_LIST.findall(title):
        found.extend(t.strip() for t in group.split(","))
    return _unique(found)


def _markets(title: str) -> tuple[str, ...]:
    markets: list[str] = []
    if "원화 마켓" in title:
        markets.append("KRW")
    for group in _MARKETS.findall(title):
        markets.extend(m.strip() for m in group.split(","))
    return _unique(markets)


def classify_korean(title: str) -> KoreanNotice:
    action = next((name for name, marks in _ACTIONS if any(m in title for m in marks)), "other")
    if action == "other":
        return KoreanNotice("other", (), (), False)
    markets = _markets(title) if action in ("listing", "market_add") else ()
    return KoreanNotice(
        action=action,
        tickers=_tickers(title),
        markets=markets,
        has_change_note="취소" in title or "변경" in title,
    )


def describe(exchange: str, notice: KoreanNotice) -> str:
    tickers = ", ".join(notice.tickers) or "?"
    many_markets = len(notice.markets) > 1
    text = _DESCRIPTIONS[notice.action].format(
        tickers=tickers,
        markets=f" (рынки {', '.join(notice.markets)})" if notice.markets else "",
        added="добавлены" if len(notice.tickers) > 1 else "добавлен",
        market_word="рынки" if many_markets else "рынок",
        market_list=", ".join(notice.markets) or "?",
    )
    suffix = " · ⚠️ в объявлении есть изменения или отмена" if notice.has_change_note else ""
    return f"{exchange}: {text}{suffix}"
