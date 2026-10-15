"""Логи. Логи Actions публичные, поэтому токены и строка сессии вычищаются из каждой записи."""

import logging
import os
from typing import Iterable

MIN_SECRET_LEN = 6
QUIET_LOGGERS = ("httpx", "httpcore", "telethon", "asyncio")


class RedactFilter(logging.Filter):
    def __init__(self, secrets: Iterable[str | None]):
        super().__init__()
        self._secrets = tuple(s for s in secrets if s and len(s) >= MIN_SECRET_LEN)

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._secrets:
            return True
        message = record.getMessage()
        redacted = self._redact(message)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        if record.exc_info:
            # Трассировка ошибки httpx может содержать адрес с токеном бота.
            record.exc_text = self._redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True

    def _redact(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text


def setup_logging(level: int = logging.INFO) -> None:
    secrets = [os.environ.get(name) for name in ("BOT_TOKEN", "TG_SESSION", "TG_API_HASH", "GROUP_ID")]
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S"))
    handler.addFilter(RedactFilter(secrets))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
