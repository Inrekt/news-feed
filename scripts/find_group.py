"""Печатает GROUP_ID групп, в которых состоит бот — это значение для секрета GitHub GROUP_ID.

Перед запуском: бот добавлен в группу админом и в группе написано хотя бы одно сообщение.
Остановите другой опрос этого бота (смену в Actions, локальный запуск): два getUpdates
сразу Telegram отклонит конфликтом (409).
"""

import os
import sys

import httpx

GROUP_TYPES = {"group", "supergroup"}


def read_token() -> str:
    return os.environ.get("BOT_TOKEN") or input("Токен бота от @BotFather: ").strip()


def fetch_updates(token: str) -> list[dict]:
    try:
        resp = httpx.get(
            f"https://api.telegram.org/bot{token}/getUpdates",
            params={"allowed_updates": '["my_chat_member","message"]'},
            timeout=20,
        )
        data = resp.json()
    except httpx.HTTPError as exc:
        # Только имя исключения: текст ошибки может содержать URL с токеном.
        print(f"Не удалось связаться с Telegram: {type(exc).__name__}")
        sys.exit(1)
    except ValueError:
        print("Telegram вернул не JSON — проверьте токен и соединение.")
        sys.exit(1)
    if not data.get("ok"):
        print(f"Telegram ответил ошибкой: {data.get('description', 'без описания')}")
        sys.exit(1)
    return data.get("result", [])


def collect_groups(updates: list[dict]) -> dict[int, dict]:
    """Группы из my_chat_member и message, без дублей по id."""
    groups: dict[int, dict] = {}
    for update in updates:
        for kind in ("my_chat_member", "message"):
            chat = (update.get(kind) or {}).get("chat") or {}
            if chat.get("type") in GROUP_TYPES:
                groups.setdefault(chat["id"], chat)
    return groups


def main() -> None:
    token = read_token()
    groups = collect_groups(fetch_updates(token))
    if not groups:
        print(
            "Бот пока не видит ни одной группы. Добавьте бота в группу админом, "
            "напишите в группе любое сообщение и запустите снова."
        )
        sys.exit(1)
    for chat in groups.values():
        title = chat.get("title", "без названия")
        topics = (
            "(темы включены)"
            if chat.get("is_forum")
            else "(ТЕМЫ НЕ ВКЛЮЧЕНЫ — включите в настройках группы)"
        )
        print(f"{title}: GROUP_ID = {chat['id']} {topics}")


if __name__ == "__main__":
    main()
