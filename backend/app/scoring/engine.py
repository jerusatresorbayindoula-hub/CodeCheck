# Module de calcul deterministe de la note finale :
# 40% tests + 30% questions + 30% defi, avec flags objectifs (aucun LLM).


def compute_scores(
    tests_passed: int,
    tests_total: int,
    questions_correct: int,
    questions_total: int,
    challenge_passed: int,
    challenge_total: int,
) -> dict:
    safe_tests_passed = max(0, min(tests_passed, tests_total)) if tests_total > 0 else 0
    safe_questions_correct = (
        max(0, min(questions_correct, questions_total)) if questions_total > 0 else 0
    )
    safe_challenge_passed = (
        max(0, min(challenge_passed, challenge_total)) if challenge_total > 0 else 0
    )

    score_tests = (
        round(40.0 * (safe_tests_passed / tests_total), 1) if tests_total > 0 else 0.0
    )
    score_questions = (
        round(30.0 * (safe_questions_correct / questions_total), 1)
        if questions_total > 0
        else 0.0
    )
    score_challenge = (
        round(30.0 * (safe_challenge_passed / challenge_total), 1)
        if challenge_total > 0
        else 0.0
    )
    score_total = round(score_tests + score_questions + score_challenge, 1)

    flags: list[str] = []
    if tests_total == 0:
        flags.append("no_tests_executed")
    if score_tests >= 32.0 and (score_questions + score_challenge) < 25.0:
        flags.append("tests_ok_but_low_understanding")

    return {
        "scores": {
            "tests": score_tests,
            "questions": score_questions,
            "challenge": score_challenge,
            "total": score_total,
        },
        "flags": flags,
        "formula": "40/30/30",
    }
