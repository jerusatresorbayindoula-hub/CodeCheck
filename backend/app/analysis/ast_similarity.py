"""Analyse et comparaison structurelle de codes Python via l'AST standard.

Module autonome, 100 % deterministe, sans dependance externe et sans execution
du code etudiant (`ast.parse` uniquement).
- Ignore naturellement les commentaires (absents de l'AST), les docstrings
  initiales ainsi que les imports inutilises.
- Normalise de facon canonique par portee lexicale :
  - les variables/parametres (`v1`, `v2`, ...), y compris lorsqu'une variable
    locale porte le nom d'un builtin Python assigne (`sum = 0`, `list = []`, ...),
  - les fonctions/methodes (`fn1`, `fn2`, ...) et classes (`cls1`, `cls2`, ...),
    y compris les appels recursifs,
  - les alias d'import (`imp1`, `imp2`, ...).
- Prend en charge `match/case`, `global`, `nonlocal`, `NamedExpr` (`:=`) et
  l'evaluation des valeurs par defaut des parametres dans la portee englobante.
- Produit `normalized_representation` (`ast.dump`) et `tokens` depuis le meme
  AST normalise.
- Calcule un score de similarite structurelle compris entre 0.0 et 100.0 % et
  signale les paires >= seuil configurable (85.0 % par defaut).
"""

from __future__ import annotations

import ast
import difflib
import math
from collections import Counter
from dataclasses import dataclass
from typing import Mapping

DEFAULT_SIMILARITY_THRESHOLD = 85.0
_DEFAULT_KGRAM_SIZE = 3


@dataclass(frozen=True)
class ASTAnalysisResult:
    """Resultat de la normalisation AST d'un code source Python."""

    valid: bool
    error: str | None = None
    normalized_representation: str = ""
    tokens: tuple[str, ...] = ()
    node_count: int = 0
    variables_normalized: int = 0


@dataclass(frozen=True)
class ASTSimilarityResult:
    """Resultat de la comparaison structurelle entre deux codes Python."""

    similarity: float
    threshold: float
    is_similar: bool
    valid: bool
    error: str | None = None
    normalized_a: str = ""
    normalized_b: str = ""
    node_count_a: int = 0
    node_count_b: int = 0


def _strip_leading_docstring(body: list[ast.stmt]) -> list[ast.stmt]:
    """Supprime la docstring initiale d'un module, d'une fonction ou d'une classe."""
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        return body[1:]
    return body


class _Scope:
    """Portee lexicale pour un renommage canonique local des identifiants."""

    def __init__(self, kind: str, parent: _Scope | None = None) -> None:
        self.kind = kind  # "module" | "function" | "class" | "comprehension"
        self.parent = parent
        self.mapping: dict[str, str] = {}
        self.counters: dict[str, int] = {}
        self.declared_globals: set[str] = set()
        self.declared_nonlocals: set[str] = set()

    def define(self, name: str, prefix: str = "v") -> str:
        if name not in self.mapping:
            next_idx = self.counters.get(prefix, 0) + 1
            self.counters[prefix] = next_idx
            self.mapping[name] = f"{prefix}{next_idx}"
        return self.mapping[name]

    @property
    def total_defined(self) -> int:
        return sum(self.counters.values())


class _ASTNormalizer(ast.NodeTransformer):
    """Normalise un AST Python en respectant strictement les portees lexicales."""

    def __init__(self) -> None:
        self._scopes: list[_Scope] = [_Scope(kind="module")]
        self.variables_normalized = 0

    @property
    def _module_scope(self) -> _Scope:
        return self._scopes[0]

    @property
    def _current(self) -> _Scope:
        return self._scopes[-1]

    def _push_scope(self, kind: str) -> None:
        self._scopes.append(_Scope(kind=kind, parent=self._current))

    def _pop_scope(self) -> None:
        scope = self._scopes.pop()
        self.variables_normalized += scope.total_defined

    def _nearest_non_comprehension_scope(self) -> _Scope:
        for scope in reversed(self._scopes):
            if scope.kind != "comprehension":
                return scope
        return self._module_scope

    def _nearest_enclosing_function_scope(self) -> _Scope | None:
        # Ignore la portee courante et les portees de classe (non lexicales pour les methodes).
        for scope in reversed(self._scopes[:-1]):
            if scope.kind == "function":
                return scope
        return None

    def _resolve_target_scope_for_binding(self, name: str, *, for_walrus: bool = False) -> _Scope:
        if for_walrus:
            target = self._nearest_non_comprehension_scope()
        else:
            target = self._current

        if name in target.declared_globals:
            return self._module_scope
        if name in target.declared_nonlocals:
            enclosing_fn = self._nearest_enclosing_function_scope()
            if enclosing_fn is not None:
                return enclosing_fn
        return target

    def _bind(self, name: str, *, prefix: str = "v", for_walrus: bool = False) -> str:
        target_scope = self._resolve_target_scope_for_binding(name, for_walrus=for_walrus)
        return target_scope.define(name, prefix=prefix)

    def _lookup_or_keep(self, name: str) -> str:
        current = self._current
        if name in current.declared_globals:
            return self._module_scope.mapping.get(name, name)
        if name in current.declared_nonlocals:
            enclosing_fn = self._nearest_enclosing_function_scope()
            if enclosing_fn is not None and name in enclosing_fn.mapping:
                return enclosing_fn.mapping[name]

        # Recherche lexicale : en Python, une portee de classe n'englobe pas ses methodes.
        skip_class_scopes = current.kind != "class"
        if name in current.mapping:
            return current.mapping[name]
        for scope in reversed(self._scopes[:-1]):
            if scope.kind == "class" and skip_class_scopes:
                continue
            if name in scope.mapping:
                return scope.mapping[name]
            skip_class_scopes = True
        return name

    def _bind_target_names(self, target: ast.AST, *, for_walrus: bool = False) -> None:
        if isinstance(target, ast.Name):
            self._bind(target.id, for_walrus=for_walrus)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._bind_target_names(elt, for_walrus=for_walrus)
        elif isinstance(target, ast.Starred):
            self._bind_target_names(target.value, for_walrus=for_walrus)

    def _register_direct_definitions(self, body: list[ast.stmt], scope: _Scope) -> None:
        """Pre-enregistre uniquement les defs/classes directes d'une portee (supporte la recursion
        et les appels mutuels sans jamais fuiter dans les autres portees)."""
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scope.define(stmt.name, prefix="fn")
            elif isinstance(stmt, ast.ClassDef):
                scope.define(stmt.name, prefix="cls")

    def normalize(self, tree: ast.Module) -> ast.Module:
        tree.body = _strip_leading_docstring(tree.body)
        # Pre-enregistre uniquement le niveau module (tree.body), jamais via ast.walk().
        self._register_direct_definitions(tree.body, self._module_scope)
        normalized = self.visit(tree)
        normalized = _prune_unused_imports(normalized)
        ast.fix_missing_locations(normalized)
        self.variables_normalized += self._module_scope.total_defined
        return normalized

    def visit_Module(self, node: ast.Module) -> ast.Module:
        node.body = [self.visit(stmt) for stmt in node.body]
        return node

    def visit_Import(self, node: ast.Import) -> ast.Import:
        for alias in node.names:
            if alias.asname is not None:
                alias.asname = self._bind(alias.asname, prefix="imp")
        return node

    def visit_ImportFrom(self, node: ast.ImportFrom) -> ast.ImportFrom:
        for alias in node.names:
            if alias.name == "*":
                continue
            if alias.asname is not None:
                alias.asname = self._bind(alias.asname, prefix="imp")
        return node

    def visit_Global(self, node: ast.Global) -> ast.Global:
        mapped_names: list[str] = []
        for name in node.names:
            self._current.declared_globals.add(name)
            mapped_names.append(self._module_scope.define(name, prefix="v"))
        node.names = mapped_names
        return node

    def visit_Nonlocal(self, node: ast.Nonlocal) -> ast.Nonlocal:
        mapped_names: list[str] = []
        enclosing_fn = self._nearest_enclosing_function_scope()
        for name in node.names:
            self._current.declared_nonlocals.add(name)
            if enclosing_fn is not None:
                mapped_names.append(enclosing_fn.define(name, prefix="v"))
            else:
                mapped_names.append(name)
        node.names = mapped_names
        return node

    def _visit_enclosing_signature_exprs(self, args: ast.arguments) -> None:
        """Evalue les defaults et annotations des parametres dans la portee englobante."""
        for arg in list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs):
            if arg.annotation is not None:
                arg.annotation = self.visit(arg.annotation)
        if args.vararg is not None and args.vararg.annotation is not None:
            args.vararg.annotation = self.visit(args.vararg.annotation)
        if args.kwarg is not None and args.kwarg.annotation is not None:
            args.kwarg.annotation = self.visit(args.kwarg.annotation)
        args.defaults = [self.visit(d) for d in args.defaults]
        args.kw_defaults = [
            self.visit(d) if d is not None else None for d in args.kw_defaults
        ]

    def _bind_argument_names(self, args: ast.arguments) -> None:
        for arg in list(args.posonlyargs) + list(args.args):
            arg.arg = self._bind(arg.arg, prefix="v")
        if args.vararg is not None:
            args.vararg.arg = self._bind(args.vararg.arg, prefix="v")
        for arg in args.kwonlyargs:
            arg.arg = self._bind(arg.arg, prefix="v")
        if args.kwarg is not None:
            args.kwarg.arg = self._bind(args.kwarg.arg, prefix="v")

    def _visit_function(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef
    ) -> ast.FunctionDef | ast.AsyncFunctionDef:
        # Enregistre le nom dans la portee englobante avant le corps (recursion).
        node.name = self._bind(node.name, prefix="fn")
        node.decorator_list = [self.visit(d) for d in node.decorator_list]
        node.returns = self.visit(node.returns) if node.returns is not None else None
        # En Python, les valeurs par defaut et annotations s'evaluent hors de la fonction.
        self._visit_enclosing_signature_exprs(node.args)
        node.body = _strip_leading_docstring(node.body)

        self._push_scope(kind="function")
        try:
            self._bind_argument_names(node.args)
            self._register_direct_definitions(node.body, self._current)
            node.body = [self.visit(stmt) for stmt in node.body]
        finally:
            self._pop_scope()
        return node

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.FunctionDef:
        return self._visit_function(node)  # type: ignore[return-value]

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> ast.AsyncFunctionDef:
        return self._visit_function(node)  # type: ignore[return-value]

    def visit_Lambda(self, node: ast.Lambda) -> ast.Lambda:
        # Les valeurs par defaut d'une lambda s'evaluent aussi dans la portee englobante.
        self._visit_enclosing_signature_exprs(node.args)
        self._push_scope(kind="function")
        try:
            self._bind_argument_names(node.args)
            node.body = self.visit(node.body)
        finally:
            self._pop_scope()
        return node

    def visit_ClassDef(self, node: ast.ClassDef) -> ast.ClassDef:
        node.name = self._bind(node.name, prefix="cls")
        node.decorator_list = [self.visit(d) for d in node.decorator_list]
        node.bases = [self.visit(b) for b in node.bases]
        node.keywords = [self.visit(k) for k in node.keywords]
        node.body = _strip_leading_docstring(node.body)
        self._push_scope(kind="class")
        try:
            self._register_direct_definitions(node.body, self._current)
            node.body = [self.visit(stmt) for stmt in node.body]
        finally:
            self._pop_scope()
        return node

    def visit_Assign(self, node: ast.Assign) -> ast.Assign:
        node.value = self.visit(node.value)
        for target in node.targets:
            self._bind_target_names(target)
        node.targets = [self.visit(t) for t in node.targets]
        return node

    def visit_AnnAssign(self, node: ast.AnnAssign) -> ast.AnnAssign:
        if node.value is not None:
            node.value = self.visit(node.value)
        self._bind_target_names(node.target)
        node.target = self.visit(node.target)
        node.annotation = self.visit(node.annotation)
        return node

    def visit_AugAssign(self, node: ast.AugAssign) -> ast.AugAssign:
        node.value = self.visit(node.value)
        self._bind_target_names(node.target)
        node.target = self.visit(node.target)
        return node

    def visit_NamedExpr(self, node: ast.NamedExpr) -> ast.NamedExpr:
        node.value = self.visit(node.value)
        self._bind_target_names(node.target, for_walrus=True)
        if isinstance(node.target, ast.Name):
            target_scope = self._resolve_target_scope_for_binding(
                node.target.id, for_walrus=True
            )
            node.target.id = target_scope.mapping.get(node.target.id, node.target.id)
        else:
            node.target = self.visit(node.target)
        return node

    def visit_For(self, node: ast.For) -> ast.For:
        node.iter = self.visit(node.iter)
        self._bind_target_names(node.target)
        node.target = self.visit(node.target)
        node.body = [self.visit(s) for s in node.body]
        node.orelse = [self.visit(s) for s in node.orelse]
        return node

    def visit_AsyncFor(self, node: ast.AsyncFor) -> ast.AsyncFor:
        node.iter = self.visit(node.iter)
        self._bind_target_names(node.target)
        node.target = self.visit(node.target)
        node.body = [self.visit(s) for s in node.body]
        node.orelse = [self.visit(s) for s in node.orelse]
        return node

    def visit_With(self, node: ast.With) -> ast.With:
        for item in node.items:
            item.context_expr = self.visit(item.context_expr)
            if item.optional_vars is not None:
                self._bind_target_names(item.optional_vars)
                item.optional_vars = self.visit(item.optional_vars)
        node.body = [self.visit(s) for s in node.body]
        return node

    def visit_AsyncWith(self, node: ast.AsyncWith) -> ast.AsyncWith:
        for item in node.items:
            item.context_expr = self.visit(item.context_expr)
            if item.optional_vars is not None:
                self._bind_target_names(item.optional_vars)
                item.optional_vars = self.visit(item.optional_vars)
        node.body = [self.visit(s) for s in node.body]
        return node

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> ast.ExceptHandler:
        node.type = self.visit(node.type) if node.type is not None else None
        if node.name is not None:
            node.name = self._bind(node.name, prefix="v")
        node.body = [self.visit(s) for s in node.body]
        return node

    def visit_MatchAs(self, node: ast.MatchAs) -> ast.MatchAs:
        if node.pattern is not None:
            node.pattern = self.visit(node.pattern)
        if node.name is not None:
            node.name = self._bind(node.name, prefix="v")
        return node

    def visit_MatchStar(self, node: ast.MatchStar) -> ast.MatchStar:
        if node.name is not None:
            node.name = self._bind(node.name, prefix="v")
        return node

    def visit_MatchMapping(self, node: ast.MatchMapping) -> ast.MatchMapping:
        node.keys = [self.visit(k) for k in node.keys]
        node.patterns = [self.visit(p) for p in node.patterns]
        if node.rest is not None:
            node.rest = self._bind(node.rest, prefix="v")
        return node

    def _visit_comprehension_node(
        self, node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp
    ) -> ast.AST:
        self._push_scope(kind="comprehension")
        try:
            new_gens: list[ast.comprehension] = []
            for gen in node.generators:
                gen.iter = self.visit(gen.iter)
                self._bind_target_names(gen.target)
                gen.target = self.visit(gen.target)
                gen.ifs = [self.visit(cond) for cond in gen.ifs]
                new_gens.append(gen)
            node.generators = new_gens
            if isinstance(node, ast.DictComp):
                node.key = self.visit(node.key)
                node.value = self.visit(node.value)
            else:
                node.elt = self.visit(node.elt)
        finally:
            self._pop_scope()
        return node

    def visit_ListComp(self, node: ast.ListComp) -> ast.AST:
        return self._visit_comprehension_node(node)

    def visit_SetComp(self, node: ast.SetComp) -> ast.AST:
        return self._visit_comprehension_node(node)

    def visit_DictComp(self, node: ast.DictComp) -> ast.AST:
        return self._visit_comprehension_node(node)

    def visit_GeneratorExp(self, node: ast.GeneratorExp) -> ast.AST:
        return self._visit_comprehension_node(node)

    def visit_Name(self, node: ast.Name) -> ast.Name:
        if isinstance(node.ctx, ast.Store):
            node.id = self._bind(node.id, prefix="v")
        else:
            node.id = self._lookup_or_keep(node.id)
        return node


def _collect_loaded_names(tree: ast.AST) -> set[str]:
    """Collecte tous les identifiants `ast.Name` effectivement utilises dans l'arbre."""
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used.add(node.id)
    return used


def _prune_unused_imports(tree: ast.Module) -> ast.Module:
    """Supprime les alias/instructions d'import inutilises afin d'eviter qu'ils ne gonflent le score."""
    used_names = _collect_loaded_names(tree)

    class _UnusedImportPruner(ast.NodeTransformer):
        def visit_Import(self, node: ast.Import) -> ast.AST | None:
            kept = [
                alias
                for alias in node.names
                if (alias.asname or alias.name.split(".")[0]) in used_names
            ]
            if not kept:
                return None
            node.names = kept
            return node

        def visit_ImportFrom(self, node: ast.ImportFrom) -> ast.AST | None:
            kept = [
                alias
                for alias in node.names
                if alias.name == "*" or (alias.asname or alias.name) in used_names
            ]
            if not kept:
                return None
            node.names = kept
            return node

    return _UnusedImportPruner().visit(tree)  # type: ignore[return-value]


def _extract_structural_tokens(node: ast.AST) -> list[str]:
    """Construit une sequence plate de jetons structurels fidele a l'AST normalise."""
    tokens: list[str] = []

    def _walk(current: ast.AST) -> None:
        node_type = type(current).__name__
        if isinstance(current, ast.Name):
            ctx = type(current.ctx).__name__
            tokens.append(f"Name:{current.id}:{ctx}")
            return
        if isinstance(current, ast.arg):
            tokens.append(f"arg:{current.arg}")
            if current.annotation is not None:
                _walk(current.annotation)
            return
        if isinstance(current, ast.Constant):
            tokens.append(f"Constant:{current.value!r}")
            return
        if isinstance(current, ast.Attribute):
            tokens.append(f"Attribute:{current.attr}:{type(current.ctx).__name__}")
            _walk(current.value)
            return
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            tokens.append(f"{node_type}:{current.name}")
            for child in ast.iter_child_nodes(current):
                _walk(child)
            return
        if isinstance(current, ast.keyword):
            tokens.append(f"keyword:{current.arg}")
            _walk(current.value)
            return
        if isinstance(current, ast.alias):
            tokens.append(f"alias:{current.name}:{current.asname or ''}")
            return
        if isinstance(current, ast.ExceptHandler):
            tokens.append(f"ExceptHandler:{current.name or 'anon'}")
            for child in ast.iter_child_nodes(current):
                _walk(child)
            return
        if isinstance(current, (ast.Global, ast.Nonlocal)):
            tokens.append(f"{node_type}:{','.join(current.names)}")
            return
        if isinstance(current, (ast.MatchAs, ast.MatchStar)):
            tokens.append(f"{node_type}:{current.name or ''}")
            for child in ast.iter_child_nodes(current):
                _walk(child)
            return
        if isinstance(current, ast.MatchMapping):
            tokens.append(f"{node_type}:{current.rest or ''}")
            for child in ast.iter_child_nodes(current):
                _walk(child)
            return

        tokens.append(node_type)
        for child in ast.iter_child_nodes(current):
            _walk(child)

    _walk(node)
    return tokens


def _validate_threshold(threshold: float) -> float:
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise ValueError("Le seuil de similarité doit être un nombre entre 0 et 100.")
    value = float(threshold)
    if not math.isfinite(value) or value < 0.0 or value > 100.0:
        raise ValueError("Le seuil de similarité doit être un nombre fini compris entre 0 et 100.")
    return value


def _compute_token_similarity(tokens_a: tuple[str, ...], tokens_b: tuple[str, ...]) -> float:
    """Calcule une similarite deterministe entre 0 et 100 % sur les sequences structurelles.

    Utilise le coefficient de Sorensen-Dice sur les multiensembles de k-grammes
    structurels (k=3), avec repli sur SequenceMatcher pour les tres petits codes.
    """
    if not tokens_a or not tokens_b:
        return 0.0
    if tokens_a == tokens_b:
        return 100.0

    k = _DEFAULT_KGRAM_SIZE
    if len(tokens_a) < k or len(tokens_b) < k:
        ratio = difflib.SequenceMatcher(None, tokens_a, tokens_b).ratio()
        return round(ratio * 100.0, 2)

    ngrams_a = Counter(tokens_a[i : i + k] for i in range(len(tokens_a) - k + 1))
    ngrams_b = Counter(tokens_b[i : i + k] for i in range(len(tokens_b) - k + 1))
    overlap = sum((ngrams_a & ngrams_b).values())
    total = sum(ngrams_a.values()) + sum(ngrams_b.values())
    if total == 0:
        return 0.0
    return round((2.0 * overlap / total) * 100.0, 2)


def normalize_python_ast(source: str) -> ASTAnalysisResult:
    """Analyse et normalise un code Python sans jamais l'executer."""
    if not isinstance(source, str):
        return ASTAnalysisResult(valid=False, error="Le code source doit être une chaîne de caractères.")
    if not source.strip():
        return ASTAnalysisResult(valid=False, error="Code Python vide.")

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        line = f" ligne {exc.lineno}" if exc.lineno else ""
        return ASTAnalysisResult(
            valid=False,
            error=f"Erreur de syntaxe Python{line} : {exc.msg}",
        )
    except (ValueError, TypeError) as exc:
        return ASTAnalysisResult(
            valid=False,
            error=f"Code Python impossible à analyser : {exc}",
        )
    except RecursionError:
        return ASTAnalysisResult(
            valid=False,
            error="Code Python trop profondément imbriqué pour être analysé.",
        )

    normalizer = _ASTNormalizer()
    normalized_tree = normalizer.normalize(tree)
    if not normalized_tree.body:
        return ASTAnalysisResult(
            valid=False,
            error="Code Python sans instruction analysable (commentaires, docstrings ou imports inutilisés uniquement).",
        )

    tokens = tuple(_extract_structural_tokens(normalized_tree))
    normalized_dump = ast.dump(normalized_tree, include_attributes=False)
    node_count = sum(1 for _ in ast.walk(normalized_tree))

    return ASTAnalysisResult(
        valid=True,
        error=None,
        normalized_representation=normalized_dump,
        tokens=tokens,
        node_count=node_count,
        variables_normalized=normalizer.variables_normalized,
    )


def compare_python_sources(
    source_a: str,
    source_b: str,
    threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
) -> ASTSimilarityResult:
    """Compare deux codes Python et retourne un score de similarite structurelle (0-100 %)."""
    validated_threshold = _validate_threshold(threshold)

    analysis_a = normalize_python_ast(source_a)
    analysis_b = normalize_python_ast(source_b)

    if not analysis_a.valid or not analysis_b.valid:
        errors = []
        if not analysis_a.valid and analysis_a.error:
            errors.append(f"Source A : {analysis_a.error}")
        if not analysis_b.valid and analysis_b.error:
            errors.append(f"Source B : {analysis_b.error}")
        return ASTSimilarityResult(
            similarity=0.0,
            threshold=validated_threshold,
            is_similar=False,
            valid=False,
            error=" | ".join(errors) or "Code Python invalide.",
            normalized_a=analysis_a.normalized_representation,
            normalized_b=analysis_b.normalized_representation,
            node_count_a=analysis_a.node_count,
            node_count_b=analysis_b.node_count,
        )

    similarity = _compute_token_similarity(analysis_a.tokens, analysis_b.tokens)
    return ASTSimilarityResult(
        similarity=similarity,
        threshold=validated_threshold,
        is_similar=similarity >= validated_threshold,
        valid=True,
        error=None,
        normalized_a=analysis_a.normalized_representation,
        normalized_b=analysis_b.normalized_representation,
        node_count_a=analysis_a.node_count,
        node_count_b=analysis_b.node_count,
    )


def find_similar_pairs(
    sources_by_id: Mapping[str, str],
    threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
) -> list[dict]:
    """Compare toutes les paires distinctes et retourne celles dont la similarite >= seuil."""
    validated_threshold = _validate_threshold(threshold)
    ids = list(sources_by_id.keys())
    analyses = {item_id: normalize_python_ast(sources_by_id[item_id]) for item_id in ids}

    flagged: list[dict] = []
    for i in range(len(ids)):
        id_a = ids[i]
        a = analyses[id_a]
        if not a.valid:
            continue
        for j in range(i + 1, len(ids)):
            id_b = ids[j]
            b = analyses[id_b]
            if not b.valid:
                continue
            score = _compute_token_similarity(a.tokens, b.tokens)
            if score >= validated_threshold:
                flagged.append(
                    {
                        "id_a": id_a,
                        "id_b": id_b,
                        "similarity": score,
                        "threshold": validated_threshold,
                        "is_similar": True,
                    }
                )

    flagged.sort(key=lambda item: item["similarity"], reverse=True)
    return flagged
