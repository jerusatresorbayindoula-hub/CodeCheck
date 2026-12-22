import time
from pathlib import Path

from app.agents.base import AgentStepTrace
from app.analysis.ast_analyzer import analyze_python_source
from app.languages.base import LanguageAdapter
from app.llm.base import LLMClient
from app.questions.generator import generate_qlc_questions


class ASTQuestionAgent:
    """Agent Analyste & QLC : AST sur l'hote + sondes d'execution en sandbox + formulation Gemini."""

    name = "ASTQuestionAgent"
    role = "Analyse statique AST, calcul des vérités terrain et formulation des questions QLC"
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
    ) -> tuple[list[dict], AgentStepTrace]:
        t0 = time.perf_counter()
        functions = analyze_python_source(source_code, target_file)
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
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        fn_names = ", ".join(f["name"] for f in functions[:4])
        trace = AgentStepTrace(
            agent=self.name,
            role=self.role,
            action="analyze_and_generate_qlc",
            status="ok",
            duration_ms=duration_ms,
            summary=(
                f"{len(functions)} fonction(s) analysée(s) ({fn_names}) ; "
                f"{len(questions)} questions QLC générées avec réponses prouvées par exécution."
            ),
            uses_llm=True,
        )
        return questions, trace
