"""Agent d'Audit de Cahier des Charges & Correctif Prouve (SpecAuditAgent).

Fonctionnalites (PDF Innovations #11, #12 et #18) :
1. Extraction des exigences du cahier des charges fourni par l'etudiant (ou l'enseignant).
2. Generation de tests executables a partir des exigences et des signatures AST du projet
   (via LLMClient + parseur deterministe zero-hallucination).
3. Execution reelle dans la sandbox (`LanguageAdapter` / Docker) et couverture en 3 etats :
   - `verifiee` : tous les tests lies a l'exigence passent en sandbox.
   - `en_echec` : au moins un test echoue (avec diagnostic regroupe en francais).
   - `non_verifiee` : exigence UI / reseau externe / fonction non implementee (0 % hallucination).
4. « Prouver un correctif » : teste une correction sur une COPIE ISOLEE dans la sandbox,
   calcule le diff unifie avant/apres et re-execute tests + audit securite sans alterer l'original.
"""

from __future__ import annotations

import ast
import difflib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from app.agents.base import AgentStepTrace
from app.agents.security_audit_agent import SecurityAuditAgent
from app.config import is_host_probe_allowed
from app.languages.base import LanguageAdapter
from app.llm.base import LLMClient
from app.sandbox.case_evaluator import classify_probe_error, values_match
from app.sandbox.docker_runner import (
    _parse_probe_payload,
    materialize_workspace_files,
    normalize_safe_relpath,
)

_PROBE_SCRIPT = Path(__file__).resolve().parents[2] / "docker" / "probe.py"
_PROBE_MARKER = "___CODECHECK_PROBE_JSON___"

_NON_VERIFIABLE_HINTS = (
    "interface",
    "responsive",
    "design",
    "ui",
    "ux",
    "bouton",
    "couleur",
    "css",
    "maquette",
    "email",
    "smtp",
    "déployer",
    "deployer",
    "production",
    "https",
    "base de données externe",
    "postgresql",
    "mysql",
    "oauth",
    "mobile",
    "figma",
)

# Ex: moyenne([10, 14]) == 12  ou  calculer_ttc(100, 0.2) -> 120.0  ou  f(1) == 2 et f(5) == 10
_INLINE_SPEC_CALL_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*\(([^()]{0,160})\)\s*(?:==|->|=>|doit retourner|retourne|renvoie|vaut|=)\s*(.+?)(?=\s+(?:et|and)\s+[A-Za-z_][A-Za-z0-9_]*\s*\(|[\n;,]|$)",
    re.IGNORECASE,
)

# Ex: moyenne([]) -> ValueError / leve ValueError
_INLINE_SPEC_RAISE_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*\(([^()]{0,160})\)\s*.*?\b(ValueError|TypeError|ZeroDivisionError|KeyError|IndexError|RuntimeError)\b",
    re.IGNORECASE,
)


def extract_project_functions(files: list[dict]) -> list[dict]:
    """Recense les fonctions Python publiques disponibles dans le projet uploade."""
    funcs: list[dict] = []
    for entry in files:
        path = str(entry.get("path") or "")
        if not path.endswith(".py"):
            continue
        content = str(entry.get("content") or "")
        try:
            tree = ast.parse(content)
        except SyntaxError:
            continue
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                args = [a.arg for a in node.args.args]
                funcs.append(
                    {
                        "file": path,
                        "name": node.name,
                        "args": args,
                        "lineno": node.lineno,
                    }
                )
    return funcs


def parse_requirements_from_specs(specs_text: str) -> list[dict]:
    """Decoupe un cahier des charges en exigences numerotees (EX-01, EX-02...)."""
    raw_lines = [line.strip() for line in (specs_text or "").splitlines() if line.strip()]
    items: list[str] = []

    for line in raw_lines:
        # Ignore les titres purement generiques
        if re.match(r"^#{1,3}\s+", line):
            title = re.sub(r"^#{1,3}\s+", "", line).strip()
            if len(title.split()) >= 4 and not title.lower().startswith(("cahier des charges", "contexte", "introduction", "objectif")):
                items.append(title)
            continue
        cleaned = re.sub(r"^(?:[-*•]\s+|\d+[.)]\s+|EX[-_]?\d+\s*[:\-]\s*)", "", line, flags=re.IGNORECASE).strip()
        if len(cleaned) >= 10:
            items.append(cleaned)

    if not items and (specs_text or "").strip():
        # Decoupe par phrases si texte en un seul bloc
        for sent in re.split(r"(?<=[.!?])\s+", specs_text.strip()):
            if len(sent.strip()) >= 10:
                items.append(sent.strip())

    requirements: list[dict] = []
    for idx, text in enumerate(items[:20], start=1):
        requirements.append({"id": f"EX-{idx:02d}", "text": text})
    return requirements


def _safe_parse_args(args_str: str) -> list | None:
    cleaned = args_str.strip()
    if not cleaned:
        return []
    try:
        val = ast.literal_eval(f"({cleaned},)")
        return list(val)
    except Exception:
        return None


def _safe_parse_expected(raw_expected: str) -> tuple[object, str | None, bool]:
    """Retourne (expected_value, expected_exception, ok)."""
    txt = raw_expected.strip().rstrip(".,;)")
    for exc_name in ("ValueError", "TypeError", "ZeroDivisionError", "KeyError", "IndexError", "RuntimeError"):
        if re.search(rf"\b{exc_name}\b", txt):
            return None, exc_name, True
    try:
        return ast.literal_eval(txt), None, True
    except Exception:
        return None, None, False


def _generate_deterministic_cases_for_req(req_text: str, functions: list[dict]) -> list[dict]:
    """Extrait des cas de test executables deterministes depuis le texte d'une exigence."""
    func_map = {f["name"]: f for f in functions}
    cases: list[dict] = []

    # 1. Recherche d'exceptions explicites dans l'exigence
    for m in _INLINE_SPEC_RAISE_RE.finditer(req_text):
        fname, args_raw, exc_name = m.group(1), m.group(2), m.group(3)
        if fname in func_map:
            parsed_args = _safe_parse_args(args_raw)
            if parsed_args is not None:
                cases.append(
                    {
                        "file": func_map[fname]["file"],
                        "function": fname,
                        "args": parsed_args,
                        "expected_exception": exc_name,
                        "description": f"{fname}({args_raw}) doit lever {exc_name}",
                    }
                )

    # 2. Recherche d'exemples entree -> sortie explicites dans l'exigence
    for m in _INLINE_SPEC_CALL_RE.finditer(req_text):
        fname, args_raw, exp_raw = m.group(1), m.group(2), m.group(3)
        if fname not in func_map:
            continue
        parsed_args = _safe_parse_args(args_raw)
        if parsed_args is None:
            continue
        exp_val, exp_exc, ok = _safe_parse_expected(exp_raw)
        if not ok:
            continue
        if exp_exc:
            if not any(c["function"] == fname and c["args"] == parsed_args for c in cases):
                cases.append(
                    {
                        "file": func_map[fname]["file"],
                        "function": fname,
                        "args": parsed_args,
                        "expected_exception": exp_exc,
                        "description": f"{fname}({args_raw}) doit lever {exp_exc}",
                    }
                )
        else:
            cases.append(
                {
                    "file": func_map[fname]["file"],
                    "function": fname,
                    "args": parsed_args,
                    "expected": exp_val,
                    "description": f"{fname}({args_raw}) == {exp_val!r}",
                }
            )

    # 3. Si une fonction du projet est citee dans l'exigence mais sans exemple I/O exact,
    # verifie au moins un appel de fumee si 0 ou 1 parametre numerique/liste evident
    if not cases:
        lower_req = req_text.lower()
        for f in functions:
            if re.search(rf"\b{re.escape(f['name'])}\b", req_text):
                if "vide" in lower_req and ("valueerror" in lower_req or "erreur" in lower_req or "exception" in lower_req) and len(f["args"]) == 1:
                    cases.append(
                        {
                            "file": f["file"],
                            "function": f["name"],
                            "args": [[]],
                            "expected_exception": "ValueError",
                            "description": f"{f['name']}([]) doit lever ValueError (cas liste vide)",
                        }
                    )
    return cases


def _try_llm_cases_for_specs(
    llm: LLMClient | None,
    requirements: list[dict],
    functions: list[dict],
) -> dict[str, list[dict]]:
    """Demande optionnellement au LLM des cas de test structures a partir des exigences + signatures seules."""
    if llm is None or not getattr(llm, "is_remote_llm", False) or not requirements or not functions:
        return {}
    try:
        sigs = ", ".join(f"{f['file']}:{f['name']}({', '.join(f['args'])})" for f in functions[:25])
        reqs_str = "\n".join(f"- {r['id']}: {r['text']}" for r in requirements[:12])
        prompt = (
            "Tu es un ingénieur QA Python. À partir UNIQUEMENT des exigences ci-dessous et des signatures "
            "de fonctions disponibles, génère des cas de test exécutables en JSON strict.\n"
            f"Signatures disponibles : {sigs}\n"
            f"Exigences :\n{reqs_str}\n"
            "Réponds UNIQUEMENT avec un objet JSON de la forme :\n"
            '{"EX-01": [{"function": "nom", "args": [...], "expected": ..., "expected_exception": null, "description": "..."}]}\n'
            "Ne génère aucun test pour les exigences UI/externes/non testables (mets une liste vide [])."
        )
        raw = llm.chat(
            message=prompt,
            history=[],
            tp_context={},
            language="fr",
        )
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            return {}
        parsed = json.loads(m.group(0))
        if not isinstance(parsed, dict):
            return {}
        func_map = {f["name"]: f["file"] for f in functions}
        result: dict[str, list[dict]] = {}
        for req_id, raw_cases in parsed.items():
            if not isinstance(raw_cases, list):
                continue
            valid: list[dict] = []
            for c in raw_cases[:4]:
                if not isinstance(c, dict):
                    continue
                fname = str(c.get("function") or "")
                if fname not in func_map or not isinstance(c.get("args"), list):
                    continue
                entry = {
                    "file": func_map[fname],
                    "function": fname,
                    "args": c["args"],
                    "description": str(c.get("description") or f"{fname}({c['args']})"),
                }
                if c.get("expected_exception"):
                    entry["expected_exception"] = str(c["expected_exception"])
                elif "expected" in c:
                    entry["expected"] = c["expected"]
                else:
                    continue
                valid.append(entry)
            if valid:
                result[str(req_id)] = valid
        return result
    except Exception:
        return {}


def _diagnose_failure_fr(case: dict, probe_res: dict) -> str:
    """Genere un diagnostic clair en francais pour un echec de test."""
    fname = case["function"]
    args_str = ", ".join(repr(a) for a in case.get("args", []))
    if not probe_res.get("ok"):
        # B28 : probe.py renseigne `exception` (et parfois `error`)
        err = str(probe_res.get("exception") or probe_res.get("error") or "Erreur d'exécution")
        if case.get("expected_exception"):
            return (
                f"La fonction `{fname}({args_str})` devait lever `{case['expected_exception']}`, "
                f"mais une autre erreur est survenue : {err}."
            )
        return f"L'appel `{fname}({args_str})` a levé une exception inattendue : {err}."

    actual = probe_res.get("value")
    if case.get("expected_exception"):
        return (
            f"La fonction `{fname}({args_str})` devait lever `{case['expected_exception']}`, "
            f"mais elle a renvoyé `{actual!r}` sans erreur."
        )
    expected = case.get("expected")
    return (
        f"Résultat incorrect pour `{fname}({args_str})` : attendu `{expected!r}`, "
        f"obtenu `{actual!r}`."
    )


def get_demo_audit_project() -> dict:
    """Projet de demonstration pret a tester en 1 clic (avec 2 bugs metier + 3 failles securite)."""
    specs = """# Cahier des charges — Mini-API Facturation & Notes Étudiantes
EX-01 : La fonction calculer_moyenne(notes) calcule la moyenne arithmétique d'une liste de notes : calculer_moyenne([10, 14, 16]) == 13.33
EX-02 : La fonction calculer_moyenne([]) doit lever ValueError lorsque la liste est vide.
EX-03 : La fonction appliquer_remise(montant, taux) applique un pourcentage de remise : appliquer_remise(200, 10) == 180.0
EX-04 : La fonction appliquer_remise(100, -5) doit lever ValueError si le taux est négatif ou supérieur à 100.
EX-05 : L'interface web responsive doit afficher un bouton d'export PDF en mode sombre.
"""
    files = [
        {
            "path": "facturation.py",
            "content": (
                '"""Module de calcul de notes et remises (projet démo avec bugs + failles)."""\n'
                "import sqlite3\n\n"
                'API_KEY = "sk-demo-1234567890abcdef1234567890"\n\n'
                "def calculer_moyenne(notes):\n"
                "    # BUG : ne verifie pas la liste vide (leve ZeroDivisionError au lieu de ValueError)\n"
                "    return round(sum(notes) / len(notes), 2)\n\n"
                "def appliquer_remise(montant, taux):\n"
                "    # BUG : ne valide pas les taux negatifs et ajoute la remise au lieu de la soustraire !\n"
                "    return round(montant * (1 + taux / 100), 2)\n\n"
                "def chercher_client(conn, nom):\n"
                "    # FAILLE SQLi : f-string directement dans execute()\n"
                '    return conn.execute(f"SELECT * FROM clients WHERE nom = \'{nom}\'").fetchall()\n\n'
                "def evaluer_formule(expr):\n"
                "    # FAILLE RCE : eval() sur entree utilisateur\n"
                "    return eval(expr)\n"
            ),
        },
        {
            "path": "requirements.txt",
            "content": "fastapi\npyyaml\n",
        },
    ]
    return {
        "project_name": "demo_facturation_audit",
        "specs_text": specs,
        "files": files,
    }


class SpecAuditAgent:
    """Evalue la conformite d'un projet face a son cahier des charges en 3 etats + Prouver un correctif."""

    name = "SpecAuditAgent"
    role = "Extraction d'exigences, génération/exécution de tests en 3 états et preuve de correctif"

    def __init__(self, adapter: LanguageAdapter, llm: LLMClient | None = None):
        self.adapter = adapter
        self.llm = llm
        self.security_agent = SecurityAuditAgent()

    def _run_case_probe(self, tmp_dir: Path, rel_file: str, func_name: str, args: list) -> dict:
        """Execute une fonction dans Docker si actif, sinon dans un sous-processus Python borne (mode test)."""
        if getattr(self.adapter, "supports_server_side_cases", False):
            return self.adapter.call_function(tmp_dir, rel_file, func_name, args)

        if not is_host_probe_allowed():
            return {
                "ok": False,
                "value": None,
                "exception": "SandboxRequiredError",
                "error": "Exécution hors Docker désactivée par sécurité (activez LANGUAGE_ADAPTER=docker).",
            }

        target_path = (tmp_dir / rel_file).resolve()
        if not target_path.exists() or not _PROBE_SCRIPT.exists():
            return self.adapter.call_function(tmp_dir, rel_file, func_name, args)
        try:
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            proc = subprocess.run(
                [sys.executable, "-I", str(_PROBE_SCRIPT), str(target_path), func_name, json.dumps(args), "3"],
                cwd=str(tmp_dir),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            if proc.returncode != 0:
                return {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}
            out = proc.stdout or ""
            if out.count(_PROBE_MARKER) != 1:
                return {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}
            pre, post = out.split(_PROBE_MARKER, 1)
            if pre.strip():
                return {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}
            parsed = _parse_probe_payload(post)
            if parsed is None:
                return {"ok": False, "value": None, "exception": "SandboxError", "error_kind": "infra"}
            return parsed
        except subprocess.TimeoutExpired:
            return {
                "ok": False,
                "value": None,
                "exception": "TimeoutError",
                "error_kind": "timeout",
                "error": "Délai dépassé (5s)",
            }
        except Exception:
            return {
                "ok": False,
                "value": None,
                "exception": "SandboxError",
                "error_kind": "infra",
                "error": "Erreur d'exécution sandbox",
            }

    def audit_project(
        self,
        *,
        files: list[dict],
        specs_text: str,
        precomputed_llm_cases: dict[str, list[dict]] | None = None,
    ) -> tuple[dict, list[AgentStepTrace]]:
        t0 = time.perf_counter()
        traces: list[AgentStepTrace] = []

        # 1. Audit Securite deterministe (0 LLM)
        security_report, sec_trace = self.security_agent.analyze_files(files)
        traces.append(sec_trace)

        # 2. Extraction exigences + fonctions AST
        functions = extract_project_functions(files)
        requirements = parse_requirements_from_specs(specs_text)
        llm_cases_by_req = (
            precomputed_llm_cases
            if precomputed_llm_cases is not None
            else _try_llm_cases_for_specs(self.llm, requirements, functions)
        )

        # Materialise le projet dans un dossier temporaire isole pour la sandbox
        tmp_dir = Path(tempfile.mkdtemp(prefix="codecheck_audit_"))
        files_json = json.dumps(files, ensure_ascii=False)
        req_results: list[dict] = []
        all_test_executions: list[dict] = []
        anomalies_grouped: dict[str, dict] = {}

        try:
            materialize_workspace_files(tmp_dir, files_snapshot_json=files_json)

            for req in requirements:
                req_id = req["id"]
                req_text = req["text"]
                lower_req = req_text.lower()

                cases = _generate_deterministic_cases_for_req(req_text, functions)
                if not cases and req_id in llm_cases_by_req:
                    cases = llm_cases_by_req[req_id]

                if not cases:
                    is_ui_or_ext = any(h in lower_req for h in _NON_VERIFIABLE_HINTS)
                    reason = (
                        "Exigence d'interface visuelle, réseau ou service externe non vérifiable en sandbox hors-ligne (0 % hallucination)."
                        if is_ui_or_ext
                        else "Aucune fonction ou exemple entrée/sortie exécutable n'a pu être associé automatiquement à cette exigence."
                    )
                    req_results.append(
                        {
                            "id": req_id,
                            "text": req_text,
                            "status": "non_verifiee",
                            "reason_fr": reason,
                            "tests_passed": 0,
                            "tests_total": 0,
                            "executions": [],
                        }
                    )
                    continue

                passed_req = 0
                infra_req = 0
                failed_req = 0
                execs_req: list[dict] = []
                for case in cases:
                    probe = self._run_case_probe(
                        tmp_dir, case["file"], case["function"], case["args"]
                    )
                    err_kind = classify_probe_error(probe)
                    exp_exc = case.get("expected_exception")

                    if err_kind in {"infra", "timeout"}:
                        infra_req += 1
                        exec_item = {
                            "requirement_id": req_id,
                            "file": case["file"],
                            "function": case["function"],
                            "args": case["args"],
                            "description": case.get("description", ""),
                            "expected": exp_exc if exp_exc else repr(case.get("expected")),
                            "actual": str(probe.get("exception") or "SandboxError"),
                            "passed": False,
                            "infra_error": True,
                            "error_kind": err_kind,
                            "diagnosis_fr": (
                                "Exécution interrompue (timeout sandbox)."
                                if err_kind == "timeout"
                                else f"Exécution impossible (erreur technique sandbox : {probe.get('exception') or 'SandboxError'})."
                            ),
                        }
                        execs_req.append(exec_item)
                        continue

                    if exp_exc:
                        # Respecte strictement le fail-closed de values_match (aucun contournement par sous-chaine)
                        passed = values_match(probe, exp_exc, is_exception=True)
                    else:
                        passed = values_match(probe, case.get("expected"), is_exception=False)

                    diagnosis_fr = "" if passed else _diagnose_failure_fr(case, probe)
                    exec_item = {
                        "requirement_id": req_id,
                        "file": case["file"],
                        "function": case["function"],
                        "args": case["args"],
                        "description": case.get("description", ""),
                        "expected": exp_exc if exp_exc else repr(case.get("expected")),
                        "actual": (
                            str(probe.get("value"))
                            if probe.get("ok")
                            else str(probe.get("exception") or probe.get("error") or "Erreur")
                        ),
                        "passed": passed,
                        "diagnosis_fr": diagnosis_fr,
                    }
                    execs_req.append(exec_item)
                    all_test_executions.append(exec_item)
                    if passed:
                        passed_req += 1
                    else:
                        failed_req += 1
                        group_key = f"{case['file']}::{case['function']}"
                        grp = anomalies_grouped.setdefault(
                            group_key,
                            {
                                "group": group_key,
                                "file": case["file"],
                                "function": case["function"],
                                "count": 0,
                                "root_cause_fr": diagnosis_fr,
                                "requirements": [],
                            },
                        )
                        grp["count"] += 1
                        if req_id not in grp["requirements"]:
                            grp["requirements"].append(req_id)

                valid_total_req = passed_req + failed_req
                first_failed = next((e for e in execs_req if not e["passed"] and not e.get("infra_error")), None)
                first_infra = next((e for e in execs_req if e.get("infra_error")), None)
                if failed_req > 0:
                    status = "en_echec"
                    reason_fr = (
                        f"{failed_req}/{valid_total_req} test(s) en échec : "
                        f"{first_failed['diagnosis_fr'] if first_failed else ''}"
                    )
                elif infra_req > 0 or valid_total_req == 0:
                    status = "non_verifiee"
                    reason_fr = (
                        first_infra["diagnosis_fr"]
                        if first_infra
                        else "Aucun test exécutable concluant pour vérifier cette exigence."
                    )
                else:
                    status = "verifiee"
                    reason_fr = f"{passed_req}/{valid_total_req} test(s) vérifié(s) en sandbox."
                req_results.append(
                    {
                        "id": req_id,
                        "text": req_text,
                        "status": status,
                        "reason_fr": reason_fr,
                        "tests_passed": passed_req,
                        "tests_total": valid_total_req,
                        "executions": execs_req,
                    }
                )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

        cov_counts = {
            "verifiee": sum(1 for r in req_results if r["status"] == "verifiee"),
            "en_echec": sum(1 for r in req_results if r["status"] == "en_echec"),
            "non_verifiee": sum(1 for r in req_results if r["status"] == "non_verifiee"),
        }
        tests_passed = sum(1 for t in all_test_executions if t["passed"])
        tests_total = len(all_test_executions)
        any_infra_error = any(
            e.get("infra_error") for r in req_results for e in r.get("executions", [])
        )

        # Score global transparent (60 % conformite testable + 40 % securite statique)
        # Ne jamais accorder 60/60 lorsque zero test n'a ete execute
        test_ratio = (tests_passed / tests_total) if tests_total > 0 else 0.0
        sec_score = security_report["security_score"]
        overall_score = round(test_ratio * 60.0 + (sec_score / 100.0) * 40.0, 1)

        summary_fr = (
            f"Couverture cahier des charges : {cov_counts['verifiee']} vérifiée(s), "
            f"{cov_counts['en_echec']} en échec, {cov_counts['non_verifiee']} non vérifiée(s). "
            f"Tests sandbox : {tests_passed}/{tests_total}. "
            f"Sécurité statique : {security_report['total']} faille(s) détectée(s) "
            f"({security_report['counts']['critique']} critique(s))."
        )

        duration_ms = int((time.perf_counter() - t0) * 1000)
        traces.append(
            AgentStepTrace(
                agent=self.name,
                role=self.role,
                action="spec_coverage_and_tests",
                status="error" if (any_infra_error and tests_total == 0) else "ok",
                duration_ms=duration_ms,
                summary=summary_fr,
                uses_llm=bool(llm_cases_by_req),
            )
        )

        return (
            {
                "overall_score": overall_score,
                "summary_fr": summary_fr,
                "coverage_counts": cov_counts,
                "requirements": req_results,
                "tests_summary": {
                    "passed": tests_passed,
                    "total": tests_total,
                    "executions": all_test_executions,
                },
                "anomalies_grouped": list(anomalies_grouped.values()),
                "security": security_report,
                "functions_detected": functions,
            },
            traces,
        )

    def prove_fix(
        self,
        *,
        original_files: list[dict],
        specs_text: str,
        target_file: str,
        proposed_code: str,
    ) -> dict:
        """Execute « Prouver un correctif » sur une copie isolee (avant/apres + diff unifie)."""
        safe_rel = normalize_safe_relpath(target_file, require_py=False)

        # B28 : fige les cas LLM une seule fois avant comparaison avant/apres
        orig_functions = extract_project_functions(original_files)
        orig_requirements = parse_requirements_from_specs(specs_text)
        frozen_llm_cases = _try_llm_cases_for_specs(self.llm, orig_requirements, orig_functions)

        before_report, _ = self.audit_project(
            files=original_files,
            specs_text=specs_text,
            precomputed_llm_cases=frozen_llm_cases,
        )

        original_content = ""
        patched_files: list[dict] = []
        found = False
        for item in original_files:
            if item.get("path") == safe_rel:
                original_content = str(item.get("content") or "")
                patched_files.append(
                    {
                        "path": safe_rel,
                        "content": proposed_code,
                        "lines": len(proposed_code.splitlines()),
                    }
                )
                found = True
            else:
                patched_files.append(dict(item))
        if not found:
            patched_files.append(
                {
                    "path": safe_rel,
                    "content": proposed_code,
                    "lines": len(proposed_code.splitlines()),
                }
            )

        after_report, _ = self.audit_project(
            files=patched_files,
            specs_text=specs_text,
            precomputed_llm_cases=frozen_llm_cases,
        )

        diff_lines = list(
            difflib.unified_diff(
                original_content.splitlines(),
                proposed_code.splitlines(),
                fromfile=f"avant/{safe_rel}",
                tofile=f"apres/{safe_rel}",
                lineterm="",
            )
        )

        tests_before = before_report["tests_summary"]["passed"]
        tests_total_before = before_report["tests_summary"]["total"]
        tests_after = after_report["tests_summary"]["passed"]
        tests_total = after_report["tests_summary"]["total"]
        sec_before = before_report["security"]["total"]
        sec_after = after_report["security"]["total"]

        has_diff = bool(diff_lines)
        improved = has_diff and ((tests_after > tests_before) or (sec_after < sec_before))
        no_regression = (
            (tests_after >= tests_before)
            and (tests_total >= tests_total_before)
            and (sec_after <= sec_before)
        )
        proved = improved and no_regression

        if proved:
            verdict_fr = (
                f"Correctif prouvé en sandbox isolée ! Tests : {tests_before}/{tests_total} → "
                f"{tests_after}/{tests_total} · Failles sécurité : {sec_before} → {sec_after}."
            )
        elif not no_regression:
            verdict_fr = (
                f"Attention : régression détectée sur la copie isolée. Tests : {tests_before} → "
                f"{tests_after} · Failles sécurité : {sec_before} → {sec_after}."
            )
        else:
            verdict_fr = (
                f"Aucune amélioration mesurée pour l'instant (Tests : {tests_after}/{tests_total}, "
                f"Failles : {sec_after}). Ajustez votre correctif et réessayez."
            )

        return {
            "target_file": safe_rel,
            "proved": proved,
            "verdict_fr": verdict_fr,
            "diff": "\n".join(diff_lines),
            "before": {
                "overall_score": before_report["overall_score"],
                "tests_passed": tests_before,
                "tests_total": before_report["tests_summary"]["total"],
                "security_issues": sec_before,
                "coverage_counts": before_report["coverage_counts"],
            },
            "after": {
                "overall_score": after_report["overall_score"],
                "tests_passed": tests_after,
                "tests_total": tests_total,
                "security_issues": sec_after,
                "coverage_counts": after_report["coverage_counts"],
                "requirements": after_report["requirements"],
                "security": after_report["security"],
            },
        }
