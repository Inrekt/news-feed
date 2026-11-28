"""Часовая подборка статей: вместо сотни отдельных сообщений — одно-два со списком заголовков."""

from datetime import datetime, tzinfo

MAX_MESSAGE_CHARS = 3800  # лимит Telegram 4096, запас на заголовок подборки


class ArticleDigest:
    def __init__(self) -> None:
        self._lines: list[str] = []

    def add(self, line_html: str) -> None:
        self._lines.append(line_html)

    def __len__(self) -> int:
        return len(self._lines)

    def flush(self, now: datetime, tz: tzinfo) -> list[str]:
        """Готовые сообщения; буфер после этого пуст."""
        lines, self._lines = self._lines, []
        if not lines:
            return []
        header = f"📰 <b>Статьи</b> · до {now.astimezone(tz):%H:%M}"
        messages, current = [], header
        for line in lines:
            if len(current) + 1 + len(line) > MAX_MESSAGE_CHARS:
                messages.append(current)
                current = header
            current = f"{current}\n{line}"
        messages.append(current)
        return messages
