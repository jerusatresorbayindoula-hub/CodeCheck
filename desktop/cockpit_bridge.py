"""Pont Python <-> JavaScript (`window.pywebview.api`) pour l'Application Desktop CodeCheck.

Expose deux jeux de capacites natives OS :
1. Mode Salle d'Examen Verrouillee : plein ecran obligatoire, verrouillage fermeture, telemetrie Alt+Tab/focus.
2. Mode Cockpit Prof Local : detection Docker locale + 6 images, import dossiers hors-ligne securise,
   exports CSV/PDF directement enregistres sur le disque du prof en 1 clic.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import urllib.parse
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
    "env",
    "dist",
    "build",
    "target",
    ".dart_tool",
    "vendor",
    ".next",
    ".idea",
    ".vscode",
    "__MACOSX",
}
_SKIP_FILES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "cargo.lock",
    "composer.lock",
    "pubspec.lock",
    ".ds_store",
    "thumbs.db",
}
_ALLOWED_EXTS = {
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".jsx",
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
_MAX_FILES = 150
_MAX_FILE_BYTES = 1024 * 1024
_MAX_TOTAL_BYTES = 40 * 1024 * 1024


def _get_expected_sandbox_images() -> dict[str, str]:
    """Lit les tags d'images Docker sandbox depuis les memes variables d'environnement que backend/app/config.py."""
    return {
        "python": os.getenv(
            "SANDBOX_DOCKER_IMAGE",
            os.getenv("DOCKER_IMAGE", "codecheck-runner:latest"),
        ),
        "javascript": os.getenv("SANDBOX_DOCKER_IMAGE_NODE", "codecheck-runner-node:latest"),
        "java": os.getenv("SANDBOX_DOCKER_IMAGE_JAVA", "codecheck-runner-java:latest"),
        "php": os.getenv("SANDBOX_DOCKER_IMAGE_PHP", "codecheck-runner-php:latest"),
        "dart": os.getenv("SANDBOX_DOCKER_IMAGE_DART", "codecheck-runner-dart:latest"),
        "rust": os.getenv("SANDBOX_DOCKER_IMAGE_RUST", "codecheck-runner-rust:latest"),
    }


_EXPECTED_SANDBOX_IMAGES = _get_expected_sandbox_images()


def _sanitize_filename_segment(value: str | None, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip()).strip("._-")
    return cleaned[:80] or fallback


def collect_local_folder_safe(folder_path: str | Path) -> list[dict[str, Any]]:
    """Collecte de maniere securisee les fichiers source d'un dossier local (anti-symlink, multi-langages)."""
    root = Path(folder_path).resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Dossier introuvable : {folder_path}")

    captured: list[dict[str, Any]] = []
    total_bytes = 0
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current_dir = Path(dirpath)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in _SKIP_DIRS and not (current_dir / d).is_symlink()
        )
        for fname in sorted(filenames):
            if len(captured) >= _MAX_FILES:
                return captured
            if fname.lower() in _SKIP_FILES:
                continue
            path = current_dir / fname
            if path.is_symlink():
                continue
            if path.suffix.lower() not in _ALLOWED_EXTS:
                continue
            try:
                resolved = path.resolve(strict=True)
                if not resolved.is_relative_to(root):
                    continue
                if resolved.stat().st_size > _MAX_FILE_BYTES:
                    continue
                raw = resolved.read_bytes()
                if len(raw) > _MAX_FILE_BYTES or b"\x00" in raw[:1024]:
                    continue
                if total_bytes + len(raw) > _MAX_TOTAL_BYTES:
                    continue
                total_bytes += len(raw)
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
    expected_images = _get_expected_sandbox_images()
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
                "images": {k: {"image": v, "installed": False} for k, v in expected_images.items()},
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
                for k, v in expected_images.items()
            },
            "error": None,
        }
    except FileNotFoundError:
        return {
            "docker_available": False,
            "docker_version": None,
            "images": {k: {"image": v, "installed": False} for k, v in expected_images.items()},
            "error": "Docker CLI introuvable dans le PATH.",
        }
    except subprocess.TimeoutExpired:
        return {
            "docker_available": False,
            "docker_version": None,
            "images": {k: {"image": v, "installed": False} for k, v in expected_images.items()},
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
        is_fullscreen: bool = False,
    ):
        self.mode = mode
        self.api_base_url = api_base_url.rstrip("/")
        self.web_base_url = web_base_url.rstrip("/")
        self.proctoring = proctoring
        self._window: Any = None
        self._is_fullscreen = bool(is_fullscreen)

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
                if not self._is_fullscreen:
                    try:
                        self._window.toggle_fullscreen()
                        self._is_fullscreen = True
                    except Exception:
                        pass
                try:
                    self._window.on_top = True
                except Exception:
                    pass
                try:
                    self._window.set_title("CodeCheck — Salle d'Examen Verrouillée")
                except Exception:
                    pass
                self.proctoring.start()
            else:
                self.proctoring.stop()
                if self._is_fullscreen:
                    try:
                        self._window.toggle_fullscreen()
                        self._is_fullscreen = False
                    except Exception:
                        pass
                try:
                    self._window.on_top = False
                except Exception:
                    pass
                try:
                    self._window.set_title("CodeCheck — Cockpit Prof Local")
                except Exception:
                    pass
                if not target_path:
                    url = f"{self.web_base_url}/enseignant"
            self._window.load_url(url)
        elif self.mode != "exam":
            self.proctoring.stop()
        return {"ok": True, "mode": self.mode}

    # --- Mode Salle d'Examen Verrouillee ---
    def enter_exam_lock(self, submission_id: str, auth_token: str) -> dict[str, Any]:
        self.proctoring.configure(submission_id, auth_token)
        self.proctoring.start()
        self.proctoring.flush()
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
        try:
            res = httpx.get(
                f"{self.api_base_url}/api/analytics/class/export.csv",
                params=params,
                headers=headers,
                timeout=15.0,
            )
            res.raise_for_status()
        except httpx.HTTPError as exc:
            return {"ok": False, "saved": False, "error": f"Échec du téléchargement CSV : {exc}"}

        safe_aid = _sanitize_filename_segment(assignment_id, "classe")
        try:
            out_file = self._resolve_export_path(
                dest_path,
                default_name=f"codecheck_notes_{safe_aid}.csv",
                file_types=("Fichier CSV (*.csv)",),
            )
            if not out_file:
                return {"ok": False, "saved": False, "cancelled": True}
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(res.content)
            return {"ok": True, "saved": True, "path": str(out_file), "bytes": len(res.content)}
        except (OSError, ValueError) as exc:
            return {"ok": False, "saved": False, "error": f"Échec de sauvegarde CSV : {exc}"}

    def export_report_pdf_to_disk(
        self,
        auth_token: str,
        submission_id: str,
        dest_path: str | None = None,
    ) -> dict[str, Any]:
        """Telecharge le rapport individuel PDF signe et l'enregistre directement sur disque."""
        encoded_sub_id = urllib.parse.quote(str(submission_id or "").strip(), safe="")
        headers = {"Authorization": f"Bearer {auth_token}"}
        try:
            res = httpx.get(
                f"{self.api_base_url}/api/submissions/{encoded_sub_id}/report/pdf",
                headers=headers,
                timeout=15.0,
            )
            res.raise_for_status()
        except httpx.HTTPError as exc:
            return {"ok": False, "saved": False, "error": f"Échec du téléchargement PDF : {exc}"}

        safe_sid = _sanitize_filename_segment(str(submission_id or "")[:16], "rapport")[:8] or "rapport"
        try:
            out_file = self._resolve_export_path(
                dest_path,
                default_name=f"codecheck_rapport_{safe_sid}.pdf",
                file_types=("Document PDF (*.pdf)",),
            )
            if not out_file:
                return {"ok": False, "saved": False, "cancelled": True}
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(res.content)
            return {"ok": True, "saved": True, "path": str(out_file), "bytes": len(res.content)}
        except (OSError, ValueError) as exc:
            return {"ok": False, "saved": False, "error": f"Échec de sauvegarde PDF : {exc}"}

    def _resolve_export_path(
        self,
        dest_path: str | None,
        *,
        default_name: str,
        file_types: tuple[str, ...],
    ) -> Path | None:
        # Securite A37 : ignore tout `dest_path` non fiable issu de JS.
        _ = dest_path
        safe_name = Path(re.sub(r"[^A-Za-z0-9._-]+", "_", default_name)).name
        if not safe_name or safe_name in {".", ".."}:
            safe_name = "codecheck_export.dat"

        if self._window is not None:
            try:
                import webview

                picked = self._window.create_file_dialog(
                    webview.SAVE_DIALOG,
                    save_filename=safe_name,
                    file_types=file_types,
                )
                if not picked:
                    return None
                return Path(picked[0] if isinstance(picked, (list, tuple)) else str(picked))
            except Exception:
                pass

        downloads_dir = (Path.home() / "Downloads").resolve()
        target_path = (downloads_dir / safe_name).resolve()
        if not target_path.is_relative_to(downloads_dir):
            raise ValueError("Chemin d'export hors du dossier Téléchargements.")
        return target_path
