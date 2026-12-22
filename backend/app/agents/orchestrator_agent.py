import json
import logging
from pathlib import Path

from app.agents.base import AgentStepTrace, record_agent_trace
from app.agents.question_agent import ASTQuestionAgent
from app.agents.sandbox_agent import SandboxTestAgent
from app.db.database import SessionLocal
from app.db.models import Assignment, Question, Submission
from app.languages.base import LanguageAdapter
from app.llm.base import LLMClient
from app.sandbox.repo_fetcher import RepoFetchError

logger = logging.getLogger("codecheck.agents.orchestrator")

# Transitions autorisees pour l'etat d'une soumission (evite les etats incoherents)
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "queued": {"testing", "failed"},
    "testing": {"analyzing", "failed"},
    "analyzing": {"ready", "failed"},
    "ready": set(),
    "failed": set(),
}


def transition_status(
    submission: Submission, new_status: str, error_msg: str | None = None
) -> None:
    allowed = ALLOWED_TRANSITIONS.get(submission.status, set())
    if new_status not in allowed:
        raise ValueError(f"Transition interdite : {submission.status} -> {new_status}")
    submission.status = new_status
    if error_msg:
        submission.error_message = error_msg


class OrchestratorAgent:
    """Agent Coordinateur : pilote SandboxTestAgent -> ASTQuestionAgent et journalise chaque etape."""

    name = "OrchestratorAgent"
    role = "Coordination du pipeline multi-agent et supervision des transitions d'état"
    uses_llm = False

    def __init__(self, adapter: LanguageAdapter, llm: LLMClient):
        self.sandbox_agent = SandboxTestAgent(adapter)
        self.question_agent = ASTQuestionAgent(adapter, llm)

    def run_submission_pipeline(
        self, submission_id: str, session_factory=SessionLocal
    ) -> None:
        repo_dir: Path | None = None

        with session_factory() as db:
            sub: Submission | None = db.get(Submission, submission_id)
            if not sub:
                return
            assignment: Assignment | None = db.get(Assignment, sub.assignment_id)
            if not assignment:
                transition_status(sub, "failed", f"TP introuvable : {sub.assignment_id}")
                db.commit()
                return

            try:
                # Etape 1 : SandboxTestAgent clone le depot et capture les fichiers AVANT les tests
                # (ainsi le prof peut inspecter le code meme si les tests echouent ou timeout !)
                transition_status(sub, "testing")
                db.commit()

                repo_dir, files, target_snapshot, capture_trace = (
                    self.sandbox_agent.checkout_and_capture(
                        sub.repo_url, assignment.challenge_target_file
                    )
                )
                sub.files_snapshot_json = json.dumps(files, ensure_ascii=False)
                if target_snapshot is not None:
                    sub.source_code_snapshot = target_snapshot
                record_agent_trace(sub, capture_trace)
                db.commit()

                # Etape 2 : SandboxTestAgent execute les tests publics en sandbox isolee
                test_res, test_trace = self.sandbox_agent.run_public_tests(
                    repo_dir, Path(assignment.public_tests_path)
                )
                sub.tests_passed = test_res.get("passed", 0)
                sub.tests_total = test_res.get("total", 0)
                sub.tests_raw_json = json.dumps(test_res, ensure_ascii=False)
                record_agent_trace(sub, test_trace)

                if test_res.get("status") != "ok":
                    transition_status(
                        sub,
                        "failed",
                        test_res.get("error") or "Échec d'exécution des tests.",
                    )
                    db.commit()
                    return

                # Etape 3 : ASTQuestionAgent analyse le fichier cible et genere les 3 QLC
                transition_status(sub, "analyzing")
                db.commit()

                if target_snapshot is None:
                    raise FileNotFoundError(
                        f"Fichier `{assignment.challenge_target_file}` introuvable dans le dépôt."
                    )

                generated, q_trace = self.question_agent.analyze_and_generate(
                    repo_dir=repo_dir,
                    target_file=assignment.challenge_target_file,
                    source_code=target_snapshot,
                    assignment_id=assignment.id,
                )
                record_agent_trace(sub, q_trace)

                if not generated:
                    transition_status(
                        sub,
                        "failed",
                        "Aucune fonction analysable trouvée dans le dépôt.",
                    )
                    db.commit()
                    return

                for q_data in generated:
                    db.add(Question(submission_id=sub.id, **q_data))

                transition_status(sub, "ready")
                db.commit()
                logger.info("Submission %s ready (%d questions)", sub.id, len(generated))

            except RepoFetchError as exc:
                logger.warning("Depot inaccessible pour %s : %s", submission_id, exc)
                if sub.status not in {"ready", "failed"}:
                    record_agent_trace(
                        sub,
                        AgentStepTrace(
                            agent=self.sandbox_agent.name,
                            role=self.sandbox_agent.role,
                            action="checkout_and_capture",
                            status="error",
                            duration_ms=0,
                            summary=str(exc),
                        ),
                    )
                    transition_status(sub, "failed", str(exc))
                    db.commit()
            except FileNotFoundError as exc:
                logger.warning("Fichier cible manquant pour %s : %s", submission_id, exc)
                if sub.status not in {"ready", "failed"}:
                    record_agent_trace(
                        sub,
                        AgentStepTrace(
                            agent=self.question_agent.name,
                            role=self.question_agent.role,
                            action="analyze_and_generate_qlc",
                            status="error",
                            duration_ms=0,
                            summary=str(exc),
                        ),
                    )
                    transition_status(sub, "failed", str(exc))
                    db.commit()
            except SyntaxError as exc:
                msg = f"Erreur de syntaxe Python ligne {exc.lineno or '?'} : {exc.msg}"
                logger.warning("Erreur de syntaxe Python pour %s : %s", submission_id, msg)
                if sub.status not in {"ready", "failed"}:
                    record_agent_trace(
                        sub,
                        AgentStepTrace(
                            agent=self.question_agent.name,
                            role=self.question_agent.role,
                            action="analyze_and_generate_qlc",
                            status="error",
                            duration_ms=0,
                            summary=msg,
                        ),
                    )
                    transition_status(sub, "failed", msg)
                    db.commit()
            except Exception as exc:
                logger.exception("Erreur pipeline pour la soumission %s", submission_id)
                if sub.status not in {"ready", "failed"}:
                    transition_status(sub, "failed", f"Erreur interne contrôlée : {exc}")
                    db.commit()
            finally:
                self.sandbox_agent.cleanup(repo_dir)
