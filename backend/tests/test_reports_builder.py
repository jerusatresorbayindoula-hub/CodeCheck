import json
from unittest.mock import MagicMock

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models import Answer, Assignment, Base, Question, Report, Submission
from app.reports.builder import build_or_refresh_report, extract_test_errors


def _make_in_memory_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return Session()


def _seed_submission(
    db,
    *,
    tests_passed: int,
    tests_total: int,
    questions_correct: int,
    questions_total: int,
    challenge_passed: int,
    challenge_total: int,
    tests_raw_json: str | None,
    challenge_attempts: int = 0,
) -> Submission:
    assignment = Assignment(
        id="tp_test",
        class_code="L3GL-ISI",
        teacher_name="Prof Demo",
        title="TP Test",
        language="python",
        public_tests_path="assignments/tp1/tests_publics",
        hidden_tests_path="assignments/tp1/tests_caches",
        challenge_prompt="Defi test",
        challenge_target_file="stats.py",
    )
    sub = Submission(
        id="sub-1",
        assignment_id=assignment.id,
        student_name="Awa Test",
        repo_url="https://github.com/demo/test",
        status="ready",
        tests_passed=tests_passed,
        tests_total=tests_total,
        tests_raw_json=tests_raw_json,
        challenge_passed=challenge_passed,
        challenge_total=challenge_total,
        challenge_attempts=challenge_attempts,
    )
    db.add(assignment)
    db.add(sub)
    db.flush()

    for idx in range(questions_total):
        is_ok = idx < questions_correct
        q = Question(
            id=f"q-{idx}",
            submission_id=sub.id,
            type="predict_output",
            target_file="stats.py",
            target_function="moyenne",
            target_lineno=1,
            prompt_text=f"Question {idx} ?",
            choices_json=json.dumps(["A", "B", "C", "D"]),
            correct_answer="A",
            computed_by="execution",
        )
        db.add(q)
        db.flush()
        db.add(
            Answer(
                id=f"a-{idx}",
                question_id=q.id,
                given_answer="A" if is_ok else "B",
                is_correct=is_ok,
            )
        )

    db.commit()
    db.refresh(sub)
    return sub


def test_extracts_only_failed_public_test():
    raw = json.dumps(
        {
            "tests": [
                {
                    "nodeid": "tests_publics/test_stats.py::test_reussi",
                    "outcome": "passed",
                    "call": {"outcome": "passed"},
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_moyenne_simple",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "stats.py",
                            "lineno": 4,
                            "message": "AssertionError: assert 12.0 == 13.33",
                        },
                    },
                },
            ]
        }
    )

    result = extract_test_errors(raw)
    assert result == [
        {
            "test": "test_moyenne_simple",
            "file": "stats.py",
            "line": 4,
            "error": "AssertionError: assert 12.0 == 13.33",
        }
    ]


def test_handles_call_setup_and_teardown_phases():
    raw = json.dumps(
        {
            "tests": [
                {
                    "nodeid": "tests_publics/test_stats.py::test_setup_err",
                    "outcome": "error",
                    "setup": {
                        "outcome": "error",
                        "crash": {
                            "path": "test_stats.py",
                            "lineno": 10,
                            "message": "RuntimeError: fixture failed",
                        },
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_teardown_err",
                    "outcome": "passed",
                    "call": {
                        "outcome": "passed",
                        "crash": {
                            "path": "old.py",
                            "lineno": 99,
                            "message": "NE DOIT PAS APPARAITRE",
                        },
                    },
                    "teardown": {"outcome": "failed", "crash": None},
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_global_failed_fallback",
                    "outcome": "failed",
                    "call": {
                        "crash": {
                            "path": "stats.py",
                            "lineno": 7,
                            "message": "ValueError: invalid input",
                        }
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_passed_with_residual_crash",
                    "outcome": "passed",
                    "call": {
                        "outcome": "passed",
                        "crash": {
                            "path": "stats.py",
                            "lineno": 1,
                            "message": "IGNORED",
                        },
                    },
                },
            ]
        }
    )

    result = extract_test_errors(raw)
    assert result == [
        {
            "test": "test_setup_err",
            "file": "test_stats.py",
            "line": 10,
            "error": "RuntimeError: fixture failed",
        },
        {
            "test": "test_teardown_err",
            "file": "test_stats.py",
            "line": None,
            "error": "Échec du test public.",
        },
        {
            "test": "test_global_failed_fallback",
            "file": "stats.py",
            "line": 7,
            "error": "ValueError: invalid input",
        },
    ]


def test_handles_missing_none_and_malformed_fields():
    long_msg = "E" * 400 + "\nsecond line ignored"
    raw = json.dumps(
        {
            "tests": [
                "not-a-dict",
                {"outcome": ["unhashable"]},
                {"outcome": {"bad": True}},
                {
                    "nodeid": None,
                    "outcome": "failed",
                    "call": {"outcome": "failed", "crash": "not-a-dict"},
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_bad_crash_values",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": None,
                            "lineno": True,
                            "message": long_msg,
                        },
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_negative_line",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {"lineno": -5, "message": "   \n  "},
                    },
                },
            ]
        }
    )

    result = extract_test_errors(raw)
    assert len(result) == 3
    assert result[0] == {
        "test": "test_inconnu",
        "file": "",
        "line": None,
        "error": "Échec du test public.",
    }
    assert result[1] == {
        "test": "test_bad_crash_values",
        "file": "test_stats.py",
        "line": None,
        "error": "E" * 300,
    }
    assert result[2] == {
        "test": "test_negative_line",
        "file": "test_stats.py",
        "line": None,
        "error": "Échec du test public.",
    }


def test_handles_none_invalid_json_and_mock_format():
    mock_payload = json.dumps(
        {"status": "ok", "passed": 4, "failed": 0, "total": 4, "error": None}
    )
    for raw in (None, "", "   ", "{bad json", "[]", mock_payload):
        assert extract_test_errors(raw) == []


def test_does_not_leak_longrepr_absolute_paths_or_hidden_tests():
    raw = json.dumps(
        {
            "tests": [
                {
                    "nodeid": "tests_publics/test_stats.py::test_posix_path",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "longrepr": "SECRET_TRACEBACK_POSIX /root/internal/code.py",
                        "crash": {
                            "path": "/tmp/sandbox/stats.py",
                            "lineno": 5,
                            "message": "AssertionError: boom",
                        },
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_win_path",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "longrepr": "SECRET_TRACEBACK_WIN C:\\internal\\app.py",
                        "crash": {
                            "path": "C:\\sandbox\\stats.py",
                            "lineno": 8,
                            "message": "ZeroDivisionError: division by zero",
                        },
                    },
                },
                {
                    "nodeid": "tests_caches/test_defi.py::test_secret",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "longrepr": "HIDDEN_TEST_TRACE",
                        "crash": {
                            "path": "/tmp/tests_caches/test_defi.py",
                            "lineno": 2,
                            "message": "AssertionError: hidden",
                        },
                    },
                },
            ]
        }
    )

    result = extract_test_errors(raw)
    serialized = json.dumps(result)
    assert len(result) == 2
    assert result[0]["file"] == "stats.py"
    assert result[1]["file"] == "stats.py"
    assert "SECRET_TRACEBACK" not in serialized
    assert "HIDDEN_TEST_TRACE" not in serialized
    assert "/tmp/sandbox" not in serialized
    assert "C:\\\\sandbox" not in serialized
    assert "test_secret" not in serialized


def test_build_or_refresh_report_computes_scores_and_passes_test_errors():
    raw = json.dumps(
        {
            "tests": [
                {
                    "nodeid": "tests_publics/test_stats.py::test_moyenne_simple",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "/tmp/sandbox/stats.py",
                            "lineno": 4,
                            "message": "AssertionError: assert 12.0 == 13.33",
                        },
                    },
                }
            ]
        }
    )

    with _make_in_memory_session() as db:
        sub = _seed_submission(
            db,
            tests_passed=4,
            tests_total=4,
            questions_correct=0,
            questions_total=3,
            challenge_passed=0,
            challenge_total=4,
            tests_raw_json=raw,
            challenge_attempts=3,
        )
        llm = MagicMock()
        llm.generate_explanation.return_value = "Explication neutre factuelle."

        report = build_or_refresh_report(db, sub, llm)
        assert report.score_tests == 40.0
        assert report.score_questions == 0.0
        assert report.score_challenge == 0.0
        assert report.score_total == 40.0
        assert json.loads(report.flags_json) == ["tests_ok_but_low_understanding"]
        assert report.explanation_text == "Explication neutre factuelle."

        expected_errors = [
            {
                "test": "test_moyenne_simple",
                "file": "stats.py",
                "line": 4,
                "error": "AssertionError: assert 12.0 == 13.33",
            }
        ]
        llm.generate_explanation.assert_called_once_with(
            {
                "scores": {
                    "tests": 40.0,
                    "questions": 0.0,
                    "challenge": 0.0,
                    "total": 40.0,
                },
                "flags": ["tests_ok_but_low_understanding"],
                "test_errors": expected_errors,
            }
        )

        # Second appel : met a jour le meme rapport sans doublon
        first_id = report.id
        sub.challenge_passed = 4
        db.commit()
        refreshed = build_or_refresh_report(db, sub, llm)
        assert refreshed.id == first_id
        assert refreshed.score_total == 70.0
        assert json.loads(refreshed.flags_json) == []
        assert db.query(Report).count() == 1


def test_build_or_refresh_report_with_mock_tests_raw_json():
    mock_raw = json.dumps(
        {"status": "ok", "passed": 4, "failed": 0, "total": 4, "error": None}
    )

    with _make_in_memory_session() as db:
        sub = _seed_submission(
            db,
            tests_passed=4,
            tests_total=4,
            questions_correct=3,
            questions_total=3,
            challenge_passed=4,
            challenge_total=4,
            tests_raw_json=mock_raw,
        )
        llm = MagicMock()
        llm.generate_explanation.return_value = "Bon travail."

        report = build_or_refresh_report(db, sub, llm)
        assert report.score_total == 100.0
        assert json.loads(report.flags_json) == []
        llm.generate_explanation.assert_called_once_with(
            {
                "scores": {
                    "tests": 40.0,
                    "questions": 30.0,
                    "challenge": 30.0,
                    "total": 100.0,
                },
                "flags": [],
                "test_errors": [],
            }
        )


def test_sanitizes_windows_linux_and_unc_paths_in_error_message():
    raw = json.dumps(
        {
            "tests": [
                {
                    "nodeid": "tests_publics/test_stats.py::test_posix_msg",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "/tmp/sandbox/stats.py",
                            "lineno": 4,
                            "message": "FileNotFoundError: missing '/tmp/sandbox/data.csv' and /root/internal/cfg.ini",
                        },
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_win_msg",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "C:\\Users\\demo\\stats.py",
                            "lineno": 7,
                            "message": "PermissionError: 'C:\\Users\\Nom Prenom\\secret.txt' and D:\\sandbox\\app.py",
                        },
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_unc_and_prefix",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "stats.py",
                            "lineno": 9,
                            "message": "/tmp/sandbox/stats.py:9: AssertionError: \\\\srv\\share\\secret.csv",
                        },
                    },
                },
            ]
        }
    )

    result = extract_test_errors(raw)
    assert result[0]["error"] == "FileNotFoundError: missing 'data.csv' and cfg.ini"
    assert result[1]["error"] == "PermissionError: 'secret.txt' and app.py"
    assert result[2]["error"] == "stats.py:9: AssertionError: secret.csv"


def test_sanitizes_unquoted_paths_with_spaces():
    raw = json.dumps(
        {
            "tests": [
                {
                    "nodeid": "tests_publics/test_stats.py::test_win_spaces",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "stats.py",
                            "lineno": 1,
                            "message": "FileNotFoundError: C:\\Users\\Nom Prenom\\Mes Projets\\stats.py not found",
                        },
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_posix_spaces",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "stats.py",
                            "lineno": 2,
                            "message": "FileNotFoundError: /home/nom prenom/mon projet/stats.py missing",
                        },
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_unc_spaces",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "stats.py",
                            "lineno": 3,
                            "message": "FileNotFoundError: \\\\srv\\my share\\my dir\\notes.csv missing",
                        },
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_two_paths_with_spaces",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "stats.py",
                            "lineno": 4,
                            "message": "PermissionError: /home/nom prenom/a.py and /var/other dir/b.py failed",
                        },
                    },
                },
            ]
        }
    )

    result = extract_test_errors(raw)
    assert result[0]["error"] == "FileNotFoundError: stats.py not found"
    assert result[1]["error"] == "FileNotFoundError: stats.py missing"
    assert result[2]["error"] == "FileNotFoundError: notes.csv missing"
    assert result[3]["error"] == "PermissionError: a.py and b.py failed"
    serialized = json.dumps(result)
    for leaked in ("Nom Prenom", "Mes Projets", "nom prenom", "mon projet", "my share", "my dir", "other dir"):
        assert leaked not in serialized


def test_strips_embedded_traceback_and_keeps_useful_error():
    raw = json.dumps(
        {
            "tests": [
                {
                    "nodeid": "tests_publics/test_stats.py::test_tb_complete",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "longrepr": "LONGREPR_NEVER_EXPOSED",
                        "crash": {
                            "path": "/tmp/sandbox/stats.py",
                            "lineno": 5,
                            "message": (
                                "Traceback (most recent call last):\n"
                                '  File "/tmp/sandbox/stats.py", line 5, in moyenne\n'
                                "    return sum(notes) / len(notes)\n"
                                "    ~~~~~~~^~~~~~~~~~~~\n"
                                "ZeroDivisionError: division by zero"
                            ),
                        },
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_tb_truncated",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "/tmp/sandbox/stats.py",
                            "lineno": 5,
                            "message": (
                                "Traceback (most recent call last):\n"
                                '  File "/tmp/sandbox/stats.py", line 5, in moyenne\n'
                                "    return sum(notes) / len(notes)"
                            ),
                        },
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_tb_indent_no_exc",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "/tmp/sandbox/stats.py",
                            "lineno": 12,
                            "message": '  File "/tmp/secret/app.py", line 12, in run\n    secret_token = "abc"',
                        },
                    },
                },
            ]
        }
    )

    result = extract_test_errors(raw)
    assert result[0]["error"] == "ZeroDivisionError: division by zero"
    assert result[1]["error"] == "Échec du test public."
    assert result[2]["error"] == "Échec du test public."
    assert "LONGREPR_NEVER_EXPOSED" not in json.dumps(result)


def test_preserves_useful_messages_urls_and_enforces_300_char_limit():
    long_msg = "AssertionError: " + "/tmp/sandbox/stats.py " + ("x" * 350)
    raw = json.dumps(
        {
            "tests": [
                {
                    "nodeid": "tests_publics/test_stats.py::test_url_and_math",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "stats.py",
                            "lineno": 2,
                            "message": "AssertionError: assert a/b != 'https://github.com/demo/repo'",
                        },
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_url_unquoted_and_div",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "stats.py",
                            "lineno": 2,
                            "message": "ValueError: invalid endpoint https://example.com/api/v1/stats for a/b",
                        },
                    },
                },
                {
                    "nodeid": "tests_publics/test_stats.py::test_long_sanitized",
                    "outcome": "failed",
                    "call": {
                        "outcome": "failed",
                        "crash": {
                            "path": "stats.py",
                            "lineno": 3,
                            "message": long_msg,
                        },
                    },
                },
            ]
        }
    )

    result = extract_test_errors(raw)
    assert result[0]["error"] == "AssertionError: assert a/b != 'https://github.com/demo/repo'"
    assert result[1]["error"] == "ValueError: invalid endpoint https://example.com/api/v1/stats for a/b"
    assert result[2]["error"].startswith("AssertionError: stats.py ")
    assert "/tmp/sandbox" not in result[2]["error"]
    assert len(result[2]["error"]) == 300
