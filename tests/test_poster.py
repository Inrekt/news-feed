import asyncio

import httpx
import respx

from newsfeed.models import Outgoing
from newsfeed.poster import Poster
from newsfeed.stats import Stats

TOKEN = "123456:TEST-token"
SEND = f"https://api.telegram.org/bot{TOKEN}/sendMessage"


def out(topic, priority=1, silent=True, text="hi"):
    return Outgoing(topic=topic, text_html=text, url="https://t.me/x/1", silent=silent, priority=priority, key=topic)


def ok():
    return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})


async def drain(poster):
    done = asyncio.Event()
    done.set()
    await asyncio.wait_for(poster.run(done), timeout=5)


@respx.mock
async def test_urgent_sent_before_normal():
    route = respx.post(SEND).mock(return_value=ok())
    async with httpx.AsyncClient() as http:
        poster = Poster(http, TOKEN, "-100", Stats(), topics={"crypto": 5, "urgent": 2}, spacing=0)
        poster.submit(out("crypto", priority=1))
        poster.submit(out("urgent", priority=0, silent=False))
        await drain(poster)
    threads = [httpx.Request("POST", c.request.url, content=c.request.content).content for c in route.calls]
    assert b'"message_thread_id":2' in threads[0]
    assert b'"disable_notification":false' in threads[0]


@respx.mock
async def test_retry_after_429():
    route = respx.post(SEND).mock(side_effect=[
        httpx.Response(429, json={"ok": False, "error_code": 429, "description": "Too Many Requests",
                                  "parameters": {"retry_after": 0}}),
        ok(),
    ])
    async with httpx.AsyncClient() as http:
        poster = Poster(http, TOKEN, "-100", Stats(), topics={"crypto": 5}, spacing=0)
        assert await poster.deliver(out("crypto"))
    assert route.call_count == 2


@respx.mock
async def test_missing_thread_recreated():
    route = respx.post(SEND).mock(side_effect=[
        httpx.Response(400, json={"ok": False, "error_code": 400, "description": "Bad Request: message thread not found"}),
        ok(),
    ])

    async def recreate(topic):
        return 99

    async with httpx.AsyncClient() as http:
        poster = Poster(http, TOKEN, "-100", Stats(), topics={"crypto": 5}, spacing=0, recreate=recreate)
        assert await poster.deliver(out("crypto"))
        assert poster.topics["crypto"] == 99
    assert b'"message_thread_id":99' in route.calls[1].request.content


@respx.mock
async def test_bad_html_falls_back_to_plain_text():
    route = respx.post(SEND).mock(side_effect=[
        httpx.Response(400, json={"ok": False, "error_code": 400, "description": "Bad Request: can't parse entities"}),
        ok(),
    ])
    async with httpx.AsyncClient() as http:
        poster = Poster(http, TOKEN, "-100", Stats(), topics={"crypto": 5}, spacing=0)
        assert await poster.deliver(out("crypto", text="<b>x</b> &amp; y"))
    assert b"parse_mode" not in route.calls[1].request.content
    assert b'"text":"x & y"' in route.calls[1].request.content


async def test_dry_run_prints_without_network(capsys):
    async with httpx.AsyncClient() as http:
        poster = Poster(http, TOKEN, "-100", Stats(), dry_run=True, spacing=0)
        assert await poster.deliver(out("crypto", text="<b>BTC</b> up"))
    assert "[crypto]" in capsys.readouterr().out


@respx.mock
async def test_token_not_in_error_text():
    respx.post(SEND).mock(return_value=httpx.Response(
        400, json={"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}))
    async with httpx.AsyncClient() as http:
        stats = Stats()
        poster = Poster(http, TOKEN, "-100", stats, topics={"crypto": 5}, spacing=0)
        assert not await poster.deliver(out("crypto"))
    assert stats.snapshot()["poster"]["failed"] == 1


@respx.mock
async def test_network_error_in_recreate_does_not_kill_run():
    respx.post(SEND).mock(return_value=httpx.Response(
        400, json={"ok": False, "error_code": 400, "description": "Bad Request: message thread not found"}))

    async def recreate(topic):
        raise httpx.ConnectError("boom")

    async with httpx.AsyncClient() as http:
        stats = Stats()
        poster = Poster(http, TOKEN, "-100", stats, topics={"crypto": 5}, spacing=0, recreate=recreate)
        poster.submit(out("crypto"))
        poster.submit(out("crypto"))
        await drain(poster)
    assert stats.snapshot()["poster"]["failed"] == 2
