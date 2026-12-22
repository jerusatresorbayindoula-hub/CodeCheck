import { useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import {
  AlertTriangle,
  BarChart3,
  Check,
  ChevronDown,
  ChevronUp,
  Code2,
  Cpu,
  FileCode2,
  FlaskConical,
  HelpCircle,
  Loader2,
  X,
} from "lucide-react";
import {
  getLastSubmissionId,
  getReport,
  setLastSubmissionId,
  validateReport,
} from "../api/client";
import CodeInspectorModal from "../components/CodeInspectorModal";
import { useAuth } from "../context/AuthContext";
import type { ReportResponse, TeacherDecision } from "../types/api";
import "./RapportPage.css";

const FLAG_LABELS: Record<string, string> = {
  tests_ok_but_low_understanding:
    "Écart constaté entre la réussite des tests et la compréhension démontrée (échange oral conseillé)",
  no_tests_executed: "Aucun test automatique n'a pu être exécuté",
};

const VALIDATION_LABELS: Record<string, string> = {
  approved: "Validé par l'enseignant",
  oral_review_needed: "Échange oral demandé par l'enseignant",
  adjusted: "Note ajustée par l'enseignant",
};

function RapportPage() {
  const { submissionId: paramId } = useParams();
  const submissionId = paramId || getLastSubmissionId() || "";
  const { user } = useAuth();
  const isTeacher = user?.role === "teacher";

  const [report, setReport] = useState<ReportResponse | null>(null);
  const [chargement, setChargement] = useState(Boolean(submissionId));
  const [erreur, setErreur] = useState("");

  // Etat pour la validation humaine & inspection de code (strictement enseignant)
  const [decision, setDecision] = useState<TeacherDecision>("approved");
  const [teacherNote, setTeacherNote] = useState("");
  const [validationMsg, setValidationMsg] = useState("");
  const [validating, setValidating] = useState(false);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [showAgentTrace, setShowAgentTrace] = useState(false);

  useEffect(() => {
    if (!submissionId) {
      setChargement(false);
      return;
    }
    setLastSubmissionId(submissionId);
    setChargement(true);
    setErreur("");

    getReport(submissionId)
      .then((data) => {
        setReport(data);
        if (
          data.teacher_validation === "approved" ||
          data.teacher_validation === "oral_review_needed" ||
          data.teacher_validation === "adjusted"
        ) {
          setDecision(data.teacher_validation);
        }
        setTeacherNote(data.teacher_note || "");
      })
      .catch((err) => {
        setErreur(
          err instanceof Error
            ? err.message
            : "Impossible de charger le rapport de compréhension."
        );
      })
      .finally(() => setChargement(false));
  }, [submissionId]);

  async function handleValidate(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!report || !isTeacher) return;
    setValidationMsg("");
    setValidating(true);

    try {
      const res = await validateReport(report.report_id, {
        decision,
        teacher_note: teacherNote.trim(),
      });
      setReport({
        ...report,
        teacher_validation: res.teacher_validation,
        teacher_note: res.teacher_note,
      });
      setValidationMsg("Décision enregistrée avec succès.");
    } catch (err) {
      setValidationMsg(
        err instanceof Error
          ? err.message
          : "Impossible d'enregistrer la validation."
      );
    } finally {
      setValidating(false);
    }
  }

  const agentTrace = report?.agent_trace || [];

  return (
    <main className="rapport-page">
      <div className="rapport-conteneur">
        <p className="rapport-etiquette">CODECHECK · RÉSULTATS</p>

        <h1>Rapport de compréhension</h1>

        <p className="rapport-introduction">
          Retrouvez les scores déterministes (40% tests, 30% questions, 30%
          défi), les preuves d'exécution et les pistes d'amélioration.
        </p>

        {!submissionId ? (
          <section className="rapport-carte">
            <div className="rapport-icone">
              <BarChart3 size={28} strokeWidth={1.8} />
            </div>
            <h2>Aucun rapport sélectionné</h2>
            <p>
              Soumettez un TP ou sélectionnez une soumission depuis l'espace
              enseignant.
            </p>
            <Link to="/" className="rapport-bouton-principal">
              Retour à l'accueil →
            </Link>
          </section>
        ) : chargement ? (
          <section className="rapport-carte">
            <div className="rapport-icone">
              <Loader2 size={28} strokeWidth={1.8} />
            </div>
            <h2>Génération du rapport...</h2>
            <p>Calcul des scores et préparation des preuves d'exécution.</p>
          </section>
        ) : erreur || !report ? (
          <section className="rapport-carte">
            <div className="rapport-icone">
              <AlertTriangle size={28} strokeWidth={1.8} />
            </div>
            <h2>Rapport indisponible</h2>
            <p style={{ color: "#f87171" }}>{erreur}</p>
            <div style={{ display: "flex", gap: "10px", justifyContent: "center", flexWrap: "wrap" }}>
              <Link to={`/suivi/${submissionId}`} className="rapport-bouton-secondaire">
                ← Voir le suivi
              </Link>
              {isTeacher && (
                <button
                  type="button"
                  onClick={() => setInspectorOpen(true)}
                  className="rapport-bouton-principal"
                  style={{
                    border: "none",
                    cursor: "pointer",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: "8px",
                  }}
                >
                  <FileCode2 size={16} />
                  Inspecter le code de l'étudiant
                </button>
              )}
            </div>
          </section>
        ) : (
          <>
            <section className="rapport-carte">
              <div className="rapport-icone">
                {report.status === "failed" ? (
                  <AlertTriangle size={28} strokeWidth={1.8} />
                ) : (
                  <BarChart3 size={28} strokeWidth={1.8} />
                )}
              </div>
              <h2>
                {report.student_name} — Score global :{" "}
                <strong>{report.scores.total} / 100</strong>
              </h2>
              <p>{report.explanation}</p>

              {report.status === "failed" && report.error && (
                <div
                  style={{
                    marginTop: "12px",
                    padding: "12px 14px",
                    borderRadius: "10px",
                    border: "1px solid rgba(239, 68, 68, 0.35)",
                    background: "rgba(239, 68, 68, 0.1)",
                    color: "var(--texte)",
                    fontSize: "14px",
                    textAlign: "left",
                  }}
                >
                  <strong>Exécution automatique échouée :</strong> {report.error}
                </div>
              )}

              <div
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  justifyContent: "center",
                  gap: "10px",
                  marginTop: "12px",
                }}
              >
                {report.flags.length > 0 ? (
                  report.flags.map((flag) => (
                    <span className="rapport-statut" key={flag}>
                      {FLAG_LABELS[flag] || flag}
                    </span>
                  ))
                ) : (
                  <span
                    className="rapport-statut"
                    style={{
                      background: "rgba(34, 197, 94, 0.16)",
                      color: "#4ade80",
                    }}
                  >
                    Cohérence tests / compréhension satisfaisante
                  </span>
                )}

                {report.teacher_validation && (
                  <span
                    className="rapport-statut"
                    style={{
                      background: "rgba(38, 132, 255, 0.16)",
                      color: "var(--bleu-clair)",
                    }}
                  >
                    {VALIDATION_LABELS[report.teacher_validation] ||
                      report.teacher_validation}
                  </span>
                )}
              </div>

              {!isTeacher && report.teacher_note && (
                <p
                  style={{
                    marginTop: "14px",
                    color: "var(--texte-secondaire)",
                    fontSize: "14px",
                  }}
                >
                  <strong>Remarque de l'enseignant :</strong> {report.teacher_note}
                </p>
              )}
            </section>

            <section className="rapport-statistiques">
              <article className="rapport-statistique">
                <span className="rapport-statistique-icone">
                  <FlaskConical size={22} strokeWidth={1.8} />
                </span>
                <h3>Tests publics (40%)</h3>
                <p>
                  {report.scores.tests} <small>/ 40</small>
                </p>
                <span>Exécution sandbox isolée</span>
              </article>

              <article className="rapport-statistique">
                <span className="rapport-statistique-icone">
                  <HelpCircle size={22} strokeWidth={1.8} />
                </span>
                <h3>Questions ciblées (30%)</h3>
                <p>
                  {report.scores.questions} <small>/ 30</small>
                </p>
                <span>
                  {report.details.filter((d) => d.correct).length} /{" "}
                  {report.details.length} correcte(s)
                </span>
              </article>

              <article className="rapport-statistique">
                <span className="rapport-statistique-icone">
                  <Code2 size={22} strokeWidth={1.8} />
                </span>
                <h3>Défi pratique (30%)</h3>
                <p>
                  {report.scores.challenge} <small>/ 30</small>
                </p>
                <span>Validé par tests cachés</span>
              </article>
            </section>

            {report.details.length > 0 && (
              <section className="rapport-conseils">
                <h2>Preuves d'exécution et réponses aux questions</h2>

                {report.details.map((item, idx) => (
                  <div className="rapport-conseil" key={item.question_id}>
                    <span
                      style={
                        item.correct
                          ? {
                              background: "rgba(34, 197, 94, 0.16)",
                              color: "#4ade80",
                              display: "inline-flex",
                              alignItems: "center",
                              justifyContent: "center",
                            }
                          : {
                              background: "rgba(239, 68, 68, 0.16)",
                              color: "#f87171",
                              display: "inline-flex",
                              alignItems: "center",
                              justifyContent: "center",
                            }
                      }
                    >
                      {item.correct ? (
                        <Check size={16} strokeWidth={2.4} />
                      ) : (
                        <X size={16} strokeWidth={2.4} />
                      )}
                    </span>
                    <div>
                      <h3>
                        Question {idx + 1} — {item.target.file} ·{" "}
                        <code>{item.target.function}()</code> (ligne{" "}
                        {item.target.lineno})
                      </h3>
                      <p>
                        Réponse donnée : <strong>{item.given || "Non répondue"}</strong>{" "}
                        | Réponse attendue : <strong>{item.expected}</strong>
                      </p>
                      {item.evidence && (
                        <p>
                          Preuve d'exécution : <code>{item.evidence}</code>
                        </p>
                      )}
                    </div>
                  </div>
                ))}
              </section>
            )}

            <section className="rapport-conseils">
              <h2>Conseils pour progresser</h2>

              {report.refactor_suggestions.map((suggestion, idx) => (
                <div className="rapport-conseil" key={idx}>
                  <span>{String(idx + 1).padStart(2, "0")}</span>
                  <div>
                    <h3>Piste d'amélioration {idx + 1}</h3>
                    <p>{suggestion}</p>
                  </div>
                </div>
              ))}
            </section>

            {/* Journal du systeme multi-agent (visible a l'enseignant) */}
            {isTeacher && agentTrace.length > 0 && (
              <section className="rapport-conseils">
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "12px",
                    flexWrap: "wrap",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                    <Cpu size={20} strokeWidth={1.8} style={{ color: "var(--bleu-clair)" }} />
                    <h2 style={{ margin: 0 }}>
                      Journal du système multi-agent ({agentTrace.length} étapes)
                    </h2>
                  </div>
                  <button
                    type="button"
                    onClick={() => setShowAgentTrace((v) => !v)}
                    style={{
                      padding: "7px 12px",
                      borderRadius: "8px",
                      border: "1px solid var(--bordure)",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                      cursor: "pointer",
                      fontSize: "13px",
                      display: "inline-flex",
                      alignItems: "center",
                      gap: "6px",
                    }}
                  >
                    {showAgentTrace ? (
                      <>
                        Masquer <ChevronUp size={15} />
                      </>
                    ) : (
                      <>
                        Afficher la trace <ChevronDown size={15} />
                      </>
                    )}
                  </button>
                </div>

                {showAgentTrace && (
                  <div
                    style={{
                      display: "flex",
                      flexDirection: "column",
                      gap: "10px",
                      marginTop: "14px",
                    }}
                  >
                    {agentTrace.map((step, i) => (
                      <div
                        key={`${step.agent}-${step.action}-${i}`}
                        style={{
                          padding: "12px 14px",
                          borderRadius: "10px",
                          border: "1px solid var(--bordure)",
                          background: "var(--fond-secondaire)",
                        }}
                      >
                        <div
                          style={{
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            gap: "8px",
                            flexWrap: "wrap",
                            marginBottom: "4px",
                          }}
                        >
                          <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                            <strong>{step.agent}</strong>
                            <span
                              style={{
                                fontSize: "11px",
                                fontWeight: 600,
                                padding: "2px 8px",
                                borderRadius: "999px",
                                border: "1px solid var(--bordure)",
                                background: step.uses_llm
                                  ? "rgba(38, 132, 255, 0.16)"
                                  : "rgba(34, 197, 94, 0.14)",
                                color: step.uses_llm ? "var(--bleu-clair)" : "#4ade80",
                              }}
                            >
                              {step.uses_llm ? "Hybride (AST + LLM)" : "100% Déterministe"}
                            </span>
                          </div>
                          <span style={{ fontSize: "12px", color: "var(--texte-secondaire)" }}>
                            {step.duration_ms} ms
                          </span>
                        </div>
                        <p style={{ margin: "2px 0", fontSize: "13px", color: "var(--texte)" }}>
                          {step.summary}
                        </p>
                        <p
                          style={{
                            margin: 0,
                            fontSize: "12px",
                            color: "var(--texte-secondaire)",
                          }}
                        >
                          Rôle : {step.role}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            )}

            {/* Controle & validation enseignant : 2 options (Inspecter le code OU Valider la note) */}
            {isTeacher && (
              <section className="rapport-conseils">
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "12px",
                    flexWrap: "wrap",
                    marginBottom: "14px",
                  }}
                >
                  <div>
                    <h2 style={{ margin: "0 0 4px" }}>Décision & contrôle enseignant</h2>
                    <p style={{ margin: 0, fontSize: "14px", color: "var(--texte-secondaire)" }}>
                      Validez directement la note proposée ou inspectez manuellement le code cloné de l'étudiant.
                    </p>
                  </div>

                  <button
                    type="button"
                    onClick={() => setInspectorOpen(true)}
                    style={{
                      padding: "10px 16px",
                      borderRadius: "10px",
                      border: "1px solid var(--bleu)",
                      background: "rgba(38, 132, 255, 0.16)",
                      color: "var(--bleu-clair)",
                      fontWeight: 600,
                      fontSize: "14px",
                      cursor: "pointer",
                      display: "inline-flex",
                      alignItems: "center",
                      gap: "8px",
                    }}
                  >
                    <FileCode2 size={17} />
                    Inspecter le code de l'étudiant
                  </button>
                </div>

                {report.teacher_note && (
                  <p style={{ marginBottom: "14px", color: "var(--texte-secondaire)" }}>
                    <strong>Note actuelle :</strong> {report.teacher_note}
                  </p>
                )}

                <form
                  onSubmit={handleValidate}
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: "12px",
                    marginTop: "12px",
                  }}
                >
                  <label style={{ fontWeight: 600, fontSize: "14px" }}>
                    Décision pédagogique
                  </label>
                  <select
                    value={decision}
                    onChange={(e) =>
                      setDecision(e.target.value as TeacherDecision)
                    }
                    style={{
                      padding: "10px 12px",
                      border: "1px solid var(--bordure)",
                      borderRadius: "8px",
                      fontSize: "14px",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                    }}
                  >
                    <option value="approved">Valider la note (approuvé)</option>
                    <option value="oral_review_needed">
                      Échange oral nécessaire (2 min)
                    </option>
                    <option value="adjusted">Note ajustée après contrôle manuel</option>
                  </select>

                  <label style={{ fontWeight: 600, fontSize: "14px" }}>
                    Commentaire enseignant
                  </label>
                  <textarea
                    rows={3}
                    placeholder="Ex. : Code inspecté manuellement, note ajustée ou échange oral planifié..."
                    value={teacherNote}
                    onChange={(e) => setTeacherNote(e.target.value)}
                    style={{
                      padding: "10px 12px",
                      border: "1px solid var(--bordure)",
                      borderRadius: "8px",
                      fontSize: "14px",
                      fontFamily: "inherit",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                    }}
                  />

                  <div>
                    <button
                      type="submit"
                      className="rapport-bouton-principal"
                      style={{ border: "none", cursor: "pointer" }}
                      disabled={validating}
                    >
                      {validating
                        ? "Enregistrement..."
                        : "Enregistrer la décision"}
                    </button>
                  </div>

                  {validationMsg && (
                    <p
                      style={{
                        fontSize: "14px",
                        color: "var(--bleu-clair)",
                        margin: 0,
                      }}
                    >
                      {validationMsg}
                    </p>
                  )}
                </form>
              </section>
            )}

            <div className="rapport-actions">
              <Link
                to={`/suivi/${submissionId}`}
                className="rapport-bouton-secondaire"
              >
                ← Voir le suivi
              </Link>

              {isTeacher && (
                <Link to="/enseignant" className="rapport-bouton-secondaire">
                  Retour au tableau de bord enseignant
                </Link>
              )}

              <Link to="/" className="rapport-bouton-principal">
                Nouvelle soumission →
              </Link>
            </div>
          </>
        )}
      </div>

      {isTeacher && (
        <CodeInspectorModal
          submissionId={inspectorOpen ? submissionId : null}
          onClose={() => setInspectorOpen(false)}
        />
      )}
    </main>
  );
}

export default RapportPage;
