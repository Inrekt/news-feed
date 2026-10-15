import pytest

from newsfeed.sources.korean import classify_korean, describe


@pytest.mark.parametrize("title, action, tickers, markets", [
    ("소폰(SOPH) 거래지원 종료 안내 (11/16 15:00)", "delisting", ("SOPH",), ()),
    ("퍼퍼(PUFFER) KRW 마켓 디지털 자산 추가", "market_add", ("PUFFER",), ("KRW",)),
    ("깃코인(GTC) KRW, USDT 마켓 디지털 자산 추가", "market_add", ("GTC",), ("KRW", "USDT")),
    ("블러(BLUR) 거래 유의 종목 지정 안내", "warning", ("BLUR",), ()),
    ("샌드박스(SAND) 거래 유의 종목 지정 해제 안내", "warning_lifted", ("SAND",), ()),
    ("만트라(MANTRA) 거래 유의 종목 지정 기간 연장 안내", "warning_extended", ("MANTRA",), ()),
    ("폰즈(PONS) 신규 거래지원 안내 (KRW, BTC, USDT 마켓)", "listing", ("PONS",), ("KRW", "BTC", "USDT")),
    ("페이팔유에스디(PYUSD), 제이피와이코인(JPYC) 신규 거래지원 안내 (KRW, BTC, USDT 마켓) (JPYC 거래지원 개시 시점 추가 변경 안내)",
     "listing", ("PYUSD", "JPYC"), ("KRW", "BTC", "USDT")),
    ("BTC, USDT 마켓 신규 거래지원 안내 (BICO, BMT, NIL, GWEI) (BICO, BMT, NIL, GWEI 거래지원 개시 시점 추가 변경 안내)",
     "listing", ("BICO", "BMT", "NIL", "GWEI"), ("BTC", "USDT")),
    ("샌드박스(SAND) 유의 촉구 안내", "caution", ("SAND",), ()),
    ("[마켓 추가] 트리아(TRIA) 원화 마켓 추가", "market_add", ("TRIA",), ("KRW",)),
    ("[거래지원 종료] 아이콘(ICX) 거래지원 종료 안내", "delisting", ("ICX",), ()),
    ("빗썸, 2026 올해의 브랜드 대상 ‘금융사기 예방 캠페인’ 부문 선정", "other", (), ()),
])
def test_classify(title, action, tickers, markets):
    notice = classify_korean(title)
    assert notice.action == action
    assert notice.tickers == tickers
    assert notice.markets == markets


def test_change_note_flag():
    title = "헤미(HEMI), 유즈리스(USELESS) 신규 거래지원 안내 (BTC, USDT 마켓) (헤미(HEMI) 거래지원 취소 안내)"
    notice = classify_korean(title)
    assert notice.action == "listing"
    assert notice.tickers == ("HEMI", "USELESS")
    assert notice.has_change_note


def test_describe_in_russian():
    notice = classify_korean("퍼퍼(PUFFER) KRW 마켓 디지털 자산 추가")
    assert describe("Upbit", notice) == "Upbit: PUFFER добавлен на рынок KRW"


@pytest.mark.parametrize("title, urgent", [
    ("퍼퍼(PUFFER) KRW 마켓 디지털 자산 추가", True),
    ("렌조(REZ) 신규 거래지원 안내 (USDT 마켓)", True),
    ("소폰(SOPH) 거래지원 종료 안내 (11/16 15:00)", True),
    ("블러(BLUR) 거래 유의 종목 지정 안내", True),
    ("샌드박스(SAND) 거래 유의 종목 지정 해제 안내", False),
    ("크레딧코인(CTC) USDT 마켓 디지털 자산 추가", False),
])
def test_urgency(title, urgent):
    assert classify_korean(title).is_urgent == urgent


def test_bithumb_pushes_only_listings():
    from newsfeed.sources.exchanges import parse_bithumb
    payload = [
        {"title": "[투자유의] 블러(BLUR) 거래 유의 종목 지정 안내", "pc_url": "u1", "published_at": "2026-10-15 19:05:09"},
        {"title": "[마켓 추가] 트리아(TRIA) 원화 마켓 추가", "pc_url": "u2", "published_at": "2026-10-15 19:05:09"},
    ]
    urgent = {i.key: i.force_urgent for i in parse_bithumb(payload)}
    assert urgent == {"u1": False, "u2": True}
