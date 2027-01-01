import json
import logging
import shutil
import tempfile
import time
from pathlib import Path

from app.agents.base import AgentStepTrace, record_agent_trace
from app.agents.question_agent import ASTQuestionAgent
from app.agents.sandbox_agent import SandboxTestAgent
from app.analysis.coverage import build_requirement_coverage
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


def _parse_requirements_json(raw: str | None) -> list[dict]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [r for r in parsed if isinstance(r, dict)]
    except (json.JSONDecodeError, TypeError):
        pass
    return []


def _parse_requirement_map(raw_mapping: str | None) -> dict[str, str]:
    if not raw_mapping:
        return {}
    try:
        parsed = json.loads(raw_mapping)
    except (json.JSONDecodeError, TypeError):
        return {}
    req_map: dict[str, str] = {}
    if isinstance(parsed, list):
        for entry in parsed:
            if not isinstance(entry, dict):
                continue
            tname = str(entry.get("test_name") or entry.get("test") or "").strip()
            rid = str(entry.get("requirement_id") or "").strip()
            if tname and rid:
                req_map[tname] = rid
    elif isinstance(parsed, dict):
        for k, v in parsed.items():
            tname = str(k or "").strip()
            rid = str(v or "").strip()
            if tname and rid:
                req_map[tname] = rid
    return req_map


def _apply_requirement_coverage(
    test_res: dict,
    requirements: list[dict],
    suite_status: str,
) -> None:
    if not requirements:
        return
    case_results = test_res.get("case_results")
    if not isinstance(case_results, list):
        case_results = []
    cov = build_requirement_coverage(
        requirements=requirements,
        test_results=case_results,
        execution_status=test_res.get("status"),
        test_suite_status=suite_status,
    )
    test_res["requirements_coverage"] = cov["requirements"]
    test_res["coverage_summary"] = cov["summary"]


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

                # Parse les cas publics avant la capture pour permettre l'auto-detection multi-dossiers
                try:
                    public_cases = json.loads(assignment.public_test_cases_json or "[]")
                    if not isinstance(public_cases, list):
                        public_cases = []
                except json.JSONDecodeError:
                    public_cases = []

                repo_dir, files, target_snapshot, resolved_target_file, capture_trace = (
                    self.sandbox_agent.checkout_and_capture(
                        sub.repo_url,
                        assignment.challenge_target_file,
                        public_test_cases=public_cases,
                        preloaded_files_json=(
                            sub.files_snapshot_json if sub.repo_url.startswith("upload://") else None
                        ),
                    )
                )
                sub.files_snapshot_json = json.dumps(files, ensure_ascii=False)
                if target_snapshot is not None:
                    sub.source_code_snapshot = target_snapshot
                record_agent_trace(sub, capture_trace)
                db.commit()

                # Parse les exigences et la suite pytest eventuellement validee par l'enseignant
                try:
                    requirements = json.loads(getattr(assignment, "requirements_json", None) or "[]")
                    if not isinstance(requirements, list):
                        requirements = []
                except json.JSONDecodeError:
                    requirements = []

                try:
                    tests_mapping = json.loads(
                        getattr(assignment, "generated_tests_mapping_json", None) or "[]"
                    )
                    if not isinstance(tests_mapping, list):
                        tests_mapping = []
                except json.JSONDecodeError:
                    tests_mapping = []

                tests_validation_status = (
                    (getattr(assignment, "tests_validation_status", None) or "none").strip().lower()
                )
                validated_tests_code = (
                    getattr(assignment, "generated_tests_code", None)
                    if tests_validation_status == "validated"
                    else None
                )

                # Etape 2 : SandboxTestAgent execute les tests publics (jamais un brouillon `draft` !)
                test_res, test_trace = self.sandbox_agent.run_public_tests(
                    repo_dir,
                    Path(assignment.public_tests_path),
                    target_file=resolved_target_file,
                    public_test_cases=public_cases,
                    validated_tests_code=validated_tests_code,
                    validated_tests_mapping=tests_mapping if tests_validation_status == "validated" else [],
                    tests_validation_status=tests_validation_status,
                )
                # Calcule et persiste la couverture 3 etats AVANT tout retour anticipe sur echec
                coverage = build_requirement_coverage(
                    requirements=requirements,
                    test_results=test_res.get("case_results") or [],
                    execution_status=test_res.get("status"),
                    test_suite_status=tests_validation_status,
                )
                test_res["resolved_target_file"] = resolved_target_file
                test_res["requirements_coverage"] = coverage["requirements"]
                test_res["coverage_summary"] = coverage["summary"]
                test_res["coverage_execution_status"] = coverage["execution_status"]
                test_res["coverage_test_suite_status"] = coverage["test_suite_status"]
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

                # Etape 3 : ASTQuestionAgent analyse tous les fichiers Python du depot et genere les 3 QLC
                transition_status(sub, "analyzing")
                db.commit()

                if target_snapshot is None:
                    raise FileNotFoundError(
                        "Aucun fichier source analysable trouvé dans le dépôt."
                        if assignment.challenge_target_file.strip().lower() == "auto"
                        else f"Fichier `{assignment.challenge_target_file}` introuvable dans le dépôt."
                    )

                generated, q_trace = self.question_agent.analyze_and_generate(
                    repo_dir=repo_dir,
                    target_file=resolved_target_file,
                    source_code=target_snapshot,
                    assignment_id=assignment.id,
                    public_test_cases=public_cases,
                    repo_files=files,
                )
                record_agent_trace(sub, q_trace)

                if not generated:
                    transition_status(
                        sub,
                        "failed",
                        q_trace.summary or "Aucune fonction analysable trouvée dans le dépôt.",
                    )
                    db.commit()
                    return

                for q_data in generated:
                    db.add(Question(submission_id=sub.id, **q_data))

                transition_status(sub, "ready")
                db.commit()
                logger.info("Submission %s ready (%d questions)", sub.id, len(generated))

            except PermissionError as exc:
                msg = str(exc) or "Fichier ou lien symbolique interdit dans le dépôt."
                logger.warning("Securite depot pour %s : %s", submission_id, msg)
                db.rollback()
                sub = db.get(Submission, submission_id)
                if sub and sub.status not in {"ready", "failed"}:
                    record_agent_trace(
                        sub,
                        AgentStepTrace(
                            agent=self.sandbox_agent.name,
                            role=self.sandbox_agent.role,
                            action="checkout_and_capture",
                            status="error",
                            duration_ms=0,
                            summary=msg,
                        ),
                    )
                    transition_status(sub, "failed", msg)
                    db.commit()
            except RepoFetchError as exc:
                logger.warning("Depot inaccessible pour %s : %s", submission_id, exc)
                db.rollback()
                sub = db.get(Submission, submission_id)
                if sub and sub.status not in {"ready", "failed"}:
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
                db.rollback()
                sub = db.get(Submission, submission_id)
                if sub and sub.status not in {"ready", "failed"}:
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
                db.rollback()
                sub = db.get(Submission, submission_id)
                if sub and sub.status not in {"ready", "failed"}:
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
                # Toujours annuler la transaction en erreur (ex. SQL) avant d'enregistrer l'etat failed
                db.rollback()
                sub = db.get(Submission, submission_id)
                if sub and sub.status not in {"ready", "failed"}:
                    transition_status(sub, "failed", f"Erreur interne contrôlée : {exc}")
                    db.commit()
            finally:
                self.sandbox_agent.cleanup(repo_dir)
