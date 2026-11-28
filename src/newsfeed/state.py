"""Состояние между сменами: state/state.json, в Actions — ветка `state` (один перезаписываемый коммит)."""

import asyncio
import json
import logging
import os
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

PUSH_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "push-state.sh"
PUSH_TIMEOUT_SECONDS = 120


class StateStore:
    def __init__(self, directory: Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "state.json"
        self._data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            # Битый файл не должен останавливать ленту: начинаем с чистого листа и говорим об этом.
            log.error("state.json не прочитан (%s) — начинаю с пустого состояния", type(exc).__name__)
            return {}

    def get(self, section: str, key: str | None = None, default: Any = None) -> Any:
        value = self._data.get(section)
        if key is not None:
            value = value.get(key) if isinstance(value, dict) else None
        return deepcopy(value) if value is not None else default

    def set(self, section: str, key: str, value: Any) -> None:
        bucket = self._data.setdefault(section, {})
        bucket[key] = deepcopy(value)

    def set_section(self, section: str, value: Any) -> None:
        self._data[section] = deepcopy(value)

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self.path)

    def heartbeat(self, now: datetime) -> None:
        (self.directory / "heartbeat.json").write_text(json.dumps({"heartbeat": now.isoformat()}), encoding="utf-8")

    async def push(self) -> None:
        """В Actions отправляет state/ в ветку state. Локально ничего не делает."""
        if os.environ.get("STATE_GIT") != "1" or not PUSH_SCRIPT.exists():
            return
        proc = await asyncio.create_subprocess_exec(
            "bash", str(PUSH_SCRIPT), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), PUSH_TIMEOUT_SECONDS)
        except (TimeoutError, asyncio.CancelledError) as exc:
            proc.kill()
            await proc.wait()
            if isinstance(exc, asyncio.CancelledError):
                raise
            log.error("push-state.sh не уложился в %dс", PUSH_TIMEOUT_SECONDS)
            return
        if proc.returncode != 0:
            tail = out.decode("utf-8", errors="replace")[-500:]
            log.error("push-state.sh завершился с кодом %s: %s", proc.returncode, tail)
