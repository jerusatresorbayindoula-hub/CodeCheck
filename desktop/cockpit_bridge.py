"""Pont Python <-> JavaScript (`window.pywebview.api`) pour l'Application Desktop CodeCheck.

Expose deux jeux de capacites natives OS :
1. Mode Salle d'Examen Verrouillee : plein ecran obligatoire, verrouillage fermeture, telemetrie Alt+Tab/focus.
2. Mode Cockpit Prof Local : detection Docker locale + 6 images, import dossiers hors-ligne securise,
   exports CSV/PDF directement enregistres sur le disque du prof en 1 clic.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Any

import httpx

from desktop.proctoring import ExamProctoringSession

logger = logging.getLogger("codecheck.desktop.bridge")

_SKIP_DIRS = {
    ".git",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    "target",
    ".dart_tool",
    "vendor",
}
_ALLOWED_EXTS = {
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".java",
    ".php",
    ".dart",
    ".rs",
    ".json",
    ".txt",
    ".md",
    ".yml",
    ".yaml",
    ".toml",
}
_MAX_FILES = 50
_MAX_FILE_BYTES = 256 * 1024

_EXPECTED_SANDBOX_IMAGES = {
    "python": "codecheck-runner:latest",
    "javascript": "codecheck-runner-node:latest",
    "java": "codecheck-runner-java:latest",
    "php": "codecheck-runner-php:latest",
    "dart": "codecheck-runner-dart:latest",
    "rust": "codecheck-runner-rust:latest",
}


def collect_local_folder_safe(folder_path: str | Path) -> list[dict[str, Any]]:
    """Collecte de maniere securisee les fichiers source d'un dossier local (anti-symlink, multi-langages)."""
    root = Path(folder_path).resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Dossier introuvable : {folder_path}")

    captured: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*")):
        if len(captured) >= _MAX_FILES:
            break
        rel_parts = path.relative_to(root).parts
        if any(p in _SKIP_DIRS for p in rel_parts):
            continue
        if path.is_symlink() or any(parent.is_symlink() for parent in path.parents if parent != root and root in parent.parents):
            continue
        if not path.is_file():
            continue
        if path.suffix.lower() not in _ALLOWED_EXTS:
            continue
        try:
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(root):
                continue
            raw = resolved.read_bytes()
            if len(raw) > _MAX_FILE_BYTES or b"\x00" in raw[:1024]:
                continue
            content = raw.decode("utf-8", errors="replace")
            captured.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "content": content,
                    "lines": len(content.splitlines()),
                }
            )
        except OSError:
            continue
    return captured


def detect_local_docker_status() -> dict[str, Any]:
    """Sonde Docker localement pour le Cockpit Prof (version + presence des 6 images sandbox)."""
    try:
        info = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if info.returncode != 0:
            return {
                "docker_available": False,
                "docker_version": None,
                "images": {k: {"image": v, "installed": False} for k, v in _EXPECTED_SANDBOX_IMAGES.items()},
                "error": (info.stderr or "Docker Desktop n'est pas démarré.").strip()[:200],
            }
        imgs = subprocess.run(
            ["docker", "images", "--format", "{{.Repository}}:{{.Tag}}"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        installed = {ln.strip() for ln in (imgs.stdout or "").splitlines() if ln.strip()}
        return {
            "docker_available": True,
            "docker_version": info.stdout.strip() or "ok",
            "images": {
                k: {"image": v, "installed": v in installed}
                for k, v in _EXPECTED_SANDBOX_IMAGES.items()
            },
            "error": None,
        }
    except FileNotFoundError:
        return {
            "docker_available": False,
            "docker_version": None,
            "images": {k: {"image": v, "installed": False} for k, v in _EXPECTED_SANDBOX_IMAGES.items()},
            "error": "Docker CLI introuvable dans le PATH.",
        }
    except subprocess.TimeoutExpired:
        return {
            "docker_available": False,
            "docker_version": None,
            "images": {k: {"image": v, "installed": False} for k, v in _EXPECTED_SANDBOX_IMAGES.items()},
            "error": "Timeout lors de la sonde Docker.",
        }


class DesktopJSBridge:
    """API exposee dans `window.pywebview.api` pour le frontend React embarque."""

    def __init__(
        self,
        *,
        mode: str,
        api_base_url: str,
        web_base_url: str,
        proctoring: ExamProctoringSession,
    ):
        self.mode = mode
        self.api_base_url = api_base_url.rstrip("/")
        self.web_base_url = web_base_url.rstrip("/")
        self.proctoring = proctoring
        self._window: Any = None

    def bind_window(self, window: Any) -> None:
        self._window = window

    def get_desktop_info(self) -> dict[str, Any]:
        return {
            "is_desktop": True,
            "mode": self.mode,
            "api_url": self.api_base_url,
            "web_url": self.web_base_url,
            "proctoring": self.proctoring.get_snapshot(),
        }

    # --- Navigation Launcher -> Mode Exam ou Cockpit ---
    def launch_mode(self, mode: str, target_path: str = "") -> dict[str, Any]:
        self.mode = "exam" if mode == "exam" else "cockpit"
        if self._window is not None:
            url = f"{self.web_base_url}/{target_path.lstrip('/')}" if target_path else self.web_base_url
            if self.mode == "exam":
                try:
                    self._window.toggle_fullscreen()
                except Exception:
                    pass
                self.proctoring.start()
            elif not target_path:
                url = f"{self.web_base_url}/enseignant"
            self._window.load_url(url)
        return {"ok": True, "mode": self.mode}

    # --- Mode Salle d'Examen Verrouillee ---
    def enter_exam_lock(self, submission_id: str, auth_token: str) -> dict[str, Any]:
        self.proctoring.configure(submission_id, auth_token)
        self.proctoring.start()
        return self.proctoring.get_snapshot()

    def exit_exam_lock(self) -> dict[str, Any]:
        self.proctoring.stop()
        return self.proctoring.get_snapshot()

    def report_exam_event(
        self,
        event_type: str,
        phase: str = "challenge",
        pasted_chars: int = 0,
        detail: str = "",
    ) -> dict[str, Any]:
        ev = self.proctoring.record_event(
            event_type,
            phase=phase,
            pasted_chars=pasted_chars,
            detail=detail,
            source="desktop_pywebview",
        )
        return {"recorded": True, "event": ev, "snapshot": self.proctoring.get_snapshot()}

    # --- Mode Cockpit Prof Local ---
    def detect_local_docker(self) -> dict[str, Any]:
        return detect_local_docker_status()

    def pick_local_folder_files(self) -> dict[str, Any]:
        """Ouvre le selecteur natif OS de dossier pour importer un projet hors-ligne sans navigateur."""
        if self._window is None:
            return {"cancelled": True, "files": []}
        try:
            import webview

            selected = self._window.create_file_dialog(webview.FOLDER_DIALOG)
            if not selected:
                return {"cancelled": True, "files": []}
            folder = selected[0] if isinstance(selected, (list, tuple)) else str(selected)
            files = collect_local_folder_safe(folder)
            return {"cancelled": False, "folder": folder, "files": files, "count": len(files)}
        except Exception as exc:
            return {"cancelled": False, "error": str(exc), "files": []}

    def export_class_csv_to_disk(
        self,
        auth_token: str,
        assignment_id: str | None = None,
        dest_path: str | None = None,
    ) -> dict[str, Any]:
        """Telecharge l'export CSV de la classe et l'enregistre directement sur le disque du prof."""
        params = {"assignment_id": assignment_id} if assignment_id else {}
        headers = {"Authorization": f"Bearer {auth_token}"}
        res = httpx.get(
            f"{self.api_base_url}/api/analytics/class/export.csv",
            params=params,
            headers=headers,
            timeout=15.0,
        )
        res.raise_for_status()
        out_file = self._resolve_export_path(
            dest_path,
            default_name=f"codecheck_notes_{assignment_id or 'classe'}.csv",
            file_types=("Fichier CSV (*.csv)",),
        )
        if not out_file:
            return {"saved": False, "cancelled": True}
        out_file.write_bytes(res.content)
        return {"saved": True, "path": str(out_file), "bytes": len(res.content)}

    def export_report_pdf_to_disk(
        self,
        auth_token: str,
        submission_id: str,
        dest_path: str | None = None,
    ) -> dict[str, Any]:
        """Telecharge le rapport individuel PDF signe et l'enregistre directement sur disque."""
        headers = {"Authorization": f"Bearer {auth_token}"}
        res = httpx.get(
            f"{self.api_base_url}/api/submissions/{submission_id}/report/pdf",
            headers=headers,
            timeout=15.0,
        )
        res.raise_for_status()
        out_file = self._resolve_export_path(
            dest_path,
            default_name=f"codecheck_rapport_{submission_id[:8]}.pdf",
            file_types=("Document PDF (*.pdf)",),
        )
        if not out_file:
            return {"saved": False, "cancelled": True}
        out_file.write_bytes(res.content)
        return {"saved": True, "path": str(out_file), "bytes": len(res.content)}

    def _resolve_export_path(
        self,
        dest_path: str | None,
        *,
        default_name: str,
        file_types: tuple[str, ...],
    ) -> Path | None:
        if dest_path:
            return Path(dest_path)
        if self._window is not None:
            try:
                import webview

                picked = self._window.create_file_dialog(
                    webview.SAVE_DIALOG,
                    save_filename=default_name,
                    file_types=file_types,
                )
                if not picked:
                    return None
                return Path(picked[0] if isinstance(picked, (list, tuple)) else str(picked))
            except Exception:
                pass
        return Path.home() / "Downloads" / default_name
