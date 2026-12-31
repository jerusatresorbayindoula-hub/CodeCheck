import pytest

from app.analysis.ast_similarity import (
    DEFAULT_SIMILARITY_THRESHOLD,
    compare_python_sources,
    find_similar_pairs,
    normalize_python_ast,
)


def test_identical_codes_score_100_percent():
    code = (
        "def moyenne(notes):\n"
        "    if not notes:\n"
        "        raise ValueError('Liste vide')\n"
        "    total = 0\n"
        "    for n in notes:\n"
        "        total += n\n"
        "    return total / len(notes)\n"
    )
    res = compare_python_sources(code, code)

    assert res.valid is True
    assert res.error is None
    assert res.similarity == 100.0
    assert res.threshold == DEFAULT_SIMILARITY_THRESHOLD == 85.0
    assert res.is_similar is True
    assert res.node_count_a == res.node_count_b > 0
    assert res.normalized_a == res.normalized_b


def test_renamed_variables_and_function_are_detected_as_similar():
    code_a = (
        "def moyenne(notes):\n"
        "    if not notes:\n"
        "        raise ValueError('Liste vide')\n"
        "    total = 0\n"
        "    for note in notes:\n"
        "        total += note\n"
        "    return total / len(notes)\n"
    )
    code_b = (
        "def calcul_moy(valeurs):\n"
        "    if not valeurs:\n"
        "        raise ValueError('Liste vide')\n"
        "    somme = 0\n"
        "    for x in valeurs:\n"
        "        somme += x\n"
        "    return somme / len(valeurs)\n"
    )
    res = compare_python_sources(code_a, code_b)

    assert res.valid is True
    assert res.similarity == 100.0
    assert res.is_similar is True
    assert res.normalized_a == res.normalized_b
    assert "moyenne" not in res.normalized_a
    assert "calcul_moy" not in res.normalized_b


def test_builtin_shadowing_local_variable_is_normalized():
    # Cas issu de la revue (donnait 21.43 % avant correction)
    code_a = (
        "def f(notes):\n"
        "    sum = 0\n"
        "    for n in notes:\n"
        "        sum += n\n"
        "    return sum\n"
    )
    code_b = (
        "def g(vals):\n"
        "    total = 0\n"
        "    for v in vals:\n"
        "        total += v\n"
        "    return total\n"
    )
    res = compare_python_sources(code_a, code_b)

    assert res.valid is True
    assert res.similarity == 100.0
    assert res.is_similar is True
    assert res.normalized_a == res.normalized_b


def test_method_name_does_not_block_local_variable_normalization():
    # Cas issu de la revue (donnait 65.00 % avant correction)
    code_a = (
        "class C:\n"
        "    def total(self):\n"
        "        return 0\n"
        "def f(notes):\n"
        "    total = 0\n"
        "    for n in notes:\n"
        "        total += n\n"
        "    return total\n"
    )
    code_b = (
        "class D:\n"
        "    def somme(self):\n"
        "        return 0\n"
        "def g(notes):\n"
        "    somme = 0\n"
        "    for n in notes:\n"
        "        somme += n\n"
        "    return somme\n"
    )
    res = compare_python_sources(code_a, code_b)

    assert res.valid is True
    assert res.similarity == 100.0
    assert res.is_similar is True
    assert res.normalized_a == res.normalized_b


def test_recursive_function_renaming_is_normalized():
    # Cas issu de la revue (donnait 84.21 % avant correction)
    code_a = (
        "def fact(n):\n"
        "    if n <= 1:\n"
        "        return 1\n"
        "    return n * fact(n - 1)\n"
    )
    code_b = (
        "def factorielle(x):\n"
        "    if x <= 1:\n"
        "        return 1\n"
        "    return x * factorielle(x - 1)\n"
    )
    res = compare_python_sources(code_a, code_b)

    assert res.valid is True
    assert res.similarity == 100.0
    assert res.is_similar is True
    assert res.normalized_a == res.normalized_b


def test_renamed_import_aliases_are_normalized():
    # Cas issu de la revue (donnait 47.62 % avant correction)
    code_a = (
        "import math as m\n"
        "def f(x):\n"
        "    return m.sqrt(x) + m.ceil(x) + m.floor(x)\n"
    )
    code_b = (
        "import math as maths\n"
        "def g(y):\n"
        "    return maths.sqrt(y) + maths.ceil(y) + maths.floor(y)\n"
    )
    res = compare_python_sources(code_a, code_b)

    assert res.valid is True
    assert res.similarity == 100.0
    assert res.is_similar is True
    assert res.normalized_a == res.normalized_b


def test_unused_shared_imports_do_not_inflate_similarity():
    # Cas issu de la revue (passait a 81.82 % avec les imports inutilises)
    code_with_imports_a = (
        "import math\n"
        "import os\n"
        "def f(x):\n"
        "    return x + 1\n"
    )
    code_with_imports_b = (
        "import math\n"
        "import os\n"
        "def g(y):\n"
        "    return y * 2\n"
    )
    code_plain_a = "def f(x):\n    return x + 1\n"
    code_plain_b = "def g(y):\n    return y * 2\n"

    res_with_imports = compare_python_sources(code_with_imports_a, code_with_imports_b)
    res_plain = compare_python_sources(code_plain_a, code_plain_b)

    assert res_with_imports.valid is True
    assert res_with_imports.similarity == res_plain.similarity
    assert res_with_imports.is_similar is False

    # Un fichier ne contenant que des imports inutilises est traite comme non analysable
    only_imports = normalize_python_ast("import math\nimport os\n")
    assert only_imports.valid is False


def test_match_case_variables_are_normalized():
    code_a = (
        "def analyser(valeur):\n"
        "    match valeur:\n"
        "        case (x, y):\n"
        "            return x + y\n"
        "        case [premiere, *reste]:\n"
        "            return premiere + len(reste)\n"
        "        case {'cle': val, **autres}:\n"
        "            return val + len(autres)\n"
        "        case autre:\n"
        "            return autre\n"
    )
    code_b = (
        "def inspecter(donnee):\n"
        "    match donnee:\n"
        "        case (a, b):\n"
        "            return a + b\n"
        "        case [tete, *queue]:\n"
        "            return tete + len(queue)\n"
        "        case {'cle': v, **extra}:\n"
        "            return v + len(extra)\n"
        "        case fallback:\n"
        "            return fallback\n"
    )
    res = compare_python_sources(code_a, code_b)

    assert res.valid is True
    assert res.similarity == 100.0
    assert res.is_similar is True
    assert res.normalized_a == res.normalized_b


def test_global_nonlocal_and_walrus_in_comprehension():
    code_gn_a = (
        "compteur = 0\n"
        "def externe(depart):\n"
        "    total = depart\n"
        "    def interne(pas):\n"
        "        global compteur\n"
        "        nonlocal total\n"
        "        compteur += pas\n"
        "        total += pas\n"
        "        return total + compteur\n"
        "    return interne\n"
    )
    code_gn_b = (
        "nb = 0\n"
        "def outer(init):\n"
        "    acc = init\n"
        "    def inner(delta):\n"
        "        global nb\n"
        "        nonlocal acc\n"
        "        nb += delta\n"
        "        acc += delta\n"
        "        return acc + nb\n"
        "    return inner\n"
    )
    res_gn = compare_python_sources(code_gn_a, code_gn_b)
    assert res_gn.valid is True
    assert res_gn.similarity == 100.0
    assert res_gn.normalized_a == res_gn.normalized_b

    code_walrus_a = (
        "def f(xs):\n"
        "    ys = [y for x in xs if (y := x * 2) > 0]\n"
        "    return y\n"
    )
    code_walrus_b = (
        "def g(items):\n"
        "    res = [v for u in items if (v := u * 2) > 0]\n"
        "    return v\n"
    )
    res_walrus = compare_python_sources(code_walrus_a, code_walrus_b)
    assert res_walrus.valid is True
    assert res_walrus.similarity == 100.0
    assert res_walrus.normalized_a == res_walrus.normalized_b


def test_parameter_defaults_are_evaluated_in_enclosing_scope():
    # `b=a` reference `a` global (v2), et non le parametre local `a` (v1).
    source_shadow = (
        "z = 99\n"
        "a = 10\n"
        "def f(a, b=a):\n"
        "    return a, b\n"
    )
    source_explicit = (
        "p = 99\n"
        "q = 10\n"
        "def g(x, y=q):\n"
        "    return x, y\n"
    )
    res = compare_python_sources(source_shadow, source_explicit)
    assert res.valid is True
    assert res.similarity == 100.0
    assert res.normalized_a == res.normalized_b

    parsed = normalize_python_ast(source_shadow)
    assert parsed.valid is True
    assert "defaults=[Name(id='v2', ctx=Load())]" in parsed.normalized_representation


def test_class_attribute_does_not_shadow_global_inside_method():
    source_a = (
        "g1 = 1\n"
        "g2 = 2\n"
        "class C:\n"
        "    g2 = 99\n"
        "    def m(self):\n"
        "        return g2\n"
    )
    source_b = (
        "a = 1\n"
        "b = 2\n"
        "class K:\n"
        "    attr = 99\n"
        "    def method(self):\n"
        "        return b\n"
    )
    res = compare_python_sources(source_a, source_b)
    assert res.valid is True
    assert res.similarity == 100.0
    assert res.normalized_a == res.normalized_b


def test_structurally_different_codes_have_low_similarity():
    code_loop = (
        "def moyenne(notes):\n"
        "    if not notes:\n"
        "        raise ValueError('Liste vide')\n"
        "    total = 0\n"
        "    for n in notes:\n"
        "        total += n\n"
        "    return total / len(notes)\n"
    )
    code_builtin = (
        "def filtrer_valides(notes):\n"
        "    return [n for n in notes if 0 <= n <= 20]\n"
    )
    res = compare_python_sources(code_loop, code_builtin)

    assert res.valid is True
    assert res.similarity < 85.0
    assert res.is_similar is False


def test_same_problem_different_algorithm_is_below_threshold():
    code_loop = (
        "def moyenne(notes):\n"
        "    total = 0\n"
        "    compteur = 0\n"
        "    for n in notes:\n"
        "        if n is not None:\n"
        "            total += n\n"
        "            compteur += 1\n"
        "    if compteur == 0:\n"
        "        raise ValueError('Aucune note')\n"
        "    return total / compteur\n"
    )
    code_comprehension = (
        "def moyenne(notes):\n"
        "    valides = list(filter(lambda v: v is not None, notes))\n"
        "    return sum(valides) / len(valides) if valides else 0.0\n"
    )
    res = compare_python_sources(code_loop, code_comprehension)

    assert res.valid is True
    assert res.similarity < 85.0
    assert res.is_similar is False


def test_comments_and_docstrings_do_not_change_similarity():
    code_clean = (
        "def filtrer(valeurs):\n"
        "    resultat = []\n"
        "    for v in valeurs:\n"
        "        if 0 <= v <= 20:\n"
        "            resultat.append(v)\n"
        "    return resultat\n"
    )
    code_commented = (
        "# Entete de fichier ajoute par l'etudiant\n"
        "def filtrer(valeurs):\n"
        '    """Garde uniquement les notes valides entre 0 et 20."""\n'
        "    resultat = []  # liste de sortie\n"
        "    # parcours complet\n"
        "    for v in valeurs:\n"
        "        if 0 <= v <= 20:\n"
        "            resultat.append(v)  # ajout\n"
        "    return resultat\n"
    )
    res = compare_python_sources(code_clean, code_commented)

    assert res.valid is True
    assert res.similarity == 100.0
    assert res.is_similar is True


def test_invalid_or_empty_python_codes_are_handled_gracefully():
    valid_code = "def f(x):\n    return x + 1\n"
    broken_code = "def casser(x)\n    return x\n"
    comments_only = "# juste un commentaire\n# rien d'autre\n"
    null_byte_code = "def f(x):\n    return x\x00\n"

    res_broken = compare_python_sources(valid_code, broken_code)
    assert res_broken.valid is False
    assert res_broken.is_similar is False
    assert res_broken.similarity == 0.0
    assert res_broken.error is not None and "syntaxe" in res_broken.error.lower()

    res_empty = compare_python_sources("", "")
    assert res_empty.valid is False
    assert res_empty.is_similar is False
    assert res_empty.similarity == 0.0

    res_comments = compare_python_sources(comments_only, comments_only)
    assert res_comments.valid is False
    assert res_comments.is_similar is False
    assert res_comments.similarity == 0.0

    res_null = normalize_python_ast(null_byte_code)
    assert res_null.valid is False
    assert res_null.error is not None

    res_non_str = normalize_python_ast(None)  # type: ignore[arg-type]
    assert res_non_str.valid is False
    assert res_non_str.error is not None

    # Verifie qu'aucun code etudiant n'est execute lors de l'analyse
    side_effect_code = "raise RuntimeError('ne doit jamais etre execute')\n"
    res_safe = normalize_python_ast(side_effect_code)
    assert res_safe.valid is True


def test_threshold_85_and_strict_validation():
    code_a = (
        "def total_valeurs(items):\n"
        "    somme = 0\n"
        "    for element in items:\n"
        "        if element > 0:\n"
        "            somme += element\n"
        "    if somme == 0:\n"
        "        raise ValueError('Vide')\n"
        "    return somme\n"
    )
    code_b = (
        "def total_valeurs(items):\n"
        "    somme = 0\n"
        "    for element in items:\n"
        "        if element >= 0:\n"
        "            somme += element\n"
        "    if somme == 0:\n"
        "        raise ValueError('Vide')\n"
        "    return somme\n"
    )
    res_default = compare_python_sources(code_a, code_b)
    assert res_default.valid is True
    assert 85.0 <= res_default.similarity < 100.0
    assert res_default.is_similar is True

    # Borne exacte : egal au seuil -> True, juste au-dessus -> False
    res_exact = compare_python_sources(code_a, code_b, threshold=res_default.similarity)
    assert res_exact.is_similar is True
    res_above = compare_python_sources(
        code_a, code_b, threshold=round(res_default.similarity + 0.01, 2)
    )
    assert res_above.is_similar is False

    # Seuils invalides : hors bornes, NaN, inf, -inf, booleens
    for bad_threshold in (-1, 101, float("nan"), float("inf"), float("-inf"), True, False):
        with pytest.raises(ValueError):
            compare_python_sources(code_a, code_b, threshold=bad_threshold)  # type: ignore[arg-type]


def test_find_similar_pairs_filters_by_threshold_and_skips_invalid():
    sources = {
        "etu_1": (
            "def f(notes):\n"
            "    total = 0\n"
            "    for n in notes:\n"
            "        total += n\n"
            "    return total\n"
        ),
        "etu_2": (
            "def g(valeurs):\n"
            "    somme = 0\n"
            "    for v in valeurs:\n"
            "        somme += v\n"
            "    return somme\n"
        ),
        "etu_3": "def h(a, b):\n    return a if a > b else b\n",
        "etu_broken": "def oops(:\n    pass\n",
    }
    pairs = find_similar_pairs(sources)

    assert len(pairs) == 1
    assert pairs[0]["id_a"] == "etu_1"
    assert pairs[0]["id_b"] == "etu_2"
    assert pairs[0]["similarity"] == 100.0
    assert pairs[0]["threshold"] == 85.0
    assert pairs[0]["is_similar"] is True

    # Cas limites : dict vide, entree unique, sources toutes invalides
    assert find_similar_pairs({}) == []
    assert find_similar_pairs({"etu_1": sources["etu_1"]}) == []
    assert find_similar_pairs({"bad": "def (:"}) == []
