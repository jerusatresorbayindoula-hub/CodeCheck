import time
from pathlib import Path

from app.agents.base import AgentStepTrace
from app.analysis.multilang_analyzer import analyze_source
from app.languages.base import LanguageAdapter
from app.languages.registry import allowed_extensions_for_language, normalize_language
from app.llm.base import LLMClient
from app.questions.generator import generate_qlc_questions


def _is_test_source_path(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    parts = [p.lower() for p in Path(rel_path).parts]
    return (
        name.startswith("test_")
        or name.endswith("_test.py")
        or name.endswith(".test.js")
        or name.endswith(".test.mjs")
        or name.endswith(".spec.js")
        or name.endswith("test.java")
        or name.endswith("test.php")
        or name.endswith("_test.dart")
        or any(p in {"tests", "test", "tests_publics", "tests_caches"} for p in parts)
    )


def analyze_repo_python_files(
    target_file: str,
    target_source: str,
    repo_files: list[dict] | None = None,
    language: str = "python",
) -> tuple[list[dict], dict[str, str]]:
    """Analyse statiquement le fichier cible ET les autres modules du depot (Python, JS, Java, PHP, Dart, Rust)."""
    lang = normalize_language(language)
    exts = allowed_extensions_for_language(lang)
    sources_by_file: dict[str, str] = {}
    functions: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()

    norm_target = target_file.replace("\\", "/").lstrip("./")
    if target_source:
        sources_by_file[norm_target] = target_source
        for fn in analyze_source(target_source, norm_target, language=lang):
            key = (fn["file"], fn["name"])
            if key not in seen_keys:
                seen_keys.add(key)
                functions.append(fn)

    for entry in repo_files or []:
        if not isinstance(entry, dict):
            continue
        rel = str(entry.get("path") or "").replace("\\", "/").lstrip("./")
        content = str(entry.get("content") or "")
        if not rel.lower().endswith(exts) or rel == norm_target or _is_test_source_path(rel):
            continue
        sources_by_file[rel] = content
        try:
            extra_fns = analyze_source(content, rel, language=lang)
        except SyntaxError:
            continue
        for fn in extra_fns:
            key = (fn["file"], fn["name"])
            if key not in seen_keys:
                seen_keys.add(key)
                functions.append(fn)

    return functions, sources_by_file


class ASTQuestionAgent:
    """Agent Analyste & QLC : AST multi-fichiers sur l'hote + sondes d'execution en sandbox + formulation Gemini."""

    name = "ASTQuestionAgent"
    role = "Analyse statique AST (mono et multi-fichiers), calcul des vérités terrain et formulation des questions QLC"
    uses_llm = True

    def __init__(self, adapter: LanguageAdapter, llm: LLMClient):
        self.adapter = adapter
        self.llm = llm

    def analyze_and_generate(
        self,
        repo_dir: Path,
        target_file: str,
        source_code: str,
        assignment_id: str,
        public_test_cases: list[dict] | None = None,
        repo_files: list[dict] | None = None,
    ) -> tuple[list[dict], AgentStepTrace]:
        t0 = time.perf_counter()
        adapter_lang = getattr(self.adapter, "language", "python")
        functions, sources_by_file = analyze_repo_python_files(
            target_file=target_file,
            target_source=source_code,
            repo_files=repo_files,
            language=adapter_lang,
        )
        if not functions:
            duration_ms = int((time.perf_counter() - t0) * 1000)
            trace = AgentStepTrace(
                agent=self.name,
                role=self.role,
                action="analyze_and_generate_qlc",
                status="error",
                duration_ms=duration_ms,
                summary="Aucune fonction Python analysable trouvée via AST.",
                uses_llm=False,
            )
            return [], trace

        questions = generate_qlc_questions(
            repo_dir=repo_dir,
            target_file=target_file,
            source_code=source_code,
            functions=functions,
            adapter=self.adapter,
            llm=self.llm,
            assignment_id=assignment_id,
            public_test_cases=public_test_cases,
            sources_by_file=sources_by_file,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        fn_names = ", ".join(f["name"] for f in functions[:4])
        py_files_count = len(sources_by_file)
        actually_used_llm = bool(getattr(self.llm, "is_remote_llm", False))
        if not questions:
            trace = AgentStepTrace(
                agent=self.name,
                role=self.role,
                action="analyze_and_generate_qlc",
                status="error",
                duration_ms=duration_ms,
                summary=(
                    f"{len(functions)} fonction(s) analysée(s) sur {py_files_count} fichier(s) Python ({fn_names}), "
                    "mais aucune question QLC n'a pu être prouvée (erreur technique sandbox ou timeout)."
                ),
                uses_llm=False,
            )
            return [], trace
        trace = AgentStepTrace(
            agent=self.name,
            role=self.role,
            action="analyze_and_generate_qlc",
            status="ok",
            duration_ms=duration_ms,
            summary=(
                f"{len(functions)} fonction(s) analysée(s) sur {py_files_count} fichier(s) Python ({fn_names}) ; "
                f"{len(questions)} questions QLC générées avec réponses prouvées par exécution."
            ),
            uses_llm=actually_used_llm,
        )
        return questions, trace
