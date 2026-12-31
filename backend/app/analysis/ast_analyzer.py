# Module d'analyse statique du code Python via le module standard `ast`
# (aucun exec() ni importlib sur l'hote)
import ast


def _extract_arg_names(args: ast.arguments) -> list[str]:
    names = [a.arg for a in args.posonlyargs]
    names.extend(a.arg for a in args.args)
    if args.vararg is not None:
        names.append(f"*{args.vararg.arg}")
    names.extend(a.arg for a in args.kwonlyargs)
    if args.kwarg is not None:
        names.append(f"**{args.kwarg.arg}")
    return names


def analyze_python_source(source: str, filename: str = "stats.py") -> list[dict]:
    if not source.strip():
        return []

    # Laisse remonter SyntaxError pour qu'orchestrator.py passe la soumission en "failed"
    tree = ast.parse(source, filename=filename)

    functions: list[dict] = []
    # B26 : analyse uniquement les fonctions top-level appelables par probe.py (jamais les methodes/imbriquees)
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue

        end_lineno = node.end_lineno if node.end_lineno is not None else node.lineno
        length = max(1, end_lineno - node.lineno + 1)

        loops = 0
        ifs = 0
        trys = 0
        for child in ast.walk(node):
            if isinstance(child, (ast.For, ast.While)):
                loops += 1
            elif isinstance(child, ast.If):
                ifs += 1
            elif isinstance(child, ast.Try):
                trys += 1

        importance = length + loops * 3 + ifs * 2 + trys * 2
        functions.append(
            {
                "file": filename,
                "name": node.name,
                "args": _extract_arg_names(node.args),
                "lineno": node.lineno,
                "length": length,
                "loops": loops,
                "ifs": ifs,
                "trys": trys,
                "importance": importance,
            }
        )

    functions.sort(key=lambda item: item["importance"], reverse=True)
    return functions
