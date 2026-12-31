import hashlib


# Client de secours sans cle API : garantit un fonctionnement 100% fiable hors-ligne
class FallbackLLMClient:
    is_remote_llm: bool = False

    def chat(
        self,
        message: str,
        history: list[dict],
        language: str = "fr",
        tp_context: dict | None = None,
    ) -> str:
        """Réponse de secours explicite lorsque Gemini est indisponible."""
        question = message.strip()
        if language == "en":
            return (
                "The AI tutor is currently in offline mode because Gemini is unreachable. "
                "Please check the Gemini API configuration and try again. "
                f"Your question: {question}"
            )
        if language == "wo":
            return (
                "Ndimbalukaay IA bi du man a jokkoo ak Gemini ci jamono jii. "
                "Seetal configuration Gemini te jéemaat. "
                f"Sa laaj : {question}"
            )
        return (
            "Le Tuteur IA est temporairement en mode hors-ligne car Gemini n'est pas joignable. "
            "Vérifie la configuration GEMINI_API_KEY / LLM_PROVIDER puis réessaie. "
            f"Ta question : {question}"
        )

    def format_question(
        self, code_snippet: str, raw_prompt: str, computed_answer: str
    ) -> dict:
        # On construit 4 choix uniques en gardant toujours la bonne reponse calculee
        candidates = [computed_answer, "None", "0", "ValueError", "TypeError", "[]"]
        choices: list[str] = []
        for item in candidates:
            if item not in choices:
                choices.append(item)
            if len(choices) == 4:
                break
        return {
            "text": raw_prompt,
            "choices": choices,
            "correct_answer": computed_answer,
        }

    def generate_explanation(self, report_facts: dict) -> str:
        scores = report_facts["scores"]
        flags = report_facts.get("flags") or []
        base = (
            f"Score total : {scores.get('total', round(scores['tests'] + scores['questions'] + scores['challenge'], 1))}/100 "
            f"(tests : {scores['tests']}/40, questions : {scores['questions']}/30, "
            f"défi : {scores['challenge']}/30)."
        )
        if "tests_ok_but_low_understanding" in flags:
            return (
                f"{base} Un écart notable est observé entre la réussite des tests automatiques "
                "et la compréhension démontrée sur les questions et le défi de modification. "
                "Un court échange oral avec l'enseignant est recommandé pour vérifier la maîtrise du code."
            )
        if "no_tests_executed" in flags:
            return (
                f"{base} Aucun test automatique n'a pu être exécuté pour cette soumission. "
                "Vérifiez la structure du dépôt et la validité syntaxique du fichier cible."
            )
        return (
            f"{base} Les résultats sont cohérents entre les tests, les questions de compréhension "
            "et le défi pratique. L'enseignant peut valider définitivement le rapport."
        )

    def decide_examiner_step(
        self,
        code: str,
        functions: list[dict],
        journal: list[dict],
        proofs: dict[str, dict],
        min_questions: int = 3,
        seed_key: str = "",
    ) -> dict:
        """Decision deterministe mais adaptative pour l'Examinateur en mode secours :
        - Varie les cas selon seed_key (deux etudiants recoivent des cas differents).
        - Si la derniere reponse etait fausse, relance avec un cas plus simple sur la meme fonction.
        - Ne conclut jamais avant min_questions.
        """
        asked_proofs = {
            entry["choix"].get("preuve")
            for entry in journal
            if isinstance(entry.get("choix"), dict)
            and entry["choix"].get("outil") == "interroger"
            and isinstance(entry.get("resultat"), dict)
            and "reponse" in entry["resultat"]
        }
        questions_count = len(asked_proofs)

        # 1. Si une preuve a ete executee mais pas encore posee en question -> interroger
        for pkey, pdata in proofs.items():
            if pkey not in asked_proofs:
                fn = pdata["function"]
                args = pdata.get("args") or []
                args_str = ", ".join(repr(a) for a in args)
                expected = str(pdata["result"])
                formatted = self.format_question(
                    code_snippet=code,
                    raw_prompt=f"Dans votre code, que renvoie (ou quelle exception lève) l'appel `{fn}({args_str})` ?",
                    computed_answer=expected,
                )
                # Conserve la raison pedagogique (ex. relance plus simple apres erreur) depuis l'etape executer
                exec_reason = ""
                for j_entry in reversed(journal):
                    if (
                        isinstance(j_entry.get("resultat"), dict)
                        and j_entry["resultat"].get("preuve") == pkey
                        and isinstance(j_entry.get("choix"), dict)
                    ):
                        exec_reason = str(j_entry["choix"].get("raison") or "")
                        break
                return {
                    "outil": "interroger",
                    "preuve": pkey,
                    "question": formatted["text"],
                    "choices": formatted["choices"],
                    "raison": exec_reason or f"Vérifier la compréhension sur la preuve {pkey} ({fn}).",
                }

        # 2. Si assez de questions ont ete posees -> conclure
        if questions_count >= min_questions:
            correct = sum(
                1
                for entry in journal
                if isinstance(entry.get("choix"), dict)
                and entry["choix"].get("outil") == "interroger"
                and isinstance(entry.get("resultat"), dict)
                and entry["resultat"].get("juste") is True
            )
            if correct == questions_count:
                bilan = "Compréhension solide démontrée sur les cas normaux et limites."
            elif correct > 0:
                bilan = "Logique générale partiellement comprise ; certains cas limites sont à vérifier en 2 min à l'oral."
            else:
                bilan = "Difficulté constatée sur les cas exécutés ; un échange oral ciblé avec l'enseignant est recommandé."
            return {
                "outil": "conclure",
                "bilan": bilan,
                "raison": f"{questions_count} questions posées et vérifiées.",
            }

        # 3. Choisir le prochain cas a executer (adapte a la derniere reponse + varie selon seed_key)
        fn_names = [f["name"] for f in functions if isinstance(f, dict) and f.get("name")]
        if not fn_names:
            return {"outil": "conclure", "bilan": "Aucune fonction analysable.", "raison": "Code vide."}

        last_answer_entry = None
        for entry in reversed(journal):
            if (
                isinstance(entry.get("choix"), dict)
                and entry["choix"].get("outil") == "interroger"
                and isinstance(entry.get("resultat"), dict)
                and "juste" in entry["resultat"]
            ):
                last_answer_entry = entry
                break

        already_called = {
            (p["function"], repr(p.get("args"))) for p in proofs.values()
        }

        # Adaptation sur erreur : si la derniere reponse etait fausse, poser un cas plus simple sur la meme fonction !
        if last_answer_entry and last_answer_entry["resultat"].get("juste") is False:
            prev_pkey = last_answer_entry["choix"].get("preuve")
            prev_proof = proofs.get(prev_pkey, {})
            prev_fn = prev_proof.get("function")
            if prev_fn in fn_names:
                simpler_candidates = _simpler_args_for(prev_fn, functions)
                for args in simpler_candidates:
                    if (prev_fn, repr(args)) not in already_called:
                        return {
                            "outil": "executer",
                            "fonction": prev_fn,
                            "args": args,
                            "raison": f"Réponse précédente erronée sur `{prev_fn}` : vérification sur un cas plus simple.",
                        }

        # Variation par etudiant (hash de seed_key) pour que deux etudiants n'aient pas les memes cas
        digest = int(hashlib.sha256((seed_key or "default").encode("utf-8")).hexdigest()[:8], 16)
        ordered_fns = fn_names[digest % len(fn_names) :] + fn_names[: digest % len(fn_names)]

        for fn in ordered_fns:
            for args in _varied_args_for(fn, functions, digest):
                if (fn, repr(args)) not in already_called:
                    return {
                        "outil": "executer",
                        "fonction": fn,
                        "args": args,
                        "raison": f"Explorer le comportement de `{fn}` sur un cas ciblé.",
                    }

        # Secours si tous les candidats sont deja executes
        return {
            "outil": "executer",
            "fonction": fn_names[0],
            "args": [[digest % 10 + 2, digest % 7 + 6]],
            "raison": "Cas complémentaire généré.",
        }


def _param_count(fn_name: str, functions: list[dict]) -> int:
    for f in functions:
        if f.get("name") == fn_name:
            return len(f.get("args") or f.get("params") or [])
    return 1


def _simpler_args_for(fn_name: str, functions: list[dict]) -> list[list]:
    lower = fn_name.lower()
    n_params = _param_count(fn_name, functions)
    if "remise" in lower or n_params == 2:
        if "budget" in lower:
            return [[[{"nom": "Stylo", "prix": 500}], 1000]]
        return [[1000, 10], [200, 50]]
    if "panier" in lower:
        return [[[{"nom": "Stylo", "prix": 500, "qte": 1}]], [[]]]
    if "mention" in lower:
        return [[12], [18]]
    return [[[4]], [[10, 20]], [[5]]]


def _varied_args_for(fn_name: str, functions: list[dict], seed: int) -> list[list]:
    # Priorite absolue aux vrais exemples d'arguments definis par l'enseignant dans ce TP custom !
    for f in functions:
        if f.get("name") == fn_name and isinstance(f.get("sample_args"), list) and f["sample_args"]:
            return list(f["sample_args"])

    lower = fn_name.lower()
    n_params = _param_count(fn_name, functions)
    a = 8 + (seed % 7)
    b = 12 + ((seed >> 3) % 7)
    c = 14 + ((seed >> 6) % 6)

    if "panier" in lower:
        return [
            [[{"nom": "Livre", "prix": 1000 + (seed % 5) * 200, "qte": 2}]],
            [[]],
        ]
    if "remise" in lower:
        return [[10000, 10 + (seed % 4) * 5], [10000, 120]]
    if "budget" in lower:
        return [
            [[{"nom": "A", "prix": 2000}, {"nom": "B", "prix": 8000}], 5000],
            [[], 5000],
        ]
    if "mention" in lower:
        return [[10 + (seed % 8)], [7], [16]]
    if "filtr" in lower:
        return [[[-3, a, 25, b]], [[]]]
    if "tri" in lower or "sort" in lower:
        return [[[c, a, b]], [[]]]
    if n_params >= 2:
        return [[a, b], [0, a]]
    return [[[]], [[a, b, c]], [[a]]]
