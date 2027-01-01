from __future__ import annotations

import json
import logging
import re
import threading
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any


correlation_id_var: ContextVar[str] = ContextVar("correlation_id", default="-")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": correlation_id_var.get(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> None:
    root = logging.getLogger()
    root.handlers.clear()
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root.addHandler(handler)
    root.setLevel(logging.INFO)


class CorrelationIdMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        raw = b""
        for key, value in scope.get("headers", []):
            if key.lower() == b"x-correlation-id":
                raw = value
                break
        cleaned = re.sub(r"[^A-Za-z0-9._-]", "-", raw.decode("ascii", errors="ignore"))[:64]
        correlation_id = cleaned or uuid.uuid4().hex
        token = correlation_id_var.set(correlation_id)

        async def send_with_header(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((b"x-correlation-id", correlation_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_header)
        finally:
            correlation_id_var.reset(token)


_METRICS_LOCK = threading.Lock()
_METRICS: dict[str, Any] = {
    "requests_total": 0,
    "errors_total": 0,
    "duration_ms_total": 0,
    "status_counts": {},
}


class MetricsMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status_code = 500

        async def send_with_status(message):
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, send_with_status)
        finally:
            duration_ms = int((time.perf_counter() - started) * 1000)
            with _METRICS_LOCK:
                _METRICS["requests_total"] += 1
                _METRICS["duration_ms_total"] += duration_ms
                if status_code >= 500:
                    _METRICS["errors_total"] += 1
                status_key = str(status_code)
                counts = _METRICS["status_counts"]
                counts[status_key] = int(counts.get(status_key, 0)) + 1


def get_metrics() -> dict[str, Any]:
    with _METRICS_LOCK:
        requests = int(_METRICS["requests_total"])
        duration = int(_METRICS["duration_ms_total"])
        return {
            "requests_total": requests,
            "errors_total": int(_METRICS["errors_total"]),
            "duration_ms_total": duration,
            "average_duration_ms": round(duration / requests, 2) if requests else 0.0,
            "status_counts": dict(_METRICS["status_counts"]),
        }
