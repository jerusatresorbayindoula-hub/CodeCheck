import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Check } from "lucide-react";
import {
  getLastSubmissionId,
  getQuestions,
  getSubmission,
  setLastSubmissionId,
  submitAnswers,
} from "../api/client";
import type { AnswersSubmittedResponse, QuestionPublic } from "../types/api";
import "./QuestionsPage.css";

function QuestionsPage() {
  const { submissionId: paramId } = useParams();
  const submissionId = paramId || getLastSubmissionId() || "";

  const [questions, setQuestions] = useState<QuestionPublic[]>([]);
  const [indexQuestion, setIndexQuestion] = useState(0);
  const [reponses, setReponses] = useState<Record<string, string>>({});
  const [chargement, setChargement] = useState(Boolean(submissionId));
  const [envoi, setEnvoi] = useState(false);
  const [erreur, setErreur] = useState("");
  const [verrouille, setVerrouille] = useState(false);
  const [resultat, setResultat] = useState<AnswersSubmittedResponse | null>(null);

  useEffect(() => {
    if (!submissionId) {
      setChargement(false);
      return;
    }
    setLastSubmissionId(submissionId);
    setChargement(true);
    setErreur("");

    Promise.all([getSubmission(submissionId), getQuestions(submissionId)])
      .then(([subState, data]) => {
        setQuestions(data);
        setIndexQuestion(0);
        if (subState.answers_locked) {
          setVerrouille(true);
        }
      })
      .catch((err) => {
        setErreur(
          err instanceof Error
            ? err.message
            : "Impossible de charger les questions pour cette soumission."
        );
      })
      .finally(() => setChargement(false));
  }, [submissionId]);

  const questionActuelle = questions[indexQuestion];

  function choisirReponse(questionId: string, valeur: string) {
    if (verrouille) return;
    setReponses((prev) => ({ ...prev, [questionId]: valeur }));
  }

  async function questionSuivante() {
    if (!questionActuelle || verrouille) return;
    const choixCourant = reponses[questionActuelle.question_id] || "";
    if (!choixCourant.trim()) {
      setErreur("Veuillez sélectionner une réponse avant de continuer.");
      return;
    }
    setErreur("");

    if (indexQuestion < questions.length - 1) {
      setIndexQuestion(indexQuestion + 1);
      return;
    }

    setEnvoi(true);
    try {
      const payload = questions.map((q) => ({
        question_id: q.question_id,
        answer: reponses[q.question_id] || "",
      }));
      const res = await submitAnswers(submissionId, payload);
      setResultat(res);
      setVerrouille(true);
    } catch (err) {
      setErreur(
        err instanceof Error
          ? err.message
          : "Erreur lors de l'enregistrement de vos réponses."
      );
    } finally {
      setEnvoi(false);
    }
  }

  function questionPrecedente() {
    setErreur("");
    if (indexQuestion > 0) {
      setIndexQuestion(indexQuestion - 1);
    }
  }

  return (
    <main className="questions-page">
      <div className="questions-conteneur">
        <p className="questions-etiquette">CODECHECK · COMPRÉHENSION</p>

        <h1>Questions de compréhension</h1>

        <p className="questions-introduction">
          Ces questions ciblées portent directement sur votre code soumis.
          Une fois validées, vos réponses sont définitivement verrouillées.
        </p>

        {!submissionId ? (
          <section className="questions-carte">
            <h2>Aucune soumission active</h2>
            <p className="questions-aide">
              Soumettez d'abord votre dépôt GitHub pour générer vos questions personnalisées.
            </p>
            <Link
              to="/#soumission"
              className="questions-bouton-principal"
              style={{ textDecoration: "none", display: "inline-block" }}
            >
              Soumettre un TP →
            </Link>
          </section>
        ) : chargement ? (
          <section className="questions-carte">
            <h2>Chargement des questions...</h2>
            <p className="questions-aide">
              Récupération des questions générées sur votre code.
            </p>
          </section>
        ) : erreur && questions.length === 0 ? (
          <section className="questions-carte">
            <h2>Questions indisponibles</h2>
            <p className="questions-aide" style={{ color: "#b91c1c" }}>
              {erreur}
            </p>
            <Link to={`/suivi/${submissionId}`} className="questions-lien-defi">
              ← Retourner au suivi de l'analyse
            </Link>
          </section>
        ) : verrouille ? (
          <section className="questions-carte questions-fin">
            <div className="questions-succes">
              <Check size={28} strokeWidth={2.5} />
            </div>

            <h2>Réponses enregistrées et verrouillées</h2>

            {resultat ? (
              <p>
                Résultat sur les questions de compréhension :{" "}
                <strong>
                  {resultat.correct} / {resultat.total}
                </strong>{" "}
                bonne(s) réponse(s). Vos réponses ne peuvent plus être modifiées.
              </p>
            ) : (
              <p>
                Vous avez déjà soumis vos réponses pour cette évaluation. Elles
                sont verrouillées et ne peuvent plus être modifiées.
              </p>
            )}

            {resultat && (
              <div className="questions-resume">
                {questions.map((question, index) => (
                  <div className="questions-resume-item" key={question.question_id}>
                    <strong>
                      Question {index + 1} ({question.target.function})
                    </strong>
                    <p>{question.text}</p>
                    <p>
                      Votre réponse :{" "}
                      <code>{reponses[question.question_id] || "Enregistrée"}</code>
                    </p>
                  </div>
                ))}
              </div>
            )}

            <Link
              to={`/defi/${submissionId}`}
              className="questions-bouton-principal"
              style={{ textDecoration: "none", display: "inline-block" }}
            >
              Passer au défi de modification →
            </Link>
          </section>
        ) : questionActuelle ? (
          <>
            <div className="questions-progression">
              <div className="questions-progression-texte">
                <span>
                  Question {indexQuestion + 1} sur {questions.length}
                </span>
                <span>
                  {Math.round(((indexQuestion + 1) / questions.length) * 100)}%
                </span>
              </div>

              <div
                className="questions-barre"
                role="progressbar"
                aria-label="Progression des questions"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.round(
                  ((indexQuestion + 1) / questions.length) * 100
                )}
              >
                <div
                  className="questions-barre-remplie"
                  style={{
                    width: `${((indexQuestion + 1) / questions.length) * 100}%`,
                  }}
                />
              </div>
            </div>

            <section className="questions-carte">
              <span className="questions-numero">
                Question {indexQuestion + 1} · {questionActuelle.target.file} →{" "}
                {questionActuelle.target.function}() (ligne{" "}
                {questionActuelle.target.lineno})
              </span>

              {questionActuelle.code_snippet && (
                <div
                  style={{
                    marginTop: "18px",
                    marginBottom: "18px",
                    borderRadius: "10px",
                    overflow: "hidden",
                    border: "1px solid #334155",
                    background: "#0f172a",
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      justifyContent: "space-between",
                      alignItems: "center",
                      padding: "10px 14px",
                      background: "#1e293b",
                      color: "#cbd5e1",
                      fontSize: "12px",
                      fontFamily: 'Consolas, "Courier New", monospace',
                    }}
                  >
                    <span>
                      Extrait de votre code — {questionActuelle.target.file}
                    </span>
                    <span>
                      def {questionActuelle.target.function}() · ligne{" "}
                      {questionActuelle.target.lineno}
                    </span>
                  </div>

                  <pre
                    style={{
                      margin: 0,
                      padding: "14px 16px",
                      overflowX: "auto",
                      color: "#e2e8f0",
                      fontFamily: 'Consolas, "Courier New", monospace',
                      fontSize: "14px",
                      lineHeight: 1.75,
                    }}
                  >
                    {questionActuelle.code_snippet
                      .split("\n")
                      .map((line, lineIdx) => {
                        const lineNum =
                          (questionActuelle.start_lineno || 1) + lineIdx;
                        const isTarget =
                          lineNum === questionActuelle.target.lineno;
                        return (
                          <div
                            key={lineNum}
                            style={{
                              display: "flex",
                              gap: "14px",
                              padding: "0 6px",
                              borderRadius: "4px",
                              background: isTarget
                                ? "rgba(59, 130, 246, 0.22)"
                                : "transparent",
                            }}
                          >
                            <span
                              style={{
                                minWidth: "28px",
                                textAlign: "right",
                                color: isTarget ? "#93c5fd" : "#64748b",
                                userSelect: "none",
                              }}
                            >
                              {lineNum}
                            </span>
                            <code style={{ whiteSpace: "pre" }}>{line}</code>
                          </div>
                        );
                      })}
                  </pre>
                </div>
              )}

              <h2>{questionActuelle.text}</h2>

              <p className="questions-aide">
                Observez votre extrait de code ci-dessus et sélectionnez le
                résultat exact produit par votre programme. Attention : la
                validation finale est définitive.
              </p>

              <div
                role="radiogroup"
                aria-label="Choix de réponse"
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: "12px",
                  marginBottom: "16px",
                }}
              >
                {questionActuelle.choices.map((choice, idx) => {
                  const selected =
                    reponses[questionActuelle.question_id] === choice;
                  return (
                    <label
                      key={`${questionActuelle.question_id}-${idx}`}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: "12px",
                        padding: "14px 16px",
                        borderRadius: "10px",
                        border: selected
                          ? "2px solid var(--bleu, #2684ff)"
                          : "1px solid var(--bordure, #cbd5e1)",
                        background: selected
                          ? "rgba(38, 132, 255, 0.16)"
                          : "var(--fond-secondaire, rgba(255,255,255,0.06))",
                        color: "var(--texte)",
                        cursor: "pointer",
                        marginBottom: 0,
                        fontWeight: selected ? 700 : 500,
                      }}
                    >
                      <input
                        type="radio"
                        name={`q-${questionActuelle.question_id}`}
                        value={choice}
                        checked={selected}
                        onChange={() =>
                          choisirReponse(questionActuelle.question_id, choice)
                        }
                      />
                      <code>{choice}</code>
                    </label>
                  );
                })}
              </div>

              {erreur && (
                <p style={{ color: "#b91c1c", fontSize: "14px", marginBottom: "12px" }}>
                  {erreur}
                </p>
              )}

              <div className="questions-actions">
                <button
                  type="button"
                  className="questions-bouton-secondaire"
                  onClick={questionPrecedente}
                  disabled={indexQuestion === 0 || envoi}
                >
                  ← Précédente
                </button>

                <button
                  type="button"
                  className="questions-bouton-principal"
                  onClick={questionSuivante}
                  disabled={envoi}
                >
                  {envoi
                    ? "Enregistrement..."
                    : indexQuestion === questions.length - 1
                      ? "Valider définitivement"
                      : "Question suivante →"}
                </button>
              </div>
            </section>
          </>
        ) : null}

        <Link to="/" className="questions-retour">
          ← Retour à l'accueil
        </Link>
      </div>
    </main>
  );
}

export default QuestionsPage;
