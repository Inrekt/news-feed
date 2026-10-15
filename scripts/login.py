"""Вход отдельного аккаунта Telegram. Печатает строку сессии для секрета GitHub TG_SESSION. С флагом --local сохраняет отдельную сессию в local.session для пробного запуска на маке (не конфликтует с Actions)."""

import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path

from telethon import TelegramClient
from telethon.sessions import StringSession

ROOT = Path(__file__).resolve().parent.parent
LOCAL_SESSION_NAME = str(ROOT / "local")


def read_api_credentials() -> tuple[int, str]:
    """TG_API_ID и TG_API_HASH из окружения, а если их нет — спрашиваем в терминале."""
    raw_id = os.environ.get("TG_API_ID") or input("TG_API_ID (с my.telegram.org): ")
    api_hash = os.environ.get("TG_API_HASH") or input("TG_API_HASH (с my.telegram.org): ")
    try:
        api_id = int(raw_id.strip())
    except ValueError:
        sys.exit("TG_API_ID должен быть числом")
    return api_id, api_hash.strip()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Вход отдельного аккаунта Telegram")
    parser.add_argument(
        "--local",
        action="store_true",
        help="сохранить сессию в local.session вместо печати строки для TG_SESSION",
    )
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    api_id, api_hash = read_api_credentials()
    session = LOCAL_SESSION_NAME if args.local else StringSession()
    client = TelegramClient(
        session,
        api_id,
        api_hash,
        device_model="news-feed",
        system_version="Linux",
        app_version="1.0",
    )
    await client.start(
        phone=lambda: input("Номер телефона ОТДЕЛЬНОГО аккаунта (+7...): "),
        password=lambda: getpass.getpass("Пароль 2FA, если есть: "),
        code_callback=lambda: input("Код из Telegram: "),
    )
    try:
        me = await client.get_me()
        username = f"@{me.username}" if me.username else "без @username"
        print(f"Вошли как: {me.first_name or ''} ({username})")
        if args.local:
            print(f"Сессия сохранена: {LOCAL_SESSION_NAME}.session — Actions её не трогает.")
        else:
            print("Это полный доступ к аккаунту — вставьте в секрет TG_SESSION и никому не показывайте.")
            print(client.session.save())
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
