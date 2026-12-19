"""极简 JSON 文件 TTL 缓存（仅标准库）。

缓存文件默认位于 ``~/.cache/weather-cli/cache.json``，
可通过环境变量 ``WEATHER_CLI_CACHE_FILE`` 覆盖路径。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any


def default_cache_path() -> Path:
    env_path = os.environ.get("WEATHER_CLI_CACHE_FILE")
    if env_path:
        return Path(env_path)
    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg_cache) if xdg_cache else Path.home() / ".cache"
    return base / "weather-cli" / "cache.json"


class Cache:
    """带过期时间的键值缓存，整体序列化为单个 JSON 文件。"""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else default_cache_path()
        self._data: dict[str, dict[str, Any]] = self._load()

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            # 缓存文件损坏或不可读时直接忽略，重新开始
            return {}

    def get(self, key: str, ttl: int | float | None) -> Any | None:
        """读取缓存；ttl 为空或 <=0 时不使用缓存。过期条目会被惰性删除。"""
        if not ttl or ttl <= 0:
            return None

        entry = self._data.get(key)
        if not isinstance(entry, dict):
            return None

        if float(entry.get("expires_at", 0)) < time.time():
            self._data.pop(key, None)
            return None

        return entry.get("value")

    def set(self, key: str, value: Any, ttl: int | float | None) -> None:
        """写入缓存并立即落盘；ttl 为空或 <=0 时跳过。"""
        if not ttl or ttl <= 0:
            return

        self._data[key] = {
            "expires_at": time.time() + float(ttl),
            "value": value,
        }
        self._flush()

    def clear(self) -> None:
        """清空全部缓存并删除缓存文件。"""
        self._data = {}
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass

    def _flush(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            with open(temporary, "w", encoding="utf-8") as handle:
                json.dump(self._data, handle, ensure_ascii=False)
            os.replace(temporary, self.path)
        except OSError:
            # 缓存写入失败不应影响正常查询
            pass
