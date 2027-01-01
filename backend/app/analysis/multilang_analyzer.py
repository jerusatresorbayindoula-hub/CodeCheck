"""Analyseur statique multi-langages CodeCheck (0 LLM, 0 execution sur l'hote).

Extrait la liste des fonctions/methodes analysables avec le meme contrat que
`analyze_python_source()` :
`{file, name, args, lineno, length, loops, ifs, trys, importance}`

Langages supportes :
- python (via `ast.parse` natif)
- javascript (Node.js : function, export function, const fn = (...) =>, exports.fn = ...)
- java (methodes publiques/statiques)
- php (fonctions top-level et methodes de classes)
- dart (fonctions top-level)
- rust (fn / pub fn, hors main et #[test])
"""

from __future__ import annotations

import re

from app.analysis.ast_analyzer import analyze_python_source
from app.languages.registry import normalize_language

_CONTROL_KEYWORDS = frozenset(
    {
        "if",
        "else",
        "for",
        "while",
        "switch",
        "catch",
        "try",
        "return",
        "new",
        "throw",
        "class",
        "interface",
        "enum",
        "struct",
        "impl",
        "match",
        "loop",
        "synchronized",
        "super",
        "this",
        "typeof",
        "sizeof",
        "fn",
        "function",
    }
)


_RUST_CHAR_ESC_RE = re.compile(r"^'\\(?:[nrt0'\"\\]|x[0-9a-fA-F]{2}|u\{[0-9a-fA-F_]{1,6}\})'")


def _strip_comments_keep_lines(
    source: str,
    *,
    allow_hash: bool = False,
    rust_mode: bool = False,
) -> str:
    """Remplace commentaires et litteraux chaine par des espaces en preservant les numeros de lignes (A20)."""
    out: list[str] = []
    i = 0
    n = len(source)
    in_str: str | None = None
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if in_str:
            out.append("\n" if ch == "\n" else " ")
            if ch == "\\" and i + 1 < n:
                out.append("\n" if nxt == "\n" else " ")
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue

        # A20 : gestion specifique Rust (raw strings r#"..."#, char literals sans avaler les lifetimes 'a/'static)
        if rust_mode:
            prev_ident = i > 0 and (source[i - 1].isalnum() or source[i - 1] == "_")
            if not prev_ident and (ch == "r" or (ch == "b" and nxt == "r")):
                j = i + (2 if ch == "b" else 1)
                hashes = 0
                while j < n and source[j] == "#":
                    hashes += 1
                    j += 1
                if j < n and source[j] == '"':
                    # Remplace le raw string complet en preservant les \n
                    out.extend(" " for _ in range(j - i + 1))
                    j += 1
                    while j < n:
                        if source[j] == '"':
                            k = j + 1
                            matched = 0
                            while matched < hashes and k < n and source[k] == "#":
                                matched += 1
                                k += 1
                            if matched == hashes:
                                out.extend(" " for _ in range(k - j))
                                j = k
                                break
                        out.append("\n" if source[j] == "\n" else " ")
                        j += 1
                    i = j
                    continue

            if ch == "'":
                esc_match = _RUST_CHAR_ESC_RE.match(source[i : i + 16])
                if esc_match:
                    span = esc_match.end()
                    out.extend(" " for _ in range(span))
                    i += span
                    continue
                if i + 2 < n and source[i + 1] not in {"'", "\n"} and source[i + 2] == "'":
                    out.extend([" ", " ", " "])
                    i += 3
                    continue
                # Sinon c'est une lifetime ('a, 'static, '_) : on la conserve intacte !
                out.append("'")
                i += 1
                continue

            if ch == '"':
                in_str = '"'
                out.append(" ")
                i += 1
                continue
        elif ch in {'"', "'", "`"}:
            in_str = ch
            out.append(" ")
            i += 1
            continue

        # Commentaire ligne //
        if ch == "/" and nxt == "/":
            while i < n and source[i] != "\n":
                out.append(" ")
                i += 1
            continue

        # Commentaire ligne # (PHP)
        if allow_hash and ch == "#":
            while i < n and source[i] != "\n":
                out.append(" ")
                i += 1
            continue

        # Commentaire bloc /* ... */ (supporte l'imbrication en Rust)
        if ch == "/" and nxt == "*":
            out.extend([" ", " "])
            i += 2
            depth = 1
            while i < n and depth > 0:
                if rust_mode and source[i] == "/" and i + 1 < n and source[i + 1] == "*":
                    out.extend([" ", " "])
                    i += 2
                    depth += 1
                    continue
                if source[i] == "*" and i + 1 < n and source[i + 1] == "/":
                    out.extend([" ", " "])
                    i += 2
                    depth -= 1
                    continue
                out.append("\n" if source[i] == "\n" else " ")
                i += 1
            continue

        out.append(ch)
        i += 1
    return "".join(out)


def _decl_start_idx(cleaned: str, match_start: int, match_end: int) -> int:
    """Avance apres d'eventuels separateurs/espaces initiaux pour calculer le lineno exact (A20)."""
    idx = match_start
    while idx < match_end and cleaned[idx] in "; \t\r\n":
        idx += 1
    return idx


def _find_block_end(cleaned: str, open_brace_idx: int) -> int:
    depth = 0
    n = len(cleaned)
    for i in range(open_brace_idx, n):
        ch = cleaned[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
    return n - 1


def _extract_body_metrics(cleaned: str, start_idx: int, end_idx: int) -> tuple[int, int, int, int, int]:
    lineno = cleaned.count("\n", 0, start_idx) + 1
    end_lineno = cleaned.count("\n", 0, max(start_idx, end_idx)) + 1
    length = max(1, end_lineno - lineno + 1)
    body = cleaned[start_idx : end_idx + 1]
    loops = len(re.findall(r"\b(?:for|while|loop|foreach|do)\b", body))
    ifs = len(re.findall(r"\b(?:if|switch|match)\b", body))
    trys = len(re.findall(r"\b(?:try|catch)\b", body))
    return lineno, length, loops, ifs, trys


def _split_params(raw_params: str) -> list[str]:
    text = (raw_params or "").strip()
    if not text:
        return []
    parts: list[str] = []
    depth = 0
    buf: list[str] = []
    for ch in text:
        if ch in "<([{" :
            depth += 1
        elif ch in ">)]}":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if buf:
        parts.append("".join(buf).strip())
    return [p for p in parts if p]


def _clean_param_name(param: str, language: str) -> str:
    p = param.strip()
    if not p:
        return ""
    if language == "rust":
        p = p.split(":", 1)[0].strip()
        p = re.sub(r"^(?:mut|ref)\s+", "", p).strip()
        return p if p != "self" and not p.startswith("&") else ""
    if language == "php":
        m = re.search(r"\$([A-Za-z_][A-Za-z0-9_]*)", p)
        return m.group(1) if m else ""
    if language == "javascript":
        p = p.split("=", 1)[0].strip()
        p = p.split(":", 1)[0].strip()
        p = p.lstrip(".")
        m = re.match(r"([A-Za-z_$][A-Za-z0-9_$]*)", p)
        return m.group(1) if m else ""
    # Java / Dart : `<Type> name` ou `[Type name = default]`
    p = p.strip("[]{}").split("=", 1)[0].strip()
    p = re.sub(r"\b(?:final|required|covariant|var|@[^\s]+)\b", "", p).strip()
    tokens = [tok for tok in re.split(r"\s+", p) if tok]
    if not tokens:
        return ""
    candidate = tokens[-1].strip("?*")
    return candidate if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", candidate) else ""


def _build_entry(
    filename: str,
    name: str,
    args: list[str],
    lineno: int,
    length: int,
    loops: int,
    ifs: int,
    trys: int,
) -> dict:
    importance = length + loops * 3 + ifs * 2 + trys * 2
    return {
        "file": filename,
        "name": name,
        "args": args,
        "lineno": lineno,
        "length": length,
        "loops": loops,
        "ifs": ifs,
        "trys": trys,
        "importance": importance,
    }


def _analyze_javascript(source: str, filename: str) -> list[dict]:
    cleaned = _strip_comments_keep_lines(source)
    patterns = [
        # export async function foo(a, b) {
        re.compile(
            r"(?:^|;)[ \t]*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(([^)]*)\)\s*\{",
            re.MULTILINE,
        ),
        # const foo = (a, b) => {  |  exports.foo = async (a, b) => {
        re.compile(
            r"(?:^|;)[ \t]*(?:(?:export\s+)?(?:const|let|var)\s+|(?:module\.)?exports\.)([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s+)?\(([^)]*)\)\s*=>\s*\{",
            re.MULTILINE,
        ),
        # const foo = (a, b) => expr;
        re.compile(
            r"(?:^|;)[ \t]*(?:(?:export\s+)?(?:const|let|var)\s+|(?:module\.)?exports\.)([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s+)?\(([^)]*)\)\s*=>\s*([^\{;\n]+)",
            re.MULTILINE,
        ),
        # const foo = x => { ... } ou const foo = x => expr;
        re.compile(
            r"(?:^|;)[ \t]*(?:(?:export\s+)?(?:const|let|var)\s+|(?:module\.)?exports\.)([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s+)?([A-Za-z_$][A-Za-z0-9_$]*)\s*=>\s*(\{|[^\{;\n]+)",
            re.MULTILINE,
        ),
        # const foo = function(a, b) {
        re.compile(
            r"(?:^|;)[ \t]*(?:(?:export\s+)?(?:const|let|var)\s+|(?:module\.)?exports\.)([A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?:async\s+)?function\s*\(([^)]*)\)\s*\{",
            re.MULTILINE,
        ),
    ]
    found: dict[str, dict] = {}
    for pat in patterns:
        for m in pat.finditer(cleaned):
            name = m.group(1)
            if name in _CONTROL_KEYWORDS or name in found:
                continue
            raw_args = m.group(2)
            args = [a for a in (_clean_param_name(p, "javascript") for p in _split_params(raw_args)) if a]
            brace_idx = cleaned.find("{", m.start(), m.end())
            if brace_idx != -1:
                end_idx = _find_block_end(cleaned, brace_idx)
            else:
                end_idx = m.end()
            start_idx = _decl_start_idx(cleaned, m.start(), m.end())
            lineno, length, loops, ifs, trys = _extract_body_metrics(cleaned, start_idx, end_idx)
            found[name] = _build_entry(filename, name, args, lineno, length, loops, ifs, trys)
    return sorted(found.values(), key=lambda item: item["importance"], reverse=True)


def _analyze_java(source: str, filename: str) -> list[dict]:
    cleaned = _strip_comments_keep_lines(source)
    class_names = set(re.findall(r"\bclass\s+([A-Za-z_][A-Za-z0-9_]*)", cleaned))
    pat = re.compile(
        r"(?:public|protected|private)?\s*(?:static\s+)?(?:final\s+)?(?:synchronized\s+)?"
        r"(?:<[^>]+>\s+)?"
        r"([A-Za-z_][A-Za-z0-9_<>\[\], ?]*?)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)\s*"
        r"(?:throws\s+[A-Za-z0-9_.,\s]+)?\{"
    )
    found: dict[str, dict] = {}
    for m in pat.finditer(cleaned):
        ret_type = m.group(1).strip()
        name = m.group(2).strip()
        if (
            name in _CONTROL_KEYWORDS
            or name == "main"
            or name in class_names
            or ret_type in _CONTROL_KEYWORDS
            or name in found
        ):
            continue
        args = [a for a in (_clean_param_name(p, "java") for p in _split_params(m.group(3))) if a]
        brace_idx = m.end() - 1
        end_idx = _find_block_end(cleaned, brace_idx)
        start_idx = _decl_start_idx(cleaned, m.start(), m.end())
        lineno, length, loops, ifs, trys = _extract_body_metrics(cleaned, start_idx, end_idx)
        found[name] = _build_entry(filename, name, args, lineno, length, loops, ifs, trys)
    return sorted(found.values(), key=lambda item: item["importance"], reverse=True)


def _analyze_php(source: str, filename: str) -> list[dict]:
    cleaned = _strip_comments_keep_lines(source, allow_hash=True)
    pat = re.compile(
        r"\b(?:(?:public|protected|private|static|final)\s+)*function\s+&?\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)\s*(?::\s*[\?A-Za-z0-9_\\|&]+)?\s*\{"
    )
    found: dict[str, dict] = {}
    for m in pat.finditer(cleaned):
        name = m.group(1)
        if name.startswith("__") or name in _CONTROL_KEYWORDS or name in found:
            continue
        args = [a for a in (_clean_param_name(p, "php") for p in _split_params(m.group(2))) if a]
        brace_idx = m.end() - 1
        end_idx = _find_block_end(cleaned, brace_idx)
        start_idx = _decl_start_idx(cleaned, m.start(), m.end())
        lineno, length, loops, ifs, trys = _extract_body_metrics(cleaned, start_idx, end_idx)
        found[name] = _build_entry(filename, name, args, lineno, length, loops, ifs, trys)
    return sorted(found.values(), key=lambda item: item["importance"], reverse=True)


def _analyze_dart(source: str, filename: str) -> list[dict]:
    cleaned = _strip_comments_keep_lines(source)
    class_names = set(re.findall(r"\bclass\s+([A-Za-z_][A-Za-z0-9_]*)", cleaned))
    pat = re.compile(
        r"^[ \t]*(?:static\s+)?(?:(?:[A-Za-z_][A-Za-z0-9_<>, ?]*)\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)\s*(?:async\s*)?(\{|=>)",
        re.MULTILINE,
    )
    found: dict[str, dict] = {}
    for m in pat.finditer(cleaned):
        name = m.group(1)
        if name in _CONTROL_KEYWORDS or name == "main" or name in class_names or name in found:
            continue
        args = [a for a in (_clean_param_name(p, "dart") for p in _split_params(m.group(2))) if a]
        if m.group(3) == "{":
            end_idx = _find_block_end(cleaned, m.end() - 1)
        else:
            semi = cleaned.find(";", m.end())
            end_idx = semi if semi != -1 else m.end()
        start_idx = _decl_start_idx(cleaned, m.start(), m.end())
        lineno, length, loops, ifs, trys = _extract_body_metrics(cleaned, start_idx, end_idx)
        found[name] = _build_entry(filename, name, args, lineno, length, loops, ifs, trys)
    return sorted(found.values(), key=lambda item: item["importance"], reverse=True)


def _analyze_rust(source: str, filename: str) -> list[dict]:
    cleaned = _strip_comments_keep_lines(source, rust_mode=True)
    pat = re.compile(
        r"^[ \t]*(?:(#\[test\]\s*))?(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_][A-Za-z0-9_]*)\s*(?:<[^>]*>)?\s*\(([^)]*)\)\s*(?:->\s*[^\{]+)?\{",
        re.MULTILINE,
    )
    found: dict[str, dict] = {}
    for m in pat.finditer(cleaned):
        is_test = bool(m.group(1))
        name = m.group(2)
        if is_test or name == "main" or name.startswith("test_") or name in _CONTROL_KEYWORDS or name in found:
            continue
        args = [a for a in (_clean_param_name(p, "rust") for p in _split_params(m.group(3))) if a]
        brace_idx = m.end() - 1
        end_idx = _find_block_end(cleaned, brace_idx)
        start_idx = _decl_start_idx(cleaned, m.start(), m.end())
        lineno, length, loops, ifs, trys = _extract_body_metrics(cleaned, start_idx, end_idx)
        found[name] = _build_entry(filename, name, args, lineno, length, loops, ifs, trys)
    return sorted(found.values(), key=lambda item: item["importance"], reverse=True)


def analyze_source(source: str, filename: str, language: str = "python") -> list[dict]:
    """Point d'entree unifie d'analyse statique pour les 6 langages CodeCheck."""
    if not source or not source.strip():
        return []
    lang = normalize_language(language)
    if lang == "python":
        return analyze_python_source(source, filename)
    if lang == "javascript":
        return _analyze_javascript(source, filename)
    if lang == "java":
        return _analyze_java(source, filename)
    if lang == "php":
        return _analyze_php(source, filename)
    if lang == "dart":
        return _analyze_dart(source, filename)
    if lang == "rust":
        return _analyze_rust(source, filename)
    return []
