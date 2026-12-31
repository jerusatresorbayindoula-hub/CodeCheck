"""Agent de Correlation Anti-Triche Mode Audit <-> TP (AuditCorrelationAgent — 0 LLM).

Objectif (PDF Innovation #18) :
- Chaque execution du Mode Audit de Projet Autonome enregistre une empreinte legere en base
  (`audit_fingerprints`) : empreinte AST canonique (noms de variables normalises),
  signatures de fonctions et n-grammes du cahier des charges.
- Lorsqu'une soumission officielle de TP est evaluee, CodeCheck compare automatiquement
  le code soumis aux audits autonomes recents :
  - si similarite AST >= 80 % OU recouvrement signatures/enonce >= 70 %,
  - un SIGNAL CONTEXTUEL NEUTRE (jamais d'accusation automatique) est transmis a l'enseignant.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditFingerprint, Submission

AST_SIMILARITY_THRESHOLD = 0.80
SIGNATURE_SIMILARITY_THRESHOLD = 0.70


class _CanonicalASTNormalizer(ast.NodeTransformer):
    """Renomme canoniquement variables/parametres et retire les docstrings pour comparer la structure."""

    def __init__(self) -> None:
        self._mapping: dict[str, str] = {}
        self._counter = 0

    def _canon(self, name: str) -> str:
        if name in {"True", "False", "None", "len", "sum", "min", "max", "range", "list", "dict", "set", "int", "float", "str", "ValueError", "TypeError", "ZeroDivisionError"}:
            return name
        if name not in self._mapping:
            self._counter += 1
            self._mapping[name] = f"v{self._counter}"
        return self._mapping[name]

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        node.name = "fn"
        # Retire docstring initiale si presente
        if (
            node.body
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and isinstance(node.body[0].value.value, str)
        ):
            node.body = node.body[1:] or [ast.Pass()]
        for arg in node.args.args:
            arg.arg = self._canon(arg.arg)
        self.generic_visit(node)
        return node

    def visit_Name(self, node: ast.Name) -> ast.AST:
        node.id = self._canon(node.id)
        return node


def build_canonical_ast_signature(files: list[dict]) -> tuple[str, list[str], str]:
    """Retourne (canonical_ast_dump, function_signatures, sha256_hash)."""
    dumps: list[str] = []
    signatures: list[str] = []

    for entry in files:
        path = str(entry.get("path") or "")
        if not path.endswith(".py"):
            continue
        content = str(entry.get("content") or "")
        try:
            tree = ast.parse(content)
        except SyntaxError:
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                args_count = len(node.args.args)
                signatures.append(f"{node.name}({args_count})")

        normalized = _CanonicalASTNormalizer().visit(tree)
        ast.fix_missing_locations(normalized)
        dumps.append(ast.dump(normalized, include_attributes=False))

    combined = "\n".join(sorted(dumps))
    digest = hashlib.sha256(combined.encode("utf-8")).hexdigest() if combined else ""
    return combined[:12000], sorted(set(signatures)), digest


def build_spec_ngrams(text: str) -> list[str]:
    """Extrait des 3-grammes de mots normalises du cahier des charges."""
    tokens = re.findall(r"[a-zA-Z0-9_éèêëàâîïôùûç]{3,}", (text or "").lower())
    if len(tokens) < 3:
        return sorted(set(tokens))
    ngrams = [f"{tokens[i]} {tokens[i+1]} {tokens[i+2]}" for i in range(len(tokens) - 2)]
    return sorted(set(ngrams))[:250]


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_ast_similarity(ast_a: str, ast_b: str) -> float:
    if not ast_a or not ast_b:
        return 0.0
    if ast_a == ast_b:
        return 1.0
    return SequenceMatcher(None, ast_a[:6000], ast_b[:6000]).ratio()


class AuditCorrelationAgent:
    """Enregistre les empreintes d'audits autonomes et les correle aux soumissions de TP (0 LLM)."""

    name = "AuditCorrelationAgent"
    role = "Corrélation anti-triche a posteriori entre audits autonomes et soumissions de TP (0 LLM)"
    uses_llm = False

    def record_audit_fingerprint(
        self,
        db: Session,
        *,
        audit_id: str,
        user_id: str | None,
        files: list[dict],
        specs_text: str,
    ) -> AuditFingerprint:
        canonical_ast, signatures, ast_hash = build_canonical_ast_signature(files)
        ngrams = build_spec_ngrams(specs_text)
        fp = AuditFingerprint(
            id=str(uuid.uuid4()),
            audit_id=audit_id,
            user_id=user_id,
            ast_hash=ast_hash,
            canonical_ast=canonical_ast,
            signatures_json=json.dumps(signatures, ensure_ascii=False),
            spec_ngrams_json=json.dumps(ngrams, ensure_ascii=False),
        )
        db.add(fp)
        db.flush()
        return fp

    def check_submission_correlation(
        self,
        db: Session,
        submission: Submission,
        assignment_instructions: str = "",
        lookback_days: int = 30,
        allow_self_audit: bool = False,
    ) -> list[dict]:
        """Compare une soumission de TP aux empreintes d'audits autonomes recents.
        Retourne des signaux contextuels neutres (jamais d'accusation automatique).
        Si allow_self_audit=True -> 0 signal (0 % faux positifs pour PFE/projets longs).
        """
        if allow_self_audit:
            return []

        files: list[dict] = []
        if submission.files_snapshot_json:
            try:
                parsed = json.loads(submission.files_snapshot_json)
                if isinstance(parsed, list):
                    files = parsed
            except json.JSONDecodeError:
                files = []
        if not files and submission.source_code_snapshot:
            files = [{"path": "target.py", "content": submission.source_code_snapshot}]

        if not files:
            return []

        sub_ast, sub_sigs, sub_hash = build_canonical_ast_signature(files)
        sub_sig_set = set(sub_sigs)
        sub_ngrams = set(build_spec_ngrams(assignment_instructions))

        cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)
        fingerprints = list(
            db.scalars(
                select(AuditFingerprint)
                .where(AuditFingerprint.created_at >= cutoff)
                .order_by(AuditFingerprint.created_at.desc())
                .limit(200)
            ).all()
        )

        matches: list[dict] = []
        sub_dt = _as_utc(submission.created_at)
        for fp in fingerprints:
            # Ne compare qu'aux audits anterieurs (ou simultanes) a la soumission
            fp_dt = _as_utc(fp.created_at)
            if sub_dt is not None and fp_dt is not None and fp_dt > sub_dt:
                continue
            if sub_hash and fp.ast_hash and sub_hash == fp.ast_hash:
                ast_sim = 1.0
            else:
                ast_sim = compute_ast_similarity(sub_ast, fp.canonical_ast or "")

            try:
                fp_sigs = set(json.loads(fp.signatures_json or "[]"))
            except json.JSONDecodeError:
                fp_sigs = set()
            try:
                fp_ngrams = set(json.loads(fp.spec_ngrams_json or "[]"))
            except json.JSONDecodeError:
                fp_ngrams = set()

            sig_sim = _jaccard(sub_sig_set, fp_sigs)
            spec_sim = _jaccard(sub_ngrams, fp_ngrams)

            if ast_sim >= AST_SIMILARITY_THRESHOLD or (
                sig_sim >= SIGNATURE_SIMILARITY_THRESHOLD and spec_sim >= 0.45
            ):
                same_user = bool(submission.student_id and fp.user_id and submission.student_id == fp.user_id)
                matches.append(
                    {
                        "audit_id": fp.audit_id,
                        "ast_similarity_pct": round(ast_sim * 100, 1),
                        "signature_similarity_pct": round(sig_sim * 100, 1),
                        "spec_similarity_pct": round(spec_sim * 100, 1),
                        "same_account": same_user,
                        "signal_fr": (
                            f"Signal contextuel (Mode Audit) : un audit autonome structurellement proche "
                            f"(similarité AST {round(ast_sim * 100)} %, signatures {round(sig_sim * 100)} %) "
                            f"a été détecté avant ce rendu. Indice factuel à contextualiser à l'oral."
                        ),
                    }
                )

        matches.sort(key=lambda m: m["ast_similarity_pct"], reverse=True)
        return matches[:3]
