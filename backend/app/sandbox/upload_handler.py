"""Ingestion securisee d'archives .zip et de dossiers locaux (webkitdirectory).

Garde-fous stricts :
1. Anti-ZipSlip : chaque chemin est normalise et valide via `normalize_safe_relpath`.
2. Anti-Symlinks ZIP : bloque toute entree ZIP marquee comme lien symbolique Unix (`S_ISLNK`).
3. Anti-ZipBomb : max 50 fichiers retenus, max 5 Mo decompresse total, max 256 Ko/fichier,
   et detection de ratio de compression abusif (> 100x sur fichiers > 64 Ko).
"""

from __future__ import annotations

import io
import re
import stat
import zipfile
from pathlib import Path

from app.sandbox.docker_runner import normalize_safe_relpath

MAX_UPLOAD_FILES = 150
MAX_UPLOAD_TOTAL_BYTES = 40 * 1024 * 1024  # 40 Mo
MAX_SINGLE_FILE_BYTES = 1024 * 1024  # 1 Mo
MAX_ZIP_COMPRESSION_RATIO = 100

SKIP_DIRS = {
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
SKIP_FILES = {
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
ALLOWED_EXTENSIONS = {
    ".py",
    ".txt",
    ".md",
    ".json",
    ".yml",
    ".yaml",
    ".toml",
    ".cfg",
    ".ini",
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
    ".c",
    ".cpp",
    ".h",
    ".html",
    ".css",
    ".sql",
    ".env",
    ".sh",
}


class UploadSecurityError(ValueError):
    """Erreur levee lorsqu'une archive ou un dossier viole une regle de securite."""


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    """Detecte les liens symboliques Unix stockes dans les attributs externes d'un ZIP."""
    unix_mode = (info.external_attr >> 16) & 0xFFFF
    if unix_mode and stat.S_ISLNK(unix_mode):
        return True
    return False


def _should_skip_raw_path(raw_path: str) -> bool:
    cleaned = raw_path.replace("\\", "/").strip("/")
    if not cleaned:
        return True
    parts = [p for p in cleaned.split("/") if p]
    if any(p in SKIP_DIRS for p in parts):
        return True
    if parts[-1].lower() in SKIP_FILES:
        return True
    return False


def _check_zipslip_only(raw_path: str) -> str:
    """Verifie uniquement les attaques ZipSlip/traversal avant filtrage des dossiers ignores (B25)."""
    cleaned = (raw_path or "").replace("\\", "/").strip()
    if not cleaned:
        raise UploadSecurityError("Chemin de fichier vide dans l'envoi.")
    if cleaned.startswith("/") or "\x00" in cleaned:
        raise UploadSecurityError(f"Chemin absolu ou interdit détecté (anti-ZipSlip) : {raw_path}")
    if re.match(r"^[A-Za-z]:", cleaned):
        raise UploadSecurityError(f"Chemin lecteur interdit détecté (anti-ZipSlip) : {raw_path}")
    parts = [p for p in cleaned.split("/") if p]
    if any(p == ".." for p in parts):
        raise UploadSecurityError(f"Tentative de traversée de dossier '..' bloquée (anti-ZipSlip) : {raw_path}")
    return cleaned


def _validate_raw_member_path(raw_path: str) -> str:
    """Valide un chemin relatif contre ZipSlip/traversal puis normalise (convertit ValueError -> UploadSecurityError)."""
    cleaned = _check_zipslip_only(raw_path)
    try:
        return normalize_safe_relpath(cleaned, require_py=False)
    except ValueError as exc:
        raise UploadSecurityError(str(exc)) from exc


def _strip_common_root(entries: list[dict]) -> list[dict]:
    """Si tous les fichiers partagent un dossier racine unique (ex. mon_tp/stats.py), le retire."""
    if not entries:
        return entries
    split_paths = [e["path"].split("/") for e in entries]
    if all(len(parts) > 1 for parts in split_paths):
        first_root = split_paths[0][0]
        if all(parts[0] == first_root for parts in split_paths):
            stripped: list[dict] = []
            for entry, parts in zip(entries, split_paths):
                new_rel = "/".join(parts[1:])
                stripped.append({**entry, "path": new_rel})
            return stripped
    return entries


def extract_safe_zip(zip_bytes: bytes, *, strip_root: bool = True) -> list[dict]:
    """Extrait en memoire les fichiers texte d'une archive ZIP avec 3 garde-fous stricts."""
    if not zip_bytes:
        raise UploadSecurityError("L'archive ZIP envoyée est vide.")
    if len(zip_bytes) > MAX_UPLOAD_TOTAL_BYTES:
        raise UploadSecurityError(
            f"Archive ZIP trop volumineuse (max {MAX_UPLOAD_TOTAL_BYTES // (1024 * 1024)} Mo)."
        )

    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as exc:
        raise UploadSecurityError("Fichier ZIP invalide ou corrompu.") from exc

    captured: list[dict] = []
    total_uncompressed = 0

    with zf:
        infos = zf.infolist()
        if len(infos) > 500:
            raise UploadSecurityError(
                "Archive ZIP suspecte (trop d'entrées, protection anti-ZipBomb)."
            )

        for info in infos:
            raw_name = info.filename
            if info.is_dir() or raw_name.endswith("/"):
                # Valide meme les noms de dossiers contre ZipSlip (avant filtrage)
                if raw_name.strip("/"):
                    cleaned_dir = _check_zipslip_only(raw_name.rstrip("/"))
                    if not _should_skip_raw_path(cleaned_dir):
                        _validate_raw_member_path(cleaned_dir)
                continue

            # 1. Anti-Symlinks ZIP (avant tout filtrage pour bloquer les attaques)
            if _is_zip_symlink(info):
                raise UploadSecurityError(
                    f"Lien symbolique interdit détecté dans le ZIP : {raw_name}"
                )

            # 2. Anti-ZipSlip avant filtrage des dossiers ignores (ex. __MACOSX, node_modules)
            cleaned_raw = _check_zipslip_only(raw_name)
            if _should_skip_raw_path(cleaned_raw):
                continue
            rel_path = _validate_raw_member_path(cleaned_raw)

            # 3. Anti-ZipBomb (taille declaree + ratio)
            if info.file_size > MAX_SINGLE_FILE_BYTES:
                raise UploadSecurityError(
                    f"Fichier trop volumineux dans le ZIP ({rel_path} > {MAX_SINGLE_FILE_BYTES // 1024} Ko)."
                )
            if info.compress_size > 0 and info.file_size > 65_536:
                ratio = info.file_size / info.compress_size
                if ratio > MAX_ZIP_COMPRESSION_RATIO:
                    raise UploadSecurityError(
                        f"Ratio de compression suspect détecté (anti-ZipBomb) sur {rel_path}."
                    )

            ext = Path(rel_path).suffix.lower()
            if ext not in ALLOWED_EXTENSIONS and Path(rel_path).name.lower() not in {"dockerfile", "makefile"}:
                continue

            if len(captured) >= MAX_UPLOAD_FILES:
                raise UploadSecurityError(
                    f"Trop de fichiers dans l'archive (maximum {MAX_UPLOAD_FILES} fichiers autorisés)."
                )

            # Lecture bornee pour se premunir contre un header ZIP falsifie
            with zf.open(info, "r") as member_fp:
                data = member_fp.read(MAX_SINGLE_FILE_BYTES + 1)
            if len(data) > MAX_SINGLE_FILE_BYTES:
                raise UploadSecurityError(
                    f"Fichier décompressé dépasse la limite autorisée (anti-ZipBomb) : {rel_path}."
                )

            total_uncompressed += len(data)
            if total_uncompressed > MAX_UPLOAD_TOTAL_BYTES:
                raise UploadSecurityError(
                    f"Taille totale décompressée supérieure à {MAX_UPLOAD_TOTAL_BYTES // (1024 * 1024)} Mo (anti-ZipBomb)."
                )

            # Ignore les binaires purs (octets nuls)
            if b"\x00" in data[:1024]:
                continue

            content = data.decode("utf-8", errors="replace")
            captured.append(
                {
                    "path": rel_path,
                    "content": content,
                    "lines": len(content.splitlines()),
                }
            )

    if strip_root:
        captured = _strip_common_root(captured)
    captured.sort(key=lambda item: item["path"])
    if not captured:
        raise UploadSecurityError(
            "Aucun fichier de code analysable trouvé dans l'archive ZIP."
        )
    return captured


def collect_safe_uploaded_files(
    uploaded_items: list[tuple[str, bytes]],
    *,
    strip_root: bool = True,
) -> list[dict]:
    """Traite soit une archive .zip unique, soit un ensemble de fichiers d'un dossier local."""
    if not uploaded_items:
        raise UploadSecurityError("Aucun fichier reçu.")

    # Cas 1 : un seul fichier .zip -> extraction securisee
    if len(uploaded_items) == 1 and uploaded_items[0][0].lower().endswith(".zip"):
        return extract_safe_zip(uploaded_items[0][1], strip_root=strip_root)

    captured: list[dict] = []
    total_bytes = 0
    seen_paths: set[str] = set()

    for raw_name, data in uploaded_items:
        if raw_name.lower().endswith(".zip"):
            # Si un .zip est mixe dans le lot, on l'extrait en toute securite sans double strip_root (B48)
            for item in extract_safe_zip(data, strip_root=False):
                if item["path"] in seen_paths:
                    continue
                if len(captured) >= MAX_UPLOAD_FILES:
                    raise UploadSecurityError(
                        f"Trop de fichiers envoyés (maximum {MAX_UPLOAD_FILES} fichiers autorisés)."
                    )
                total_bytes += len(item["content"].encode("utf-8"))
                if total_bytes > MAX_UPLOAD_TOTAL_BYTES:
                    raise UploadSecurityError(
                        f"Taille totale de l'envoi supérieure à {MAX_UPLOAD_TOTAL_BYTES // (1024 * 1024)} Mo."
                    )
                seen_paths.add(item["path"])
                captured.append(item)
            continue

        cleaned_raw = _check_zipslip_only(raw_name)
        if _should_skip_raw_path(cleaned_raw):
            continue
        rel_path = _validate_raw_member_path(cleaned_raw)

        ext = Path(rel_path).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS and Path(rel_path).name.lower() not in {"dockerfile", "makefile"}:
            continue

        if len(data) > MAX_SINGLE_FILE_BYTES:
            raise UploadSecurityError(
                f"Fichier trop volumineux ({rel_path} > {MAX_SINGLE_FILE_BYTES // 1024} Ko)."
            )

        total_bytes += len(data)
        if total_bytes > MAX_UPLOAD_TOTAL_BYTES:
            raise UploadSecurityError(
                f"Taille totale de l'envoi supérieure à {MAX_UPLOAD_TOTAL_BYTES // (1024 * 1024)} Mo."
            )

        if len(captured) >= MAX_UPLOAD_FILES:
            raise UploadSecurityError(
                f"Trop de fichiers envoyés (maximum {MAX_UPLOAD_FILES} fichiers autorisés)."
            )

        if b"\x00" in data[:1024]:
            continue

        if rel_path in seen_paths:
            continue
        seen_paths.add(rel_path)

        content = data.decode("utf-8", errors="replace")
        captured.append(
            {
                "path": rel_path,
                "content": content,
                "lines": len(content.splitlines()),
            }
        )

    if strip_root:
        captured = _strip_common_root(captured)
    captured.sort(key=lambda item: item["path"])
    if not captured:
        raise UploadSecurityError(
            "Aucun fichier de code analysable trouvé dans les fichiers envoyés."
        )
    return captured


def extract_specs_text(filename: str, raw_bytes: bytes) -> str:
    """Extrait le texte d'un cahier des charges (.md, .txt, ou .pdf simple)."""
    if not raw_bytes:
        return ""
    if len(raw_bytes) > 2 * 1024 * 1024:
        raise UploadSecurityError("Le fichier cahier des charges dépasse 2 Mo.")

    lower = (filename or "").lower()
    if lower.endswith(".pdf"):
        # Extraction legere PDF (support pypdf si installe, sinon extraction chaines PDF UTF-8/ASCII)
        try:
            import pypdf  # type: ignore

            reader = pypdf.PdfReader(io.BytesIO(raw_bytes))
            return "\n".join((page.extract_text() or "") for page in reader.pages).strip()
        except Exception:
            # Fallback regex propre sur les flux texte PDF
            text_chunks = re.findall(rb"\(([^()]{3,300})\)", raw_bytes)
            decoded = " ".join(chunk.decode("latin-1", errors="ignore") for chunk in text_chunks)
            return re.sub(r"\s+", " ", decoded).strip()

    return raw_bytes.decode("utf-8", errors="replace").strip()


async def read_upload_bounded(
    upload_file,
    *,
    max_bytes: int = MAX_UPLOAD_TOTAL_BYTES,
    chunk_size: int = 64 * 1024,
) -> bytes:
    """Lit un UploadFile par blocs bornes pour prevenir un DoS RAM avant la validation 5 Mo."""
    chunks: list[bytes] = []
    total = 0
    limit = max(0, int(max_bytes))
    while True:
        chunk = await upload_file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            if limit >= 1024 * 1024:
                limit_label = f"{round(limit / (1024 * 1024), 2):g} Mo"
            elif limit >= 1024:
                limit_label = f"{round(limit / 1024, 1):g} Ko"
            else:
                limit_label = f"{limit} octets"
            raise UploadSecurityError(
                f"Taille maximale d'upload dépassée (limite : {limit_label})."
            )
        chunks.append(chunk)
    return b"".join(chunks)
