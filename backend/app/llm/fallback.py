# Client de secours sans cle API : garantit un fonctionnement 100% fiable hors-ligne
class FallbackLLMClient:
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
