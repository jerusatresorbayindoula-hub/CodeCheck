import time
from pathlib import Path

from app.agents.base import AgentStepTrace
from app.analysis.ast_analyzer import analyze_python_source
from app.languages.base import LanguageAdapter
from app.llm.base import LLMClient
from app.questions.generator import generate_qlc_questions


def _is_test_py_path(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    parts = [p.lower() for p in Path(rel_path).parts]
    return (
        name.startswith("test_")
        or name.endswith("_test.py")
        or any(p in {"tests", "test", "tests_publics", "tests_caches"} for p in parts)
    )


def analyze_repo_python_files(
    target_file: str,
    target_source: str,
    repo_files: list[dict] | None = None,
) -> tuple[list[dict], dict[str, str]]:
    """Analyse l'AST du fichier cible ET des autres modules .py du depot (multi-dossiers/multi-fichiers)."""
    sources_by_file: dict[str, str] = {}
    functions: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()

    norm_target = target_file.replace("\\", "/").lstrip("./")
    if target_source:
        sources_by_file[norm_target] = target_source
        for fn in analyze_python_source(target_source, norm_target):
            key = (fn["file"], fn["name"])
            if key not in seen_keys:
                seen_keys.add(key)
                functions.append(fn)

    for entry in repo_files or []:
        if not isinstance(entry, dict):
            continue
        rel = str(entry.get("path") or "").replace("\\", "/").lstrip("./")
        content = str(entry.get("content") or "")
        if not rel.endswith(".py") or rel == norm_target or _is_test_py_path(rel):
            continue
        sources_by_file[rel] = content
        try:
            extra_fns = analyze_python_source(content, rel)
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
        functions, sources_by_file = analyze_repo_python_files(
            target_file=target_file,
            target_source=source_code,
            repo_files=repo_files,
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
