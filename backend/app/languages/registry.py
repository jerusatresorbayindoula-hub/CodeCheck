"""Registre central des langages supportes par la sandbox multi-langages CodeCheck.

Source de verite unique pour :
- Python (stdlib + PyPI)
- JavaScript / Node.js (stdlib + npm + AST Acorn)
- Java (JDK 21 + compilation javac isolee)
- PHP (PHP 8.3 CLI)
- Dart (Dart 3 SDK)
- Rust (rustc edition 2021)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app import config


@dataclass(frozen=True)
class LanguageSpec:
    id: str
    label: str
    aliases: tuple[str, ...]
    extensions: tuple[str, ...]
    default_target_file: str
    docker_image_env: str
    default_docker_image: str
    dockerfile: str
    monaco_language: str
    package_manager: str | None
    supports_dynamic_deps: bool
    memory_limit: str
    tmpfs_size: str
    pids_limit: str
    timeout_seconds: int
    example_exception: str
    suggested_dependencies: tuple[str, ...] = ()

    def get_docker_image(self) -> str:
        return str(getattr(config, self.docker_image_env, self.default_docker_image))

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "extensions": list(self.extensions),
            "default_target_file": self.default_target_file,
            "docker_image": self.get_docker_image(),
            "dockerfile": self.dockerfile,
            "monaco_language": self.monaco_language,
            "package_manager": self.package_manager,
            "supports_dynamic_deps": self.supports_dynamic_deps,
            "example_exception": self.example_exception,
            "suggested_dependencies": list(self.suggested_dependencies),
        }


SUPPORTED_LANGUAGES: dict[str, LanguageSpec] = {
    "python": LanguageSpec(
        id="python",
        label="Python (3.11)",
        aliases=("python", "py", "python3"),
        extensions=(".py",),
        default_target_file="stats.py",
        docker_image_env="SANDBOX_DOCKER_IMAGE",
        default_docker_image="codecheck-runner:latest",
        dockerfile="backend/docker/Dockerfile.runner",
        monaco_language="python",
        package_manager="pip",
        supports_dynamic_deps=True,
        memory_limit="256m",
        tmpfs_size="64m",
        pids_limit="64",
        timeout_seconds=30,
        example_exception="ValueError",
        suggested_dependencies=("numpy", "pandas", "scipy", "sympy", "pydantic", "pytest"),
    ),
    "javascript": LanguageSpec(
        id="javascript",
        label="JavaScript / Node.js (20)",
        aliases=("javascript", "js", "node", "nodejs", "node.js", "ecmascript"),
        extensions=(".js", ".mjs", ".cjs"),
        default_target_file="stats.js",
        docker_image_env="SANDBOX_DOCKER_IMAGE_NODE",
        default_docker_image="codecheck-runner-node:latest",
        dockerfile="backend/docker/Dockerfile.node",
        monaco_language="javascript",
        package_manager="npm",
        supports_dynamic_deps=True,
        memory_limit="256m",
        tmpfs_size="64m",
        pids_limit="64",
        timeout_seconds=20,
        example_exception="Error",
        suggested_dependencies=("lodash", "dayjs", "zod", "mathjs", "uuid"),
    ),
    "java": LanguageSpec(
        id="java",
        label="Java (JDK 21)",
        aliases=("java", "jdk", "jdk21", "java21"),
        extensions=(".java",),
        default_target_file="Stats.java",
        docker_image_env="SANDBOX_DOCKER_IMAGE_JAVA",
        default_docker_image="codecheck-runner-java:latest",
        dockerfile="backend/docker/Dockerfile.java",
        monaco_language="java",
        package_manager=None,
        supports_dynamic_deps=False,
        memory_limit="512m",
        tmpfs_size="128m",
        pids_limit="128",
        timeout_seconds=35,
        example_exception="IllegalArgumentException",
    ),
    "php": LanguageSpec(
        id="php",
        label="PHP (8.3 CLI)",
        aliases=("php", "php8", "php83"),
        extensions=(".php",),
        default_target_file="stats.php",
        docker_image_env="SANDBOX_DOCKER_IMAGE_PHP",
        default_docker_image="codecheck-runner-php:latest",
        dockerfile="backend/docker/Dockerfile.php",
        monaco_language="php",
        package_manager=None,
        supports_dynamic_deps=False,
        memory_limit="256m",
        tmpfs_size="64m",
        pids_limit="64",
        timeout_seconds=25,
        example_exception="InvalidArgumentException",
    ),
    "dart": LanguageSpec(
        id="dart",
        label="Dart (3.x SDK)",
        aliases=("dart", "dart3", "flutter"),
        extensions=(".dart",),
        default_target_file="stats.dart",
        docker_image_env="SANDBOX_DOCKER_IMAGE_DART",
        default_docker_image="codecheck-runner-dart:latest",
        dockerfile="backend/docker/Dockerfile.dart",
        monaco_language="dart",
        package_manager=None,
        supports_dynamic_deps=False,
        memory_limit="512m",
        tmpfs_size="128m",
        pids_limit="128",
        timeout_seconds=35,
        example_exception="ArgumentError",
    ),
    "rust": LanguageSpec(
        id="rust",
        label="Rust (rustc 2021)",
        aliases=("rust", "rs", "rustc", "rush"),
        extensions=(".rs",),
        default_target_file="stats.rs",
        docker_image_env="SANDBOX_DOCKER_IMAGE_RUST",
        default_docker_image="codecheck-runner-rust:latest",
        dockerfile="backend/docker/Dockerfile.rust",
        monaco_language="rust",
        package_manager=None,
        supports_dynamic_deps=False,
        memory_limit="512m",
        tmpfs_size="128m",
        pids_limit="128",
        timeout_seconds=45,
        example_exception="PanicError",
    ),
}

_ALIAS_TO_ID: dict[str, str] = {}
for _lang_id, _spec in SUPPORTED_LANGUAGES.items():
    _ALIAS_TO_ID[_lang_id] = _lang_id
    for _alias in _spec.aliases:
        _ALIAS_TO_ID[_alias.lower()] = _lang_id


def normalize_language(raw: str | None) -> str:
    """Normalise un identifiant/alias de langage vers son ID canonique (ou leve ValueError)."""
    cleaned = (raw or "").strip().lower()
    if not cleaned:
        return "python"
    resolved = _ALIAS_TO_ID.get(cleaned)
    if not resolved:
        supported = ", ".join(SUPPORTED_LANGUAGES.keys())
        raise ValueError(
            f"Langage non supporté : `{raw}`. Langages disponibles : {supported}."
        )
    return resolved


def get_language_spec(language: str | None) -> LanguageSpec:
    return SUPPORTED_LANGUAGES[normalize_language(language)]


def get_default_docker_image(language: str | None) -> str:
    return get_language_spec(language).get_docker_image()


def allowed_extensions_for_language(language: str | None) -> tuple[str, ...]:
    return get_language_spec(language).extensions


def all_supported_source_extensions() -> set[str]:
    exts: set[str] = set()
    for spec in SUPPORTED_LANGUAGES.values():
        exts.update(spec.extensions)
    return exts


def list_supported_languages() -> list[dict[str, Any]]:
    return [spec.to_public_dict() for spec in SUPPORTED_LANGUAGES.values()]
