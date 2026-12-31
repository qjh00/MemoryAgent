from __future__ import annotations

import json
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import TextIO

from fastapi import Request

SAFE_REQUEST_ID_PREFIX = "req_"


def new_request_id() -> str:
    return f"{SAFE_REQUEST_ID_PREFIX}{uuid.uuid4().hex}"


def is_valid_request_id(value: str | None) -> bool:
    if not value or len(value) > 64 or not value.startswith(SAFE_REQUEST_ID_PREFIX):
        return False
    suffix = value[len(SAFE_REQUEST_ID_PREFIX) :]
    return 8 <= len(suffix) <= 60 and all(
        char.isascii() and (char.isalnum() or char in {"_", "-"}) for char in suffix
    )


class JsonAccessLogger:
    """只输出固定白名单字段；不记录 query、Header、正文或异常消息。"""

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream or sys.stdout
        self._lock = threading.Lock()

    def write(self, record: dict[str, object]) -> None:
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._stream.write(line + "\n")
            self._stream.flush()

    def log_request(
        self,
        *,
        request_id: str,
        method: str,
        route_path: str,
        status_code: int,
        duration_ms: float,
        error_type: str | None = None,
    ) -> None:
        record: dict[str, object] = {
            "event": "http_request",
            "request_id": request_id,
            "method": method,
            "path": route_path,
            "status_code": status_code,
            "duration_ms": round(duration_ms, 2),
        }
        if error_type is not None:
            record["error_type"] = error_type
        self.write(record)


def route_path_for_logging(request: Request) -> str:
    # 优先使用路由模板，避免把动态 ID、未知路径片段或潜在令牌写入日志。
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    return path if isinstance(path, str) else "unmatched"


# --- T24: periodic log file cleanup ---

_LOG_FILENAME_PATTERN = "*.log"
_LOG_MIN_SIZE_BYTES = 0  # only delete files larger than this

__all__ = [
    "retrieve_old_log_files",
    "LOG_FILENAME_PATTERN",
]


def retrieve_old_log_files(
    log_dir: str | Path,
    retention_days: int,
    *,
    now: float | None = None,
) -> list[Path]:
    """Return Paths of .log files whose mtime is older than retention_days.

    Skips: non-regular files (dirs/symlinks), files smaller than _LOG_MIN_SIZE_BYTES,
    and files whose stat() fails. Returns empty list if log_dir doesn't exist.
    """
    dir_path = Path(log_dir)
    if not dir_path.is_dir():
        return []
    cutoff = (now if now is not None else time.time()) - retention_days * 86400
    results: list[Path] = []
    for path in dir_path.glob(_LOG_FILENAME_PATTERN):
        if not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size <= _LOG_MIN_SIZE_BYTES:
            continue
        if stat.st_mtime < cutoff:
            results.append(path)
    return results
