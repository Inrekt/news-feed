"""Тонкая обёртка над Bot API. Токен никогда не попадает в текст ошибок."""

from typing import Any

import httpx

from newsfeed.rules import Rules

API_ROOT = "https://api.telegram.org"


class BotApiError(Exception):
    def __init__(self, method: str, code: int, description: str, retry_after: int | None = None):
        super().__init__(f"{method}: {code} {description}")
        self.code = code
        self.description = description
        self.retry_after = retry_after


class TopicsError(Exception):
    pass


async def bot_call(http: httpx.AsyncClient, token: str, method: str, payload: dict[str, Any]) -> Any:
    response = await http.post(f"{API_ROOT}/bot{token}/{method}", json=payload)
    try:
        body = response.json()
    except ValueError:
        raise BotApiError(method, response.status_code, "ответ не JSON") from None
    if body.get("ok"):
        return body.get("result")
    params = body.get("parameters") or {}
    raise BotApiError(method, int(body.get("error_code", response.status_code)),
                      str(body.get("description", "")), params.get("retry_after"))


async def create_topic(http: httpx.AsyncClient, token: str, chat_id: str, rules: Rules, key: str) -> int:
    spec = rules.topics[key]
    result = await bot_call(http, token, "createForumTopic",
                            {"chat_id": chat_id, "name": spec.title, "icon_color": spec.icon_color})
    return int(result["message_thread_id"])


async def ensure_topics(http: httpx.AsyncClient, token: str, chat_id: str, rules: Rules,
                        existing: dict[str, int]) -> dict[str, int]:
    """Создаёт недостающие ветки. Возвращает новую карту «ключ ветки → id»."""
    chat = await bot_call(http, token, "getChat", {"chat_id": chat_id})
    if not chat.get("is_forum"):
        raise TopicsError("В группе не включены «Темы»: настройки группы → Темы → включить.")
    topics = dict(existing)
    for key in rules.topics:
        if key not in topics:
            try:
                topics[key] = await create_topic(http, token, chat_id, rules, key)
            except BotApiError as exc:
                raise TopicsError(f"Не удалось создать ветку «{rules.topics[key].title}»: {exc.description}. "
                                  "Боту нужны права админа с управлением темами.") from exc
    return topics
