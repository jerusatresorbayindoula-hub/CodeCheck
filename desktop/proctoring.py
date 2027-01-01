"""Moteur natif de surveillance discrete pour le Mode Salle d'Examen Verrouillee (PDF #20).

Fonctionne en 100 % Python pur (testable sans interface graphique) :
- Suit les pertes de focus fenetre, sorties plein ecran, et combinaisons Alt+Tab natives OS
  (sur Windows via `ctypes.windll.user32.GetForegroundWindow` + `GetAsyncKeyState`).
- Mesure la duree reelle passee hors de la fenetre d'examen (`duration_ms`).
- Transmet les evenements objectifs par lots vers `POST /api/desktop/submissions/{id}/exam-events`.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
import urllib.parse
from typing import Any, Callable

import httpx

logger = logging.getLogger("codecheck.desktop.proctoring")

VK_MENU = 0x12  # Touche Alt
VK_TAB = 0x09   # Touche Tab

_MAX_BATCH_EVENTS = 50
_MAX_PENDING_EVENTS = 50
_MAX_DURATION_MS = 3_600_000
_MAX_PASTED_CHARS = 200_000
_BLUR_DEDUP_WINDOW_SEC = 0.5


def _get_windows_foreground_info() -> tuple[int, str, bool]:
    """Retourne (hwnd, window_title, alt_tab_pressed) sous Windows, ou (0, '', False) ailleurs."""
    if sys.platform != "win32":
        return 0, "", False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = int(user32.GetForegroundWindow() or 0)
        title_buf = ctypes.create_unicode_buffer(256)
        if hwnd:
            user32.GetWindowTextW(hwnd, title_buf, 256)
        alt_pressed = bool(user32.GetAsyncKeyState(VK_MENU) & 0x8001)
        tab_pressed = bool(user32.GetAsyncKeyState(VK_TAB) & 0x8001)
        return hwnd, title_buf.value.strip(), (alt_pressed and tab_pressed)
    except Exception:
        return 0, "", False


class ExamProctoringSession:
    """Gestionnaire thread-safe de la session Salle d'Examen (detection Alt+Tab + focus + flush HTTP)."""

    def __init__(
        self,
        *,
        api_base_url: str,
        submission_id: str | None = None,
        auth_token: str | None = None,
        expected_window_title_substr: str = "CodeCheck",
        transport: Callable[[str, dict[str, Any], dict[str, str]], None] | None = None,
        poll_interval_sec: float = 0.10,
    ):
        self.api_base_url = api_base_url.rstrip("/")
        self.submission_id = submission_id
        self.auth_token = auth_token
        self.expected_title_substr = expected_window_title_substr.lower()
        self._transport = transport
        self._poll_interval = max(0.05, poll_interval_sec)

        self._lock = threading.Lock()
        self._flush_lock = threading.Lock()
        self._flush_worker_active = False
        self._active = False
        self._stop_event = threading.Event()
        self._watcher_thread: threading.Thread | None = None
        self._unfocused_since: float | None = None
        self._last_blur_ts: float = 0.0
        self._last_alt_tab_ts: float = 0.0
        self._pending_events: list[dict[str, Any]] = []

        self.blur_count = 0
        self.alt_tab_count = 0
        self.fullscreen_exit_count = 0
        self.large_paste_count = 0
        self.total_unfocused_ms = 0

    def configure(self, submission_id: str, auth_token: str) -> None:
        new_sub_id = (submission_id or "").strip()
        new_token = (auth_token or "").strip()
        should_flush_old = False
        with self._lock:
            old_sub_id = self.submission_id
            if old_sub_id and new_sub_id and old_sub_id != new_sub_id:
                should_flush_old = True

        if should_flush_old:
            self.flush()

        with self._lock:
            if self.submission_id and new_sub_id and self.submission_id != new_sub_id:
                self._pending_events.clear()
                self._unfocused_since = None
                self._last_blur_ts = 0.0
                self._last_alt_tab_ts = 0.0
                self.blur_count = 0
                self.alt_tab_count = 0
                self.fullscreen_exit_count = 0
                self.large_paste_count = 0
                self.total_unfocused_ms = 0
            self.submission_id = new_sub_id or None
            self.auth_token = new_token or None

    def start(self, *, start_os_watcher: bool = True) -> None:
        with self._lock:
            if self._active:
                return
            self._active = True
            self._stop_event.clear()
        self.record_event("exam_started", phase="general", detail="Mode Salle d'Examen activé")
        if start_os_watcher and sys.platform == "win32":
            self._watcher_thread = threading.Thread(
                target=self._watch_foreground_loop,
                name="cc-exam-watcher",
                daemon=True,
            )
            self._watcher_thread.start()

    def stop(self) -> None:
        with self._lock:
            was_active = self._active
            self._active = False
            self._stop_event.set()
        if was_active:
            self.record_event("exam_ended", phase="general", detail="Fin de session Salle d'Examen")
            self.flush()

    def is_active(self) -> bool:
        with self._lock:
            return self._active

    def record_event(
        self,
        event_type: str,
        *,
        phase: str = "challenge",
        duration_ms: int = 0,
        pasted_chars: int = 0,
        detail: str = "",
        source: str = "desktop_pywebview",
    ) -> dict[str, Any]:
        now = time.monotonic()
        computed_duration = min(_MAX_DURATION_MS, max(0, int(duration_ms)))
        clamped_pasted = min(_MAX_PASTED_CHARS, max(0, int(pasted_chars)))
        enqueue = True

        with self._lock:
            if event_type in {"window_blur", "visibility_hidden", "alt_tab"}:
                already_unfocused = self._unfocused_since is not None
                within_dedup = self._last_blur_ts > 0.0 and (now - self._last_blur_ts) < _BLUR_DEDUP_WINDOW_SEC
                if event_type == "alt_tab":
                    self.alt_tab_count += 1
                    if not already_unfocused:
                        self._unfocused_since = now
                        if not within_dedup:
                            self.blur_count += 1
                        self._last_blur_ts = now
                else:
                    if already_unfocused or within_dedup:
                        enqueue = False
                    else:
                        self._unfocused_since = now
                        self._last_blur_ts = now
                        self.blur_count += 1
            elif event_type == "focus_restored":
                if self._unfocused_since is not None:
                    elapsed_ms = min(_MAX_DURATION_MS, max(0, int((now - self._unfocused_since) * 1000)))
                    computed_duration = min(_MAX_DURATION_MS, max(computed_duration, elapsed_ms))
                    self.total_unfocused_ms += computed_duration
                    self._unfocused_since = None
                elif computed_duration > 0:
                    self.total_unfocused_ms += computed_duration
                else:
                    enqueue = False
            elif event_type == "fullscreen_exit":
                self.fullscreen_exit_count += 1
            elif event_type == "large_paste":
                self.large_paste_count += 1

            ev = {
                "event_type": event_type,
                "source": source,
                "phase": phase,
                "duration_ms": computed_duration,
                "pasted_chars": clamped_pasted,
                "detail": str(detail or "")[:200],
            }
            if enqueue:
                self._pending_events.append(ev)

        if enqueue and event_type in {"alt_tab", "fullscreen_exit", "large_paste", "focus_restored"}:
            self.flush_async()
        return ev

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "active": self._active,
                "submission_id": self.submission_id,
                "blur_count": self.blur_count,
                "alt_tab_count": self.alt_tab_count,
                "fullscreen_exit_count": self.fullscreen_exit_count,
                "large_paste_count": self.large_paste_count,
                "total_unfocused_ms": self.total_unfocused_ms,
                "pending_events": len(self._pending_events),
            }

    def flush_async(self) -> None:
        """Declenche un flush HTTP non bloquant en arriere-plan."""
        with self._lock:
            if self._flush_worker_active or not self._pending_events or not self.submission_id or not self.auth_token:
                return
            self._flush_worker_active = True

        def _worker() -> None:
            try:
                while True:
                    sent = self.flush()
                    if sent <= 0:
                        break
                    with self._lock:
                        if not self._pending_events:
                            break
            finally:
                with self._lock:
                    self._flush_worker_active = False

        threading.Thread(target=_worker, name="cc-exam-flush", daemon=True).start()

    def flush(self) -> int:
        with self._flush_lock:
            with self._lock:
                if not self._pending_events or not self.submission_id or not self.auth_token:
                    return 0
                batch = list(self._pending_events)
                self._pending_events.clear()
                sub_id = self.submission_id
                token = self.auth_token

            encoded_sub_id = urllib.parse.quote(sub_id, safe="")
            url = f"{self.api_base_url}/api/desktop/submissions/{encoded_sub_id}/exam-events"
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }

            total_sent = 0
            for offset in range(0, len(batch), _MAX_BATCH_EVENTS):
                chunk = batch[offset : offset + _MAX_BATCH_EVENTS]
                payload = {"events": chunk}
                try:
                    if self._transport is not None:
                        self._transport(url, payload, headers)
                    else:
                        resp = httpx.post(url, json=payload, headers=headers, timeout=4.0)
                        resp.raise_for_status()
                    total_sent += len(chunk)
                except httpx.HTTPStatusError as exc:
                    status_code = exc.response.status_code if exc.response is not None else 0
                    if status_code == 429 or status_code >= 500:
                        logger.debug("Echec flush telemetrie examen HTTP %s (re-queued) : %s", status_code, exc)
                        remaining = batch[offset:]
                        with self._lock:
                            if self.submission_id == sub_id:
                                self._pending_events = (remaining + self._pending_events)[-_MAX_PENDING_EVENTS:]
                        return total_sent
                    logger.warning(
                        "Lot telemetrie examen rejete HTTP %s (non re-enfile) : %s",
                        status_code,
                        exc,
                    )
                    if status_code in {401, 403, 404}:
                        return total_sent
                except Exception as exc:
                    logger.debug("Echec flush telemetrie examen (re-queued) : %s", exc)
                    remaining = batch[offset:]
                    with self._lock:
                        if self.submission_id == sub_id:
                            self._pending_events = (remaining + self._pending_events)[-_MAX_PENDING_EVENTS:]
                    return total_sent

            return total_sent

    def _watch_foreground_loop(self) -> None:
        was_outside = False
        while not self._stop_event.is_set():
            hwnd, title, alt_tab_keys = _get_windows_foreground_info()
            now = time.monotonic()

            if alt_tab_keys and (now - self._last_alt_tab_ts) > 1.5:
                self._last_alt_tab_ts = now
                self.record_event("alt_tab", detail="Raccourci système Alt+Tab détecté")

            if hwnd != 0 and title:
                is_exam_window = self.expected_title_substr in title.lower()
                if not is_exam_window and not was_outside:
                    was_outside = True
                    self.record_event("window_blur", detail="Focus déplacé hors fenêtre d'examen")
                elif is_exam_window and was_outside:
                    was_outside = False
                    self.record_event("focus_restored", detail="Retour sur la fenêtre d'examen")

            self._stop_event.wait(self._poll_interval)
