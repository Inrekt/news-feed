import pytest

from conftest import make_item


class TestAds:
    @pytest.mark.parametrize("text", [
        "Реклама. ООО «Ромашка», ИНН 7700000000, erid: 2SDnjc7abc",
        "Лучший канал про инвестиции 👉 t.me/+AbCdEf123\n#реклама",
        "Giveaway! Win 1000 USDT, just follow and retweet",
        "Sponsored: the next 100x token is here",
        "Забирай промокод на бонус 50$",
    ])
    def test_marked_ads_are_detected(self, rules, text):
        assert rules.is_ad(text)

    @pytest.mark.parametrize("text", [
        "U.S. CPI: +3.7% YEAR-OVER-YEAR (EST. +3.6%)",
        "❗️ 🛢 #нефть НЕФТЬ выросла после анонса стран-участниц МЭА",
        "Binance will list PEPE with seed tag applied",
        "Рекламный рынок США вырос на 5% — данные IAB",
    ])
    def test_normal_news_is_not_ad(self, rules, text):
        assert not rules.is_ad(text)

    def test_lottery_news_is_not_ad(self, rules):
        assert not rules.is_ad("Лотерея грин-карт США состоится: суд обязал Госдеп провести розыгрыш DV-2027")

    def test_press_release_category_is_ad(self, rules):
        assert rules.is_ad("Project X launches mainnet", categories=("Press Release",))

    def test_sponsored_url_is_ad(self, rules):
        assert rules.is_ad("Some title", url="https://cryptoslate.com/press-releases/abc/")


class TestRouting:
    def test_cpi_from_crypto_channel_goes_to_macro(self, rules):
        item = make_item("U.S. CPI: +3.7% YEAR-OVER-YEAR (EST. +3.6%)", topic="crypto")
        assert rules.route(item) == "macro"

    def test_bitcoin_post_stays_in_default_crypto(self, rules):
        item = make_item("BLACKROCK BITCOIN ETF SEES $500M INFLOWS AS NASDAQ RALLIES", topic="crypto")
        assert rules.route(item) == "crypto"

    def test_trump_statement_goes_to_people_even_from_crypto_channel(self, rules):
        item = make_item("TRUMP: BITCOIN IS GOING TO THE MOON", topic="crypto")
        assert rules.route(item) == "people"

    def test_walter_style_trump_says(self, rules):
        item = make_item("*TRUMP SAYS CHINA TARIFFS WILL GO TO 100%", topic="us")
        assert rules.route(item) == "people"

    def test_listing_goes_to_memes(self, rules):
        item = make_item("UPBIT WILL LIST PEPE ON KRW MARKET", topic="crypto")
        assert rules.route(item) == "memes"

    def test_oil_from_markettwits_goes_to_commodities(self, rules):
        item = make_item("❗️ 🛢 #нефть НЕФТЬ выросла после анонса стран МЭА", topic="us", route="keywords_only")
        assert rules.route(item) == "commodities"

    def test_russian_stock_news_dropped_for_keywords_only(self, rules):
        item = make_item("🇷🇺 #IRAO ИНТЕР РАО ПОДПИСАЛО СОГЛАШЕНИЕ С МОНГОЛЬСКОЙ ТЭЦ-3", topic="us",
                         route="keywords_only")
        assert rules.route(item) is None

    def test_goldman_is_not_gold(self, rules):
        item = make_item("Goldman Sachs raises target for Nvidia", topic="us")
        assert rules.route(item) == "us"

    def test_fixed_route_ignores_keywords(self, rules):
        item = make_item("Whale moved 10,000 BTC to Binance amid CPI fears", topic="whales", route="fixed")
        assert rules.route(item) == "whales"

    def test_filter_only_keeps_default_topic_when_matched(self, rules):
        item = make_item("Нефть Brent подорожала до $90", topic="articles", route="filter_only")
        assert rules.route(item) == "articles"

    def test_filter_only_drops_unrelated(self, rules):
        item = make_item("В Москве открылся новый парк", topic="articles", route="filter_only")
        assert rules.route(item) is None

    def test_china_is_not_whale(self, rules):
        item = make_item("Китай снизил ставки по кредитам", topic="crypto", route="keywords_only")
        assert rules.route(item) == "macro"


class TestUrgent:
    def test_cpi_print_is_urgent(self, rules):
        assert rules.urgent_group("U.S. CPI: +3.7% YEAR-OVER-YEAR (EST. +3.6%)") == "macro_data"

    def test_cpi_preview_without_numbers_is_not_urgent(self, rules):
        assert rules.urgent_group("What to expect from CPI this week") is None

    def test_exchange_hack_is_urgent(self, rules):
        text = "BITGET CONFIRMS HACK WITH LOSSES APPROX. $350M, CLAIMS USER FUNDS ARE SAFE"
        assert rules.urgent_group(text) == "crypto_shock"

    def test_fed_decision_is_urgent(self, rules):
        assert rules.urgent_group("*FED CUTS RATES BY 25 BPS TO 3.75%-4.00%") == "fed"

    def test_ordinary_news_is_not_urgent(self, rules):
        assert rules.urgent_group("Citi Partners With Coinbase to Enable Stablecoin Payments") is None

    def test_cooldown_per_group(self, rules):
        assert rules.cooldown_seconds("macro_data") == 600
        assert rules.cooldown_seconds("listings") == 600
        assert rules.cooldown_seconds("unknown") == 0

    @pytest.mark.parametrize("text", [
        "🧊 Хакеры устроили Франции разморозку\nВ ночь на 12 октября неизвестные взломали системы охлаждения",
        "🔐 ИИ взломает криптокошельки? Спросили у экспертов",
        "INVESTORS PILE INTO LONG-TERM U.S. TREASURIES AHEAD OF CPI AND FED DECISION\nThe Fed keeps rates at 4%",
        "JAPAN CPI: +2.9% Y/Y (EST. +2.8%)",
        "#Политика БЮДЖЕТ РФ НЕ ПОЛУЧИТ ДОПДОХОДОВ, ТАК КАК НЕТ ВЫВОЗНЫХ ПОШЛИН",
        "Trump: Putin wants to make a deal, we need to get Zelenskyy to make a deal",
        "FED'S WILLIAMS SEES ONE MORE RATE HIKE IN 2026, NONE IN 2027",
        "SWISS NON-FARM PAYROLLS ACTUAL 5.684M (FORECAST -, PREVIOUS 5.698M) $MACRO|FJ",
        "FRENCH NON-FARM PAYROLLS REVISED ACTUAL 0.0% (FORECAST -, PREVIOUS -0.1%)",
        "China foreign ministry, on US tariffs announcement: Tariff wars and trade wars serve no one's interests",
        "EU's Trade Chief Sefcovic: It's important to respect 15% tariff concluded with the US",
    ])
    def test_false_alarms_from_november_measurement(self, rules, text):
        assert rules.urgent_group(text) is None

    @pytest.mark.parametrize("text, group", [
        ("U.S. NONFARM PAYROLLS +150K (EST. +120K)", "macro_data"),
        ("*US NONFARM PAYROLLS ACTUAL 150K (FORECAST 120K)", "macro_data"),
        ("WHITE HOUSE ANNOUNCES 25% TARIFFS ON EU CARS", "tariffs"),
        ("U.S. TO IMPOSE TARIFFS ON CHINESE CHIPS FROM DEC 1", "tariffs"),
    ])
    def test_real_us_events_still_urgent(self, rules, text, group):
        assert rules.urgent_group(text) == group

    @pytest.mark.parametrize("text", [
        "FED'S WILLIAMS SEES ONE MORE RATE HIKE IN 2026, NONE IN 2027",
    ])
    def test_false_alarms_from_measurement_are_not_urgent(self, rules, text):
        assert rules.urgent_group(text) is None

    def test_trump_on_market_is_urgent(self, rules):
        assert rules.urgent_group("*TRUMP: CHINA TARIFFS WILL GO TO 100% NOV 1") in ("tariffs", "trump")
        assert rules.urgent_group("TRUMP SAYS OIL WILL DROP LIKE A ROCK") == "trump"

    def test_trump_china_geopolitics_not_market(self, rules):
        assert not rules.trump_is_market("Radical Left Morons say China and Russia are helping Iran")
        assert rules.trump_is_market("China must open its market, the trade deal is close")

    def test_trump_market_post(self, rules):
        assert rules.trump_is_market("China has been very unfair on Tariffs. 100% starting Nov 1!")
        assert not rules.trump_is_market("Congratulations to the great people of Ohio!")
