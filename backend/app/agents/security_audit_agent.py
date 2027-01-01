"""Agent d'Audit Securite & Qualite (SecurityAuditAgent — 0 LLM sur la detection).

Analyse statique 100 % deterministe (AST Python + regles regex web/secrets/dependances) :
- Injections SQL (f-string, %, + dans cursor.execute / session.execute)
- Execution arbitraire (eval, exec, os.system, subprocess shell=True, pickle/marshal)
- Deserialisation & config dangereuses (yaml.load sans SafeLoader, verify=False, debug=True)
- Path Traversal (open/Path sur entree non validee)
- XSS (innerHTML, dangerouslySetInnerHTML, |safe)
- Secrets codes en dur (cles API, tokens GitHub/AWS/OpenAI, mots de passe)
- Cryptographie faible (md5, sha1), bare except, dependances non epinglees/risquees
"""

from __future__ import annotations

import ast
import re
import time
from dataclasses import asdict, dataclass

from app.agents.base import AgentStepTrace

SEVERITY_ORDER = {"critique": 0, "haute": 1, "moyenne": 2, "faible": 3}

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "SEC-SECRET-001",
        re.compile(r"""(?:api[_-]?key|secret[_-]?key|token|password|passwd|pwd)\s*[:=]\s*['"]([^'"]{6,})['"]""", re.IGNORECASE),
        "Secret ou mot de passe codé en dur détecté dans le code source.",
    ),
    (
        "SEC-SECRET-002",
        re.compile(r"""\b(?:ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z\-_]{25,}|AKIA[0-9A-Z]{16})\b"""),
        "Clé API ou jeton d'accès cloud exposé en clair dans le code.",
    ),
]

_PLACEHOLDER_SECRETS = {
    "changeme",
    "change-me",
    "your_api_key",
    "your-api-key",
    "example",
    "placeholder",
    "test",
    "dummy",
    "secret",
    "password",
    "xxx",
    "none",
}

_SQL_KEYWORDS_RE = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE|DROP|ALTER)\b", re.IGNORECASE)
_XSS_PATTERNS: list[tuple[str, re.Pattern[str], str, str]] = [
    (
        "SEC-XSS-001",
        re.compile(r"\.innerHTML\s*=|dangerouslySetInnerHTML"),
        "Injection HTML/XSS potentielle",
        "Évitez `innerHTML` / `dangerouslySetInnerHTML` sur des données dynamiques ou assainissez strictement le HTML.",
    ),
    (
        "SEC-XSS-002",
        re.compile(r"\|\s*safe\b|mark_safe\s*\("),
        "Désactivation de l'échappement HTML (XSS)",
        "Ne désactivez pas l'échappement automatique du moteur de templates sur des entrées utilisateur.",
    ),
]

_RISKY_DEPS = {
    "pyyaml": ("Vérifiez que `yaml.safe_load()` est utilisé et épinglez `PyYAML>=6.0.1`.", "moyenne"),
    "pickle5": ("Évitez la désérialisation `pickle` sur des données externes.", "haute"),
    "flask": ("Assurez-vous que `debug=False` en production et épinglez une version récente.", "faible"),
}


@dataclass
class SecurityFinding:
    id: str
    rule_id: str
    severity: str  # "critique" | "haute" | "moyenne" | "faible"
    category: str
    title: str
    description_fr: str
    file: str
    line: int
    snippet: str
    remediation_fr: str


def _get_line(lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(lines):
        return lines[lineno - 1].strip()[:180]
    return ""


def _collect_string_leaves(node: ast.AST) -> list[str]:
    """Recupere recursivement les litteraux chaines dans une expression de concatenation (+)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        return [v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _collect_string_leaves(node.left) + _collect_string_leaves(node.right)
    return []


def _is_dynamic_sql_arg(node: ast.AST) -> bool:
    """Detecte une requete SQL construite dynamiquement (f-string, +, %, .format), y compris imbriquee (B28)."""
    if isinstance(node, ast.JoinedStr):
        joined_text = "".join(_collect_string_leaves(node))
        return bool(_SQL_KEYWORDS_RE.search(joined_text))
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        leaves = _collect_string_leaves(node)
        has_non_const = any(
            not isinstance(sub, (ast.Constant, ast.BinOp, ast.Add))
            for sub in ast.walk(node)
        )
        if has_non_const and _SQL_KEYWORDS_RE.search(" ".join(leaves)):
            return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
        leaves = _collect_string_leaves(node.left)
        if _SQL_KEYWORDS_RE.search(" ".join(leaves)):
            return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        leaves = _collect_string_leaves(node.func.value)
        if _SQL_KEYWORDS_RE.search(" ".join(leaves)):
            return True
    return False


def _call_name(node: ast.Call, aliases: dict[str, str] | None = None) -> str:
    raw = ""
    if isinstance(node.func, ast.Name):
        raw = node.func.id
    elif isinstance(node.func, ast.Attribute):
        parts = [node.func.attr]
        cur = node.func.value
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        raw = ".".join(reversed(parts))
    if not raw or not aliases:
        return raw
    if raw in aliases:
        return aliases[raw]
    head, sep, tail = raw.partition(".")
    if sep and head in aliases:
        return f"{aliases[head]}.{tail}"
    return raw


class SecurityAuditAgent:
    """Agent d'analyse statique securite & qualite (0 LLM, 100 % deterministe)."""

    name = "SecurityAuditAgent"
    role = "Audit statique de sécurité, détection de secrets et qualité du code"
    uses_llm = False

    def analyze_files(self, files: list[dict]) -> tuple[dict, AgentStepTrace]:
        t0 = time.perf_counter()
        findings: list[SecurityFinding] = []
        counter = 0

        def add_finding(
            rule_id: str,
            severity: str,
            category: str,
            title: str,
            description_fr: str,
            file_path: str,
            line: int,
            snippet: str,
            remediation_fr: str,
        ) -> None:
            nonlocal counter
            counter += 1
            findings.append(
                SecurityFinding(
                    id=f"F-{counter:03d}",
                    rule_id=rule_id,
                    severity=severity,
                    category=category,
                    title=title,
                    description_fr=description_fr,
                    file=file_path,
                    line=line,
                    snippet=snippet,
                    remediation_fr=remediation_fr,
                )
            )

        for entry in files:
            path = str(entry.get("path") or "")
            content = str(entry.get("content") or "")
            lines = content.splitlines()
            lower_path = path.lower()

            # 1. Scan de secrets sur tous les fichiers texte
            for lineno, line_text in enumerate(lines, start=1):
                stripped = line_text.strip()
                if stripped.startswith("#") or stripped.startswith("//"):
                    continue
                for rule_id, pattern, desc in _SECRET_PATTERNS:
                    m = pattern.search(line_text)
                    if not m:
                        continue
                    captured_val = (m.group(1) if m.lastindex else m.group(0)).strip().lower()
                    if (
                        captured_val in _PLACEHOLDER_SECRETS
                        or captured_val.startswith("os.getenv")
                        or "example" in captured_val
                        or "placeholder" in captured_val
                        or "your_" in captured_val
                    ):
                        continue
                    add_finding(
                        rule_id=rule_id,
                        severity="critique",
                        category="Secrets",
                        title="Secret ou identifiant codé en dur",
                        description_fr=desc,
                        file_path=path,
                        line=lineno,
                        snippet=stripped[:160],
                        remediation_fr="Déplacez cette valeur dans une variable d'environnement (`os.getenv(...)`) et ajoutez `.env` au `.gitignore`.",
                    )
                    break

            # 2. Scan XSS sur fichiers web / templates / Python
            for lineno, line_text in enumerate(lines, start=1):
                for rule_id, pattern, title, rem in _XSS_PATTERNS:
                    if pattern.search(line_text):
                        add_finding(
                            rule_id=rule_id,
                            severity="haute",
                            category="XSS",
                            title=title,
                            description_fr=f"Insertion HTML potentiellement non échappée détectée ligne {lineno}.",
                            file_path=path,
                            line=lineno,
                            snippet=line_text.strip()[:160],
                            remediation_fr=rem,
                        )

            # 3. Analyse requirements.txt
            if lower_path.endswith("requirements.txt"):
                for lineno, line_text in enumerate(lines, start=1):
                    pkg_line = line_text.strip()
                    # B58 : ignore commentaires et options pip (-r, --index-url, -e, etc.)
                    if not pkg_line or pkg_line.startswith("#") or pkg_line.startswith("-"):
                        continue
                    pkg_name = re.split(r"[=<>!~;\[\s]", pkg_line, maxsplit=1)[0].strip().lower()
                    if pkg_name and not re.search(r"[=<>~]", pkg_line):
                        add_finding(
                            rule_id="SEC-DEP-001",
                            severity="moyenne",
                            category="Dépendances",
                            title=f"Dépendance non épinglée ({pkg_name})",
                            description_fr=f"Le paquet `{pkg_name}` n'a pas de contrainte de version dans `{path}`.",
                            file_path=path,
                            line=lineno,
                            snippet=pkg_line[:120],
                            remediation_fr=f"Épinglez une version vérifiée (ex. `{pkg_name}>=x.y,<z.0`) pour éviter les régressions et vulnérabilités.",
                        )
                    if pkg_name in _RISKY_DEPS:
                        rem, sev = _RISKY_DEPS[pkg_name]
                        add_finding(
                            rule_id="SEC-DEP-002",
                            severity=sev,
                            category="Dépendances",
                            title=f"Point d'attention sécurité sur `{pkg_name}`",
                            description_fr=f"Dépendance sensible `{pkg_name}` détectée dans `{path}`.",
                            file_path=path,
                            line=lineno,
                            snippet=pkg_line[:120],
                            remediation_fr=rem,
                        )

            # 4. Analyse AST approfondie pour les fichiers Python, sinon regles multi-langages
            if lower_path.endswith(".py"):
                self._scan_python_ast(path, content, lines, add_finding)
            elif any(
                lower_path.endswith(ext)
                for ext in (
                    ".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx",
                    ".java", ".php", ".dart", ".rs", ".go", ".rb", ".cs", ".c", ".cpp", ".kt", ".swift",
                )
            ):
                self._scan_multilang_security(path, lines, add_finding)

        findings.sort(key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.file, f.line))

        counts = {"critique": 0, "haute": 0, "moyenne": 0, "faible": 0}
        for f in findings:
            counts[f.severity] = counts.get(f.severity, 0) + 1

        # Score securite deterministe sur 100
        penalty = (
            counts["critique"] * 25
            + counts["haute"] * 15
            + counts["moyenne"] * 7
            + counts["faible"] * 2
        )
        security_score = max(0, 100 - penalty)

        duration_ms = int((time.perf_counter() - t0) * 1000)
        trace = AgentStepTrace(
            agent=self.name,
            role=self.role,
            action="static_security_audit",
            status="ok",
            duration_ms=duration_ms,
            summary=(
                f"Audit statique terminé sur {len(files)} fichier(s) : "
                f"{len(findings)} anomalie(s) ({counts['critique']} critique(s), {counts['haute']} haute(s))."
            ),
            uses_llm=False,
        )
        return (
            {
                "security_score": security_score,
                "counts": counts,
                "total": len(findings),
                "findings": [asdict(f) for f in findings],
            },
            trace,
        )

    def _scan_python_ast(self, path: str, content: str, lines: list[str], add_finding) -> None:
        try:
            tree = ast.parse(content)
        except SyntaxError as exc:
            add_finding(
                rule_id="QUAL-SYNTAX-001",
                severity="critique",
                category="Syntaxe",
                title="Erreur de syntaxe Python bloquante",
                description_fr=f"Impossible d'analyser `{path}` : {exc.msg}.",
                file_path=path,
                line=exc.lineno or 1,
                snippet=_get_line(lines, exc.lineno or 1),
                remediation_fr="Corrigez l'erreur de syntaxe avant d'exécuter les tests.",
            )
            return

        # B28 : resolution des alias d'imports (ex. `from os import system as run_cmd`, `import pickle as p`)
        import_aliases: dict[str, str] = {}
        for imp_node in ast.walk(tree):
            if isinstance(imp_node, ast.Import):
                for alias in imp_node.names:
                    local = alias.asname or alias.name
                    import_aliases[local] = alias.name
            elif isinstance(imp_node, ast.ImportFrom) and imp_node.module:
                for alias in imp_node.names:
                    if alias.name == "*":
                        continue
                    local = alias.asname or alias.name
                    import_aliases[local] = f"{imp_node.module}.{alias.name}"

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                cname = _call_name(node, import_aliases)
                lineno = getattr(node, "lineno", 1)
                snippet = _get_line(lines, lineno)

                # eval / exec
                if cname in {"eval", "exec"}:
                    add_finding(
                        rule_id="SEC-RCE-001",
                        severity="critique",
                        category="Injection de code",
                        title=f"Appel dangereux à `{cname}()`",
                        description_fr=f"L'utilisation de `{cname}()` permet l'exécution de code arbitraire si l'entrée n'est pas maîtrisée.",
                        file_path=path,
                        line=lineno,
                        snippet=snippet,
                        remediation_fr="Remplacez par `ast.literal_eval()` pour les structures de données ou un parseur dédié.",
                    )

                # os.system / os.popen
                elif cname in {"os.system", "os.popen"}:
                    add_finding(
                        rule_id="SEC-CMD-001",
                        severity="critique",
                        category="Injection de commande",
                        title=f"Exécution shell non sécurisée (`{cname}`)",
                        description_fr=f"`{cname}` invoque un shell système et expose à des injections de commandes.",
                        file_path=path,
                        line=lineno,
                        snippet=snippet,
                        remediation_fr="Utilisez `subprocess.run([...], shell=False, check=True)` avec une liste d'arguments explicites.",
                    )

                # subprocess.*(..., shell=True)
                elif cname.startswith("subprocess."):
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            add_finding(
                                rule_id="SEC-CMD-002",
                                severity="critique",
                                category="Injection de commande",
                                title="Appel `subprocess` avec `shell=True`",
                                description_fr="`shell=True` autorise l'injection de commandes système via des métacaractères (`;`, `|`, `&&`).",
                                file_path=path,
                                line=lineno,
                                snippet=snippet,
                                remediation_fr="Passez une liste d'arguments avec `shell=False`.",
                            )

                # SQL injection
                elif cname.endswith(".execute") or cname.endswith(".executemany"):
                    if node.args and _is_dynamic_sql_arg(node.args[0]):
                        add_finding(
                            rule_id="SEC-SQLI-001",
                            severity="critique",
                            category="Injection SQL",
                            title="Injection SQL potentielle dans `execute()`",
                            description_fr="Une requête SQL est construite par concaténation ou f-string au lieu d'utiliser des paramètres liés.",
                            file_path=path,
                            line=lineno,
                            snippet=snippet,
                            remediation_fr="Utilisez des requêtes paramétrées (`cursor.execute('SELECT ... WHERE id = ?', (val,))`).",
                        )

                # pickle / marshal
                elif cname in {"pickle.loads", "pickle.load", "marshal.loads", "marshal.load"}:
                    add_finding(
                        rule_id="SEC-DESER-001",
                        severity="critique",
                        category="Désérialisation",
                        title=f"Désérialisation non sûre (`{cname}`)",
                        description_fr="Charger un flux `pickle`/`marshal` non fiable permet l'exécution arbitraire de code.",
                        file_path=path,
                        line=lineno,
                        snippet=snippet,
                        remediation_fr="Utilisez `json.loads()` pour échanger des données structurées.",
                    )

                # yaml.load sans SafeLoader
                elif cname == "yaml.load":
                    has_safe_loader = any(
                        kw.arg == "Loader"
                        and (
                            (isinstance(kw.value, ast.Attribute) and "Safe" in kw.value.attr)
                            or (isinstance(kw.value, ast.Name) and "Safe" in kw.value.id)
                        )
                        for kw in node.keywords
                    )
                    if not has_safe_loader:
                        add_finding(
                            rule_id="SEC-DESER-002",
                            severity="haute",
                            category="Désérialisation",
                            title="`yaml.load()` sans `SafeLoader`",
                            description_fr="`yaml.load()` sans `SafeLoader` peut instancier des objets Python arbitraires.",
                            file_path=path,
                            line=lineno,
                            snippet=snippet,
                            remediation_fr="Remplacez par `yaml.safe_load(...)`.",
                        )

                # requests.*(..., verify=False)
                elif cname.startswith("requests.") or cname.startswith("httpx."):
                    for kw in node.keywords:
                        if kw.arg == "verify" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                            add_finding(
                                rule_id="SEC-TLS-001",
                                severity="haute",
                                category="Réseau / TLS",
                                title="Vérification SSL/TLS désactivée (`verify=False`)",
                                description_fr="Désactiver la vérification des certificats expose les requêtes aux attaques Man-in-the-Middle.",
                                file_path=path,
                                line=lineno,
                                snippet=snippet,
                                remediation_fr="Supprimez `verify=False` et utilisez le magasin de certificats système.",
                            )

                # debug=True (Flask / uvicorn)
                elif cname.endswith(".run"):
                    for kw in node.keywords:
                        if kw.arg == "debug" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            add_finding(
                                rule_id="SEC-CONF-001",
                                severity="haute",
                                category="Configuration",
                                title="Mode `debug=True` activé dans le serveur",
                                description_fr="Le mode debug expose le débogueur interactif et les traces complètes en cas d'erreur.",
                                file_path=path,
                                line=lineno,
                                snippet=snippet,
                                remediation_fr="Désactivez `debug=False` par défaut et pilotez-le par variable d'environnement.",
                            )

                # Crypto faible md5 / sha1
                elif cname in {"hashlib.md5", "hashlib.sha1"}:
                    add_finding(
                        rule_id="SEC-CRYPTO-001",
                        severity="moyenne",
                        category="Cryptographie",
                        title=f"Algorithme de hachage obsolète (`{cname}`)",
                        description_fr="MD5 et SHA-1 présentent des collisions connues et ne conviennent ni aux mots de passe ni à l'intégrité.",
                        file_path=path,
                        line=lineno,
                        snippet=snippet,
                        remediation_fr="Utilisez `hashlib.sha256` pour l'intégrité, ou `scrypt`/`argon2`/`bcrypt` pour les mots de passe.",
                    )

                # tempfile.mktemp
                elif cname == "tempfile.mktemp":
                    add_finding(
                        rule_id="SEC-FS-001",
                        severity="moyenne",
                        category="Fichiers",
                        title="Utilisation non sûre de `tempfile.mktemp()`",
                        description_fr="`mktemp()` est vulnérable aux conditions de concurrence (TOCTOU).",
                        file_path=path,
                        line=lineno,
                        snippet=snippet,
                        remediation_fr="Utilisez `tempfile.NamedTemporaryFile()` ou `tempfile.mkdtemp()`.",
                    )

                # Path traversal sur open(f"...{var}")
                elif cname == "open" and node.args:
                    arg0 = node.args[0]
                    if isinstance(arg0, (ast.JoinedStr, ast.BinOp)):
                        add_finding(
                            rule_id="SEC-PATH-001",
                            severity="haute",
                            category="Path Traversal",
                            title="Ouverture de fichier avec chemin construit dynamiquement",
                            description_fr="Construire un chemin fichier par concaténation sans validation expose à la traversée de répertoire (`../`).",
                            file_path=path,
                            line=lineno,
                            snippet=snippet,
                            remediation_fr="Validez le chemin avec `Path(base, name).resolve().is_relative_to(base)` avant l'ouverture.",
                        )

            # Bare except:
            elif isinstance(node, ast.ExceptHandler) and node.type is None:
                lineno = getattr(node, "lineno", 1)
                add_finding(
                    rule_id="QUAL-EXC-001",
                    severity="moyenne",
                    category="Robustesse",
                    title="Bloc `except:` nu (masque toutes les exceptions)",
                    description_fr="Un `except:` sans type capture aussi `KeyboardInterrupt` et masque silencieusement des bugs critiques.",
                    file_path=path,
                    line=lineno,
                    snippet=_get_line(lines, lineno),
                    remediation_fr="Capturez une exception explicite (ex. `except ValueError:`) et journalisez l'erreur.",
                )

    def _scan_multilang_security(self, path: str, lines: list[str], add_finding) -> None:
        """Analyse statique securite multi-langages (JS/TS, Java, PHP, Dart, Rust, Go, C/C++, C#...)."""
        rules: list[tuple[str, str, str, str, str, re.Pattern[str], str]] = [
            (
                "SEC-CMD-001",
                "critique",
                "Exécution de commandes",
                "Exécution de commande système potentiellement injectable",
                "L'exécution d'une commande shell dynamique expose à une injection de commandes système.",
                re.compile(
                    r"\b(?:child_process\.exec(?:Sync)?|Runtime\.getRuntime\(\)\.exec|shell_exec|passthru|proc_open|popen)\s*\("
                    r"|Process\.run\s*\([^)]*runInShell\s*:\s*true"
                    r"|Command::new\s*\(\s*[\"'](?:sh|bash|cmd|powershell)[\"']\s*\)",
                    re.IGNORECASE,
                ),
                "Utilisez des API paramétrées sans shell (tableau d'arguments) et validez strictement les entrées.",
            ),
            (
                "SEC-EXEC-001",
                "critique",
                "Exécution arbitraire",
                "Évaluation dynamique ou désérialisation dangereuse",
                "L'usage de `eval`, `new Function` ou `unserialize` sur des entrées externes permet l'exécution arbitraire de code.",
                re.compile(r"\b(?:eval|unserialize)\s*\(|\bnew\s+Function\s*\("),
                "Remplacez par un parseur sûr (`JSON.parse` / `json_decode`) et évitez l'évaluation dynamique.",
            ),
            (
                "SEC-SQLI-001",
                "critique",
                "Injection SQL",
                "Requête SQL potentiellement construite par concaténation / interpolation",
                "Construire une requête SQL en concaténant ou interpolant une variable expose à l'injection SQL.",
                re.compile(
                    r"""(?:SELECT|INSERT|UPDATE|DELETE|DROP)\b[^;\n]*(?:\+\s*[A-Za-z_$]|\$\{[^}]+\}|\$[A-Za-z_][A-Za-z0-9_]*|\.\s*\$[A-Za-z_])""",
                    re.IGNORECASE,
                ),
                "Utilisez des requêtes préparées / paramétrées (`?`, `$1`, `:param`, `PreparedStatement`).",
            ),
            (
                "SEC-TLS-001",
                "haute",
                "Réseau / TLS",
                "Vérification de certificat TLS désactivée",
                "Désactiver la validation SSL/TLS expose les échanges aux attaques Man-in-the-Middle.",
                re.compile(
                    r"rejectUnauthorized\s*:\s*false|CURLOPT_SSL_VERIFYPEER\s*,\s*(?:false|0)|badCertificateCallback\s*=\s*[^;\n]*=>\s*true",
                    re.IGNORECASE,
                ),
                "Laissez la vérification TLS activée avec le magasin de certificats de confiance.",
            ),
            (
                "SEC-CRYPTO-001",
                "moyenne",
                "Cryptographie",
                "Algorithme de hachage obsolète (MD5 / SHA-1)",
                "MD5 et SHA-1 présentent des collisions connues et ne conviennent ni aux mots de passe ni à l'intégrité.",
                re.compile(
                    r"""createHash\s*\(\s*['"](?:md5|sha1)['"]\s*\)|MessageDigest\.getInstance\s*\(\s*['"](?:MD5|SHA-?1)['"]\s*\)|\b(?:md5|sha1)\s*\(""",
                    re.IGNORECASE,
                ),
                "Utilisez SHA-256 pour l'intégrité ou Argon2/bcrypt/scrypt pour les mots de passe.",
            ),
            (
                "SEC-UNSAFE-001",
                "moyenne",
                "Mémoire / Sûreté",
                "Bloc `unsafe` Rust détecté",
                "Un bloc `unsafe` contourne les garanties de sûreté mémoire du compilateur Rust et exige une revue attentive.",
                re.compile(r"\bunsafe\s*\{"),
                "Limitez au strict minimum la portée de `unsafe` et documentez les invariants mémoire.",
            ),
        ]
        for lineno, line_text in enumerate(lines, start=1):
            stripped = line_text.strip()
            if not stripped or stripped.startswith("//") or stripped.startswith("/*") or stripped.startswith("*") or stripped.startswith("#"):
                continue
            for rule_id, severity, category, title, desc, pattern, rem in rules:
                if rule_id == "SEC-UNSAFE-001" and not path.lower().endswith(".rs"):
                    continue
                if pattern.search(line_text):
                    add_finding(
                        rule_id=rule_id,
                        severity=severity,
                        category=category,
                        title=title,
                        description_fr=desc,
                        file_path=path,
                        line=lineno,
                        snippet=stripped[:160],
                        remediation_fr=rem,
                    )
