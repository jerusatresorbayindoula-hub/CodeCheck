import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  Check,
  CheckCircle2,
  Clock,
  Code2,
  FileBarChart2,
  FileText,
  FolderOpen,
  GraduationCap,
  Loader2,
  LogOut,
  Package,
  Plus,
  Share2,
} from "lucide-react";
import { listAssignments, listSubmissions } from "../api/client";
import CodeInspectorModal from "../components/CodeInspectorModal";
import { useAuth } from "../context/AuthContext";
import type { AssignmentOut, SubmissionListItem } from "../types/api";
import "./EnseignantPage.css";

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleString("fr-FR", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

function EnseignantPage() {
  const { user, signInTeacher, signUpTeacher, logout } = useAuth();
  const isTeacher = user?.role === "teacher";

  // Formulaire de connexion / inscription enseignant
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("prof@isi.sn");
  const [password, setPassword] = useState("CodeCheck2026!");
  const [fullName, setFullName] = useState("");
  const [classCode, setClassCode] = useState("");
  const [authError, setAuthError] = useState("");
  const [authLoading, setAuthLoading] = useState(false);

  // Donnees du tableau de bord
  const [assignments, setAssignments] = useState<AssignmentOut[]>([]);
  const [selectedTp, setSelectedTp] = useState("");
  const [copiedTpLink, setCopiedTpLink] = useState("");
  const [submissions, setSubmissions] = useState<SubmissionListItem[]>([]);
  const [loadingData, setLoadingData] = useState(false);
  const [dataError, setDataError] = useState("");
  const [inspectSubmissionId, setInspectSubmissionId] = useState<string | null>(
    null
  );

  function copyStudentLink(tpId: string) {
    const url = `${window.location.origin}/?tp=${encodeURIComponent(tpId)}#soumission`;
    navigator.clipboard?.writeText(url).catch(() => {});
    setCopiedTpLink(url);
    window.setTimeout(() => setCopiedTpLink(""), 4000);
  }

  useEffect(() => {
    if (!isTeacher) return;
    setLoadingData(true);
    setDataError("");

    Promise.all([
      listAssignments({ mine_only: true }),
      listSubmissions(selectedTp ? { assignment_id: selectedTp } : undefined),
    ])
      .then(([tps, subs]) => {
        setAssignments(tps);
        setSubmissions(subs);
      })
      .catch((err) => {
        setDataError(
          err instanceof Error
            ? err.message
            : "Impossible de charger les soumissions."
        );
      })
      .finally(() => setLoadingData(false));
  }, [isTeacher, selectedTp]);

  async function handleAuthSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setAuthError("");
    setAuthLoading(true);
    try {
      if (mode === "login") {
        await signInTeacher(email.trim(), password);
      } else {
        await signUpTeacher({
          full_name: fullName.trim(),
          email: email.trim(),
          password,
          class_code: classCode.trim() || undefined,
        });
      }
    } catch (err) {
      setAuthError(
        err instanceof Error ? err.message : "Échec de l'authentification."
      );
    } finally {
      setAuthLoading(false);
    }
  }

  const totalCount = submissions.length;
  const runningCount = submissions.filter(
    (s) => s.status === "queued" || s.status === "testing" || s.status === "analyzing"
  ).length;
  const readyCount = submissions.filter((s) => s.status === "ready").length;
  const activeAssignment =
    assignments.find((a) => a.id === selectedTp) || null;

  return (
    <main className="enseignant-page">
      <div className="enseignant-conteneur">
        <p className="enseignant-etiquette">CODECHECK · ESPACE PÉDAGOGIQUE</p>

        <h1>Espace enseignant</h1>

        <p className="enseignant-introduction">
          Consultez les travaux soumis dans vos classes, inspectez le code
          cloné des étudiants (y compris en cas d'échec d'exécution) et validez
          les décisions finales.
        </p>

        {!isTeacher ? (
          <section className="enseignant-soumissions">
            <div className="enseignant-section-entete">
              <div>
                <h2>
                  {mode === "login"
                    ? "Connexion enseignant"
                    : "Créer un compte enseignant"}
                </h2>
                <p>
                  Chaque enseignant accède uniquement aux TP et soumissions de
                  ses propres classes.
                </p>
              </div>
              <button
                type="button"
                className="enseignant-badge"
                style={{ border: "none", cursor: "pointer" }}
                onClick={() => {
                  setMode(mode === "login" ? "register" : "login");
                  setAuthError("");
                }}
              >
                {mode === "login"
                  ? "Créer un compte →"
                  : "← Déjà inscrit ? Connexion"}
              </button>
            </div>

            <form
              onSubmit={handleAuthSubmit}
              style={{
                display: "flex",
                flexDirection: "column",
                gap: "12px",
                maxWidth: "480px",
              }}
            >
              {mode === "register" && (
                <>
                  <label style={{ fontWeight: 600, fontSize: "14px" }}>
                    Nom complet
                  </label>
                  <input
                    type="text"
                    placeholder="Ex. : Prof. Ndiaye"
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    required
                    style={{
                      padding: "11px",
                      border: "1px solid var(--bordure)",
                      borderRadius: "8px",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                    }}
                  />

                  <label style={{ fontWeight: 600, fontSize: "14px" }}>
                    Code de classe (ex. L3GL-ISI)
                  </label>
                  <input
                    type="text"
                    placeholder="Ex. : M1GL-ISI"
                    value={classCode}
                    onChange={(e) => setClassCode(e.target.value)}
                    style={{
                      padding: "11px",
                      border: "1px solid var(--bordure)",
                      borderRadius: "8px",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                    }}
                  />
                </>
              )}

              <label style={{ fontWeight: 600, fontSize: "14px" }}>Email</label>
              <input
                type="email"
                placeholder="prof@isi.sn"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                style={{
                  padding: "11px",
                  border: "1px solid var(--bordure)",
                  borderRadius: "8px",
                  background: "var(--fond-secondaire)",
                  color: "var(--texte)",
                }}
              />

              <label style={{ fontWeight: 600, fontSize: "14px" }}>
                Mot de passe
              </label>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                style={{
                  padding: "11px",
                  border: "1px solid var(--bordure)",
                  borderRadius: "8px",
                  background: "var(--fond-secondaire)",
                  color: "var(--texte)",
                }}
              />

              {authError && (
                <p style={{ color: "#f87171", fontSize: "14px", margin: 0 }}>
                  {authError}
                </p>
              )}

              <button
                type="submit"
                className="bouton-principal"
                disabled={authLoading}
              >
                {authLoading
                  ? "Connexion..."
                  : mode === "login"
                    ? "Se connecter à l'espace enseignant"
                    : "Créer mon compte enseignant"}
              </button>

              {mode === "login" && (
                <p
                  style={{
                    fontSize: "12px",
                    color: "var(--texte-secondaire)",
                    margin: 0,
                  }}
                >
                  Compte démo pré-rempli : <code>prof@isi.sn</code> /{" "}
                  <code>CodeCheck2026!</code>
                </p>
              )}
            </form>
          </section>
        ) : (
          <>
            <section className="enseignant-bienvenue">
              <div>
                <h2>Bienvenue, {user.full_name}</h2>
                <p>
                  {user.classes.length > 0
                    ? `Classes gérées : ${user.classes.map((c) => c.code).join(", ")}.`
                    : "Retrouvez ici les soumissions et rapports de vos étudiants."}
                </p>
              </div>

              <div style={{ display: "flex", alignItems: "center", gap: "12px" }}>
                <span className="enseignant-illustration">
                  <GraduationCap size={30} strokeWidth={1.7} />
                </span>
                <button
                  type="button"
                  onClick={logout}
                  style={{
                    padding: "8px 12px",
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
                  <LogOut size={14} />
                  Déconnexion
                </button>
              </div>
            </section>

            <section className="enseignant-statistiques">
              <article className="enseignant-statistique">
                <span className="enseignant-stat-icone">
                  <FileText size={22} strokeWidth={1.8} />
                </span>
                <p className="enseignant-stat-label">Travaux soumis</p>
                <h2>{totalCount}</h2>
                <span>Dans vos classes</span>
              </article>

              <article className="enseignant-statistique">
                <span className="enseignant-stat-icone">
                  <Clock size={22} strokeWidth={1.8} />
                </span>
                <p className="enseignant-stat-label">Analyses en cours</p>
                <h2>{runningCount}</h2>
                <span>En file ou sandbox</span>
              </article>

              <article className="enseignant-statistique">
                <span className="enseignant-stat-icone">
                  <CheckCircle2 size={22} strokeWidth={1.8} />
                </span>
                <p className="enseignant-stat-label">Rapports disponibles</p>
                <h2>{readyCount}</h2>
                <span>Prêts pour validation</span>
              </article>
            </section>

            <section className="enseignant-soumissions">
              <div className="enseignant-section-entete">
                <div>
                  <h2>Dernières soumissions</h2>
                  <p>
                    Filtrez par TP, ouvrez un rapport ou inspectez directement
                    le code cloné de chaque étudiant.
                  </p>
                </div>

                <div
                  style={{
                    display: "flex",
                    gap: "10px",
                    alignItems: "center",
                    flexWrap: "wrap",
                  }}
                >
                  <select
                    aria-label="Filtrer par TP"
                    value={selectedTp}
                    onChange={(e) => setSelectedTp(e.target.value)}
                    style={{
                      padding: "8px 12px",
                      border: "1px solid var(--bordure)",
                      borderRadius: "8px",
                      fontSize: "13px",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                    }}
                  >
                    <option value="">Tous mes TP ({assignments.length})</option>
                    {assignments.map((tp) => (
                      <option key={tp.id} value={tp.id}>
                        {tp.id} ({tp.class_code})
                      </option>
                    ))}
                  </select>
                  {(selectedTp || assignments[0]?.id) && (
                    <button
                      type="button"
                      onClick={() =>
                        copyStudentLink(selectedTp || assignments[0].id)
                      }
                      style={{
                        padding: "8px 12px",
                        borderRadius: "8px",
                        border: "1px solid var(--bleu)",
                        background: "rgba(38, 132, 255, 0.14)",
                        color: "var(--bleu-clair)",
                        fontSize: "13px",
                        fontWeight: 600,
                        cursor: "pointer",
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "6px",
                      }}
                    >
                      {copiedTpLink ? (
                        <>
                          <Check size={14} /> Lien élève copié
                        </>
                      ) : (
                        <>
                          <Share2 size={14} /> Partager le lien (
                          {selectedTp || assignments[0].id})
                        </>
                      )}
                    </button>
                  )}
                  <span className="enseignant-badge">
                    {loadingData ? "Actualisation..." : `${totalCount} rendu(s)`}
                  </span>
                </div>
              </div>

              {activeAssignment &&
                activeAssignment.dependencies &&
                activeAssignment.dependencies.length > 0 && (
                  <div
                    style={{
                      marginBottom: "14px",
                      padding: "10px 14px",
                      borderRadius: "10px",
                      border: "1px solid var(--bordure)",
                      background: "var(--fond-secondaire)",
                      fontSize: "13px",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: "10px",
                      flexWrap: "wrap",
                    }}
                  >
                    <span style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                      <Package size={15} style={{ color: "var(--bleu-clair)" }} />
                      <strong>Image Docker du TP :</strong>{" "}
                      <code>{activeAssignment.docker_image}</code> (
                      {activeAssignment.dependencies.join(", ")})
                    </span>
                    <span
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "5px",
                        fontWeight: 600,
                        color:
                          activeAssignment.image_status === "ready"
                            ? "#4ade80"
                            : activeAssignment.image_status === "failed"
                              ? "#f87171"
                              : "var(--bleu-clair)",
                      }}
                    >
                      {activeAssignment.image_status === "building" && (
                        <>
                          <Loader2 size={14} /> Build en cours...
                        </>
                      )}
                      {activeAssignment.image_status === "ready" && (
                        <>
                          <CheckCircle2 size={14} /> Image prête
                        </>
                      )}
                      {activeAssignment.image_status === "failed" && (
                        <>
                          <AlertTriangle size={14} /> Échec build
                        </>
                      )}
                    </span>
                  </div>
                )}

              {dataError && (
                <p style={{ color: "#f87171", fontSize: "14px" }}>{dataError}</p>
              )}

              <div className="enseignant-table-conteneur">
                <table className="enseignant-table">
                  <thead>
                    <tr>
                      <th>Étudiant</th>
                      <th>TP / Classe</th>
                      <th>Date</th>
                      <th>Tests</th>
                      <th>Score</th>
                      <th>Statut / Signal</th>
                      <th>Actions</th>
                    </tr>
                  </thead>

                  <tbody>
                    {submissions.length === 0 ? (
                      <tr>
                        <td colSpan={7} className="enseignant-table-vide">
                          <span>
                            <FolderOpen size={28} strokeWidth={1.6} />
                          </span>
                          <strong>Aucune soumission à afficher</strong>
                          <p>
                            Les travaux soumis par vos étudiants apparaîtront
                            ici automatiquement.
                          </p>
                        </td>
                      </tr>
                    ) : (
                      submissions.map((sub) => (
                        <tr
                          key={sub.submission_id}
                          style={{ borderBottom: "1px solid var(--bordure)" }}
                        >
                          <td style={{ padding: "14px", fontWeight: 600 }}>
                            {sub.student_name}
                          </td>
                          <td style={{ padding: "14px" }}>
                            {sub.assignment_id}
                            {sub.class_code ? ` (${sub.class_code})` : ""}
                          </td>
                          <td
                            style={{
                              padding: "14px",
                              fontSize: "13px",
                              color: "var(--texte-secondaire)",
                            }}
                          >
                            {formatDate(sub.created_at)}
                          </td>
                          <td style={{ padding: "14px" }}>
                            {sub.tests_passed} / {sub.tests_total}
                          </td>
                          <td
                            style={{
                              padding: "14px",
                              fontWeight: 700,
                              color: "var(--bleu-clair)",
                            }}
                          >
                            {sub.score_total !== null &&
                            sub.score_total !== undefined
                              ? `${sub.score_total} / 100`
                              : "--"}
                          </td>
                          <td style={{ padding: "14px" }}>
                            <span
                              className="enseignant-badge"
                              style={
                                sub.status === "failed" ||
                                sub.flags.includes("tests_ok_but_low_understanding")
                                  ? {
                                      background: "rgba(239, 68, 68, 0.16)",
                                      color: "#f87171",
                                    }
                                  : sub.status === "ready"
                                    ? {
                                        background: "rgba(34, 197, 94, 0.16)",
                                        color: "#4ade80",
                                      }
                                    : undefined
                              }
                            >
                              {sub.status === "failed"
                                ? "Échec exécution"
                                : sub.flags.includes(
                                      "tests_ok_but_low_understanding"
                                    )
                                  ? "Écart compréhension"
                                  : sub.teacher_validation
                                    ? sub.teacher_validation
                                    : sub.status}
                            </span>
                          </td>
                          <td style={{ padding: "14px" }}>
                            <div
                              style={{
                                display: "flex",
                                alignItems: "center",
                                gap: "10px",
                                flexWrap: "wrap",
                              }}
                            >
                              <button
                                type="button"
                                onClick={() =>
                                  setInspectSubmissionId(sub.submission_id)
                                }
                                style={{
                                  padding: "6px 10px",
                                  borderRadius: "7px",
                                  border: "1px solid var(--bordure)",
                                  background: "var(--fond-secondaire)",
                                  color: "var(--texte)",
                                  fontSize: "12px",
                                  fontWeight: 600,
                                  cursor: "pointer",
                                  display: "inline-flex",
                                  alignItems: "center",
                                  gap: "5px",
                                }}
                                title="Inspecter manuellement le code cloné"
                              >
                                <Code2 size={14} />
                                Inspecter le code
                              </button>

                              <Link
                                to={`/rapport/${sub.submission_id}`}
                                style={{
                                  color: "var(--bleu-clair)",
                                  fontWeight: 600,
                                  fontSize: "13px",
                                  textDecoration: "none",
                                }}
                              >
                                Rapport →
                              </Link>
                            </div>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="enseignant-actions">
              <h2>Accès rapide</h2>

              <div className="enseignant-actions-grille">
                <Link to="/creer-tp" className="enseignant-action">
                  <span className="enseignant-action-icone">
                    <Plus size={20} strokeWidth={2} />
                  </span>
                  <div>
                    <h3>Créer un TP</h3>
                    <p>
                      Préparez un nouvel exercice et ses dépendances Docker.
                    </p>
                  </div>
                  <span className="enseignant-fleche">→</span>
                </Link>

                <Link to="/suivi" className="enseignant-action">
                  <span className="enseignant-action-icone">
                    <Activity size={20} strokeWidth={1.8} />
                  </span>
                  <div>
                    <h3>Suivre une analyse</h3>
                    <p>Consultez la dernière analyse en cours.</p>
                  </div>
                  <span className="enseignant-fleche">→</span>
                </Link>

                <Link to="/rapport" className="enseignant-action">
                  <span className="enseignant-action-icone">
                    <FileBarChart2 size={20} strokeWidth={1.8} />
                  </span>
                  <div>
                    <h3>Dernier rapport</h3>
                    <p>Ouvrez le dernier rapport consulté.</p>
                  </div>
                  <span className="enseignant-fleche">→</span>
                </Link>
              </div>
            </section>
          </>
        )}

        <div className="enseignant-retour">
          <Link to="/">← Retour à l'accueil</Link>
        </div>
      </div>

      {isTeacher && (
        <CodeInspectorModal
          submissionId={inspectSubmissionId}
          onClose={() => setInspectSubmissionId(null)}
        />
      )}
    </main>
  );
}

export default EnseignantPage;
