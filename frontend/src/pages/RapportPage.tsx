
import { useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  BarChart3,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardCheck,
  Code2,
  Cpu,
  FileCode2,
  FlaskConical,
  HelpCircle,
  Keyboard,
  Loader2,
  MessageSquareText,
  Shield,
  Sparkles,
  Wrench,
  X,
} from "lucide-react";
import {
  getLastSubmissionId,
  getReport,
  getSubmissionAuditSignals,
  getSubmissionFixProofs,
  setLastSubmissionId,
  validateReport,
  type SubmissionAuditSignalsResponse,
  type SubmissionFixProofItem,
  type SubmissionFixProofsResponse,
} from "../api/client";
import AgentGraphLive from "../components/AgentGraphLive";
import CodeInspectorModal from "../components/CodeInspectorModal";
import FixProverModal from "../components/FixProverModal";
import { useAuth } from "../context/AuthContext";
import type { ReportResponse, TeacherDecision } from "../types/api";
import "./RapportPage.css";

type Langue = "fr" | "en" | "wo";

const textes: Record<Langue, Record<string, string>> = {
  fr: {
    etiquette: "CODECHECK · RÉSULTATS",
    titre: "Rapport de compréhension",
    introduction: "Retrouvez les scores déterministes (40 % tests, 30 % questions, 30 % défi), les preuves d'exécution et les pistes d'amélioration.",
    aucunRapport: "Aucun rapport sélectionné",
    soumettreExplication: "Soumettez un TP ou sélectionnez une soumission depuis l'espace enseignant.",
    accueil: "Retour à l'accueil →",
    generation: "Génération du rapport...",
    preparation: "Calcul des scores et préparation des preuves d'exécution.",
    indisponible: "Rapport indisponible",
    suivi: "← Voir le suivi",
    inspecter: "Inspecter le code de l'étudiant",
    scoreGlobal: "Score global :",
    executionEchouee: "Échec de l'exécution automatique :",
    coherence: "Cohérence tests / compréhension satisfaisante",
    remarque: "Remarque de l'enseignant :",
    testsPublics: "Tests publics (40 %)",
    sandbox: "Exécution en environnement isolé",
    questionsCiblees: "Questions ciblées (30 %)",
    correctes: "correcte(s)",
    defiPratique: "Défi pratique (30 %)",
    testsCaches: "Validé par des tests cachés",
    preuves: "Preuves d'exécution et réponses aux questions",
    question: "Question",
    reponseDonnee: "Réponse donnée :",
    nonRepondue: "Sans réponse",
    reponseAttendue: "Réponse attendue :",
    corrigeMasque: "Corrigé masqué tant que la question n'est pas répondue",
    preuveExecution: "Preuve d'exécution :",
    conseils: "Conseils pour progresser",
    piste: "Piste d'amélioration",
    ficheOral: "Fiche d'oral",
    minutes: "minutes",
    point: "Point",
    questionPoser: "Question à poser :",
    explicationsLibres: "Explications libres de l'étudiant (non notées automatiquement)",
    reponseNote: "Réponse / note :",
    journal: "Journal du système multi-agent",
    etapes: "étapes",
    masquer: "Masquer",
    afficherTrace: "Afficher la trace",
    hybride: "Hybride (AST + LLM)",
    deterministe: "100 % déterministe",
    role: "Rôle :",
    decisionControle: "Décision et contrôle de l'enseignant",
    decisionExplication: "Validez directement la note proposée ou inspectez manuellement le code cloné de l'étudiant.",
    noteActuelle: "Note actuelle :",
    decisionPedagogique: "Décision pédagogique",
    approuver: "Valider la note (approuvée)",
    oralNecessaire: "Échange oral nécessaire (2 min)",
    ajuster: "Note ajustée après contrôle manuel",
    commentaire: "Commentaire de l'enseignant",
    commentairePlaceholder: "Ex. : Code inspecté manuellement, note ajustée ou échange oral planifié...",
    enregistrement: "Enregistrement...",
    enregistrerDecision: "Enregistrer la décision",
    decisionEnregistree: "Décision enregistrée avec succès.",
    erreurValidation: "Impossible d'enregistrer la validation.",
    tableauEnseignant: "Retour au tableau de bord enseignant",
    nouvelleSoumission: "Nouvelle soumission →",
    validApproved: "Validé par l'enseignant",
    validOral: "Échange oral demandé par l'enseignant",
    validAdjusted: "Note ajustée par l'enseignant",
    flagInProgress: "Évaluation en cours : terminez les questions et le défi pour obtenir le bilan complet",
    flagUnderstanding: "Écart entre la réussite des tests et la compréhension démontrée (échange oral conseillé)",
    flagNoTests: "Aucun test automatique n'a pu être exécuté",
    flagAuditCorrelation: "Signal contextuel Mode Audit (à contextualiser à l'oral)",
    student: "Étudiant",
    ligne: "ligne",
    erreurChargement: "Impossible de charger le rapport de compréhension.",
    tuteurTitre: "Approfondir ce TP avec le Tuteur IA",
    tuteurDesc: "Votre TP est terminé : posez vos questions au Tuteur IA (Gemini) pour comprendre en profondeur ce qui vous a échappé, découvrir d'autres façons de coder ce TP et obtenir des conseils pour progresser.",
    tuteurBouton: "Ouvrir le Tuteur IA post-TP →",
  },
  en: {
    etiquette: "CODECHECK · RESULTS",
    titre: "Understanding report",
    introduction: "View the deterministic scores (40% tests, 30% questions, 30% challenge), execution evidence and improvement suggestions.",
    aucunRapport: "No report selected",
    soumettreExplication: "Submit an assignment or select a submission from the teacher area.",
    accueil: "Back to home →",
    generation: "Generating report...",
    preparation: "Calculating scores and preparing execution evidence.",
    indisponible: "Report unavailable",
    suivi: "← View progress",
    inspecter: "Inspect student's code",
    scoreGlobal: "Overall score:",
    executionEchouee: "Automatic execution failed:",
    coherence: "Tests and demonstrated understanding are consistent",
    remarque: "Teacher's note:",
    testsPublics: "Public tests (40%)",
    sandbox: "Execution in an isolated environment",
    questionsCiblees: "Targeted questions (30%)",
    correctes: "correct",
    defiPratique: "Practical challenge (30%)",
    testsCaches: "Validated by hidden tests",
    preuves: "Execution evidence and answers",
    question: "Question",
    reponseDonnee: "Your answer:",
    nonRepondue: "Not answered",
    reponseAttendue: "Expected answer:",
    corrigeMasque: "The answer key remains hidden until the question is answered",
    preuveExecution: "Execution evidence:",
    conseils: "Tips for improvement",
    piste: "Improvement suggestion",
    ficheOral: "Oral review sheet",
    minutes: "minutes",
    point: "Item",
    questionPoser: "Question to ask:",
    explicationsLibres: "Student's free explanations (not automatically graded)",
    reponseNote: "Answer / note:",
    journal: "Multi-agent system log",
    etapes: "steps",
    masquer: "Hide",
    afficherTrace: "Show trace",
    hybride: "Hybrid (AST + LLM)",
    deterministe: "100% deterministic",
    role: "Role:",
    decisionControle: "Teacher decision and review",
    decisionExplication: "Approve the proposed grade directly or manually inspect the student's cloned code.",
    noteActuelle: "Current note:",
    decisionPedagogique: "Teaching decision",
    approuver: "Approve grade",
    oralNecessaire: "Oral review required (2 min)",
    ajuster: "Grade adjusted after manual review",
    commentaire: "Teacher's comment",
    commentairePlaceholder: "E.g. Code manually inspected, grade adjusted or oral review scheduled...",
    enregistrement: "Saving...",
    enregistrerDecision: "Save decision",
    decisionEnregistree: "Decision saved successfully.",
    erreurValidation: "Unable to save the validation.",
    tableauEnseignant: "Back to teacher dashboard",
    nouvelleSoumission: "New submission →",
    validApproved: "Approved by the teacher",
    validOral: "Oral review requested by the teacher",
    validAdjusted: "Grade adjusted by the teacher",
    flagInProgress: "Evaluation in progress: complete the questions and challenge to get the full report",
    flagUnderstanding: "Gap between test success and demonstrated understanding (oral review recommended)",
    flagNoTests: "No automated tests could be run",
    flagAuditCorrelation: "Autonomous Audit Mode correlation signal (review orally)",
    student: "Student",
    ligne: "line",
    erreurChargement: "Unable to load the understanding report.",
    tuteurTitre: "Deepen this assignment with the AI Tutor",
    tuteurDesc: "Your assignment is complete: ask the AI Tutor (Gemini) to explain tricky concepts in depth, show alternative ways to code this assignment, and give you personalized advice to improve.",
    tuteurBouton: "Open Post-TP AI Tutor →",
  },
  wo: {
    etiquette: "CODECHECK · NJUREEF",
    titre: "Rapportu xam-xam",
    introduction: "Xoolal sa poñ (40 % test yi, 30 % laaj yi, 30 % défi bi), seetlu doxalin yi ak li nga mën a gënal.",
    aucunRapport: "Amul rapport bu ñu tann",
    soumettreExplication: "Yónnee TP walla tann jëfandikoo ci bérébu jàngalekat bi.",
    accueil: "Dellu ci xët wu njëkk →",
    generation: "Mi ngi defar rapport bi...",
    preparation: "Mi ngi waññi poñ yi te waajal seetlu doxalin yi.",
    indisponible: "Rapport bi amul",
    suivi: "← Xool doxalin bi",
    inspecter: "Seetal kodu taalibe bi",
    scoreGlobal: "Poñ yu mépp:",
    executionEchouee: "Doxalin bu automatik bi antuwul:",
    coherence: "Test yi ak xam-xam bi dëppoo nañu",
    remarque: "Xelal bu jàngalekat bi:",
    testsPublics: "Test yu ñépp man a gis (40 %)",
    sandbox: "Doxalin ci béréb bu ñu tëj",
    questionsCiblees: "Laaj yu jublu (30 %)",
    correctes: "yu jub",
    defiPratique: "Défi bu jëf (30 %)",
    testsCaches: "Test yi nëbbu nangu nañu ko",
    preuves: "Seetlu doxalin yi ak tontu ci laaj yi",
    question: "Laaj",
    reponseDonnee: "Tontu bi nga joxe:",
    nonRepondue: "Tontuwul",
    reponseAttendue: "Tontu bi ñu seet:",
    corrigeMasque: "Tontu bi du feeñ ba nga tontu laaj bi",
    preuveExecution: "Seetlu doxalin bi:",
    conseils: "Ndigal ngir gën a yokk sa xam-xam",
    piste: "Li nga mën a gënal",
    ficheOral: "Xët ngir waxtaan",
    minutes: "simili",
    point: "Poñ",
    questionPoser: "Laaj bi ñu war a laaj:",
    explicationsLibres: "Leeral yu taalibe bi joxe (ñu duñu ko noté automatik)",
    reponseNote: "Tontu / note:",
    journal: "Jurnal bu sistem multi-agent bi",
    etapes: "jéego",
    masquer: "Nëbb",
    afficherTrace: "Wone trace bi",
    hybride: "Benn ci AST ak LLM",
    deterministe: "100 % deterministe",
    role: "Rool:",
    decisionControle: "Dogal ak seetlu bu jàngalekat bi",
    decisionExplication: "Nangu note bi walla seetal kodu taalibe bi ci sa bopp.",
    noteActuelle: "Note bu léegi:",
    decisionPedagogique: "Dogal bu jàngale",
    approuver: "Nangu note bi",
    oralNecessaire: "Waxtaan bu am solo (2 simili)",
    ajuster: "Note bi soppi nañu ko gannaaw seetlu",
    commentaire: "Xelal bu jàngalekat bi",
    commentairePlaceholder: "Misaal: Seetal nañu kod bi, soppi note bi walla waxtaan ñu waajal...",
    enregistrement: "Mi ngi aar...",
    enregistrerDecision: "Aar dogal bi",
    decisionEnregistree: "Dogal bi aar nañu ko.",
    erreurValidation: "Mëneesul aar dogal bi.",
    tableauEnseignant: "Dellu ci taablu jàngalekat bi",
    nouvelleSoumission: "Yónnee beneen TP →",
    validApproved: "Jàngalekat bi nangu na ko",
    validOral: "Jàngalekat bi laaj na waxtaan",
    validAdjusted: "Jàngalekat bi soppi na note bi",
    flagInProgress: "Seetlu bi mi ngi dox: matal laaj yi ak défi bi ngir am rapport bu mat",
    flagUnderstanding: "Am na wuute ci test yi ak xam-xam bi (waxtaan mooy baax)",
    flagNoTests: "Mëneesul doxal benn test bu automatik",
    flagAuditCorrelation: "Màndarga Mode Audit (ngir waxtaan ak taalibe bi)",
    student: "Taalibe",
    ligne: "rëdd",
    erreurChargement: "Mëneesul yebbi rapportu xam-xam bi.",
    tuteurTitre: "Gën a xam TP bii ak Ndimbalukaay IA bi",
    tuteurDesc: "Sa TP jeex na : laajal Ndimbalukaay IA (Gemini) mu leeral la li la jafe, wone la yeneen yooni bind kod bi te jox la ndigal ngir jëm kanam.",
    tuteurBouton: "Ubbi Ndimbalukaay IA gannaaw TP →",
  },
};

const FLAG_KEYS: Record<string, string> = {
  evaluation_in_progress: "flagInProgress",
  tests_ok_but_low_understanding: "flagUnderstanding",
  no_tests_executed: "flagNoTests",
  audit_correlation_signal: "flagAuditCorrelation",
};

const VALIDATION_KEYS: Record<string, string> = {
  approved: "validApproved",
  oral_review_needed: "validOral",
  adjusted: "validAdjusted",
};

function RapportPage() {
  const { i18n } = useTranslation();
  const langueBrute = i18n.resolvedLanguage?.split("-")[0];
  const langue: Langue =
    langueBrute === "en" || langueBrute === "wo" ? langueBrute : "fr";
  const t = (cle: string) => textes[langue][cle] ?? textes.fr[cle] ?? cle;

  const { submissionId: paramId } = useParams();
  const submissionId = paramId || getLastSubmissionId() || "";
  const { user, loading: authLoading } = useAuth();
  const isTeacher = user?.role === "teacher";

  const [report, setReport] = useState<ReportResponse | null>(null);
  const [chargement, setChargement] = useState(Boolean(submissionId));
  const [erreur, setErreur] = useState("");

  const [decision, setDecision] = useState<TeacherDecision>("approved");
  const [teacherNote, setTeacherNote] = useState("");
  const [validationMsg, setValidationMsg] = useState("");
  const [validating, setValidating] = useState(false);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [showAgentTrace, setShowAgentTrace] = useState(false);
  const [reviewTab, setReviewTab] = useState<"exigences" | "anomalies" | "soutenance" | "correctif">("exigences");
  const [fixData, setFixData] = useState<SubmissionFixProofsResponse | null>(null);
  const [auditSignals, setAuditSignals] = useState<SubmissionAuditSignalsResponse | null>(null);
  const [fixModalOpen, setFixModalOpen] = useState(false);

  useEffect(() => {
    if (!submissionId) {
      setChargement(false);
      return;
    }
    if (authLoading) return;

    let cancelled = false;
    setLastSubmissionId(submissionId);
    setChargement(true);
    setErreur("");
    setReport(null);
    setFixData(null);
    setAuditSignals(null);
    setValidationMsg("");
    // A63 : reinitialise decision, onglet et modales des changement de soumission
    setDecision("approved");
    setTeacherNote("");
    setReviewTab("exigences");
    setInspectorOpen(false);
    setFixModalOpen(false);
    setShowAgentTrace(false);

    Promise.all([
      getReport(submissionId),
      getSubmissionFixProofs(submissionId).catch(() => null),
      isTeacher ? getSubmissionAuditSignals(submissionId).catch(() => null) : Promise.resolve(null),
    ])
      .then(([data, fp, sigs]) => {
        if (cancelled) return;
        setReport(data);
        setFixData(fp);
        setAuditSignals(sigs);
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
        if (cancelled) return;
        setErreur(
          err instanceof Error ? err.message : t("erreurChargement")
        );
      })
      .finally(() => {
        if (!cancelled) setChargement(false);
      });

    return () => {
      cancelled = true;
    };
  }, [submissionId, isTeacher, user?.id, authLoading]);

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

      setValidationMsg(t("decisionEnregistree"));
    } catch (err) {
      setValidationMsg(
        err instanceof Error ? err.message : t("erreurValidation")
      );
    } finally {
      setValidating(false);
    }
  }

  const agentTrace = report?.agent_trace || [];

  return (
    <main className="rapport-page">
      <div className="rapport-conteneur">
        <p className="rapport-etiquette">{t("etiquette")}</p>
        <h1>{t("titre")}</h1>
        <p className="rapport-introduction">{t("introduction")}</p>

        {!submissionId ? (
          <section className="rapport-carte">
            <div className="rapport-icone">
              <BarChart3 size={28} strokeWidth={1.8} />
            </div>
            <h2>{t("aucunRapport")}</h2>
            <p>{t("soumettreExplication")}</p>
            <Link to="/" className="rapport-bouton-principal">
              {t("accueil")}
            </Link>
          </section>
        ) : chargement ? (
          <section className="rapport-carte">
            <div className="rapport-icone">
              <Loader2 size={28} strokeWidth={1.8} />
            </div>
            <h2>{t("generation")}</h2>
            <p>{t("preparation")}</p>
          </section>
        ) : erreur || !report ? (
          <section className="rapport-carte">
            <div className="rapport-icone">
              <AlertTriangle size={28} strokeWidth={1.8} />
            </div>
            <h2>{t("indisponible")}</h2>
            <p style={{ color: "#f87171" }}>
              {erreur || t("erreurChargement")}
            </p>
            <div style={{ display: "flex", gap: "10px", justifyContent: "center", flexWrap: "wrap" }}>
              <Link to={`/suivi/${submissionId}`} className="rapport-bouton-secondaire">
                {t("suivi")}
              </Link>
              {isTeacher && (
                <button
                  type="button"
                  onClick={() => setInspectorOpen(true)}
                  className="rapport-bouton-principal"
                  style={{ border: "none", cursor: "pointer", display: "inline-flex", alignItems: "center", gap: "8px" }}
                >
                  <FileCode2 size={16} />
                  {t("inspecter")}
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
                {report.student_name} — {t("scoreGlobal")}{" "}
                <strong>{report.scores.total} / 100</strong>
              </h2>
              <p>{report.explanation}</p>

              {report.status === "failed" && report.error && (
                <div style={{ marginTop: "12px", padding: "12px 14px", borderRadius: "10px", border: "1px solid rgba(239, 68, 68, 0.35)", background: "rgba(239, 68, 68, 0.1)", color: "var(--texte)", fontSize: "14px", textAlign: "left" }}>
                  <strong>{t("executionEchouee")}</strong> {report.error}
                </div>
              )}

              <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "center", gap: "10px", marginTop: "12px" }}>
                {report.flags.length > 0 ? (
                  report.flags.map((flag) => (
                    <span className="rapport-statut" key={flag}>
                      {FLAG_KEYS[flag] ? t(FLAG_KEYS[flag]) : flag}
                    </span>
                  ))
                ) : (
                  <span className="rapport-statut" style={{ background: "rgba(34, 197, 94, 0.16)", color: "#4ade80" }}>
                    {t("coherence")}
                  </span>
                )}

                {report.teacher_validation && (
                  <span className="rapport-statut" style={{ background: "rgba(38, 132, 255, 0.16)", color: "var(--bleu-clair)" }}>
                    {VALIDATION_KEYS[report.teacher_validation]
                      ? t(VALIDATION_KEYS[report.teacher_validation])
                      : report.teacher_validation}
                  </span>
                )}
              </div>

              {!isTeacher && report.teacher_note && (
                <p style={{ marginTop: "14px", color: "var(--texte-secondaire)", fontSize: "14px" }}>
                  <strong>{t("remarque")}</strong> {report.teacher_note}
                </p>
              )}
            </section>

            <div
              role="tablist"
              aria-label="Revue complète en 4 onglets"
              style={{
                display: "flex",
                flexWrap: "wrap",
                gap: "8px",
                margin: "18px 0 20px",
              }}
            >
              {(
                [
                  { id: "exigences", label: "1. Exigences & Scores" },
                  {
                    id: "anomalies",
                    label: `2. Anomalies & Exécutions (${fixData?.anomalies_grouped.length || 0})`,
                  },
                  {
                    id: "soutenance",
                    label: `3. Soutenance QLC & Fiche d'oral (${report.details.length})`,
                  },
                  {
                    id: "correctif",
                    label: `4. Correctif Prouvé & Validation (${fixData?.fix_proofs.length || 0})`,
                  },
                ] as const
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={reviewTab === tab.id}
                  onClick={() => setReviewTab(tab.id)}
                  style={{
                    padding: "9px 14px",
                    borderRadius: "9px",
                    border:
                      reviewTab === tab.id
                        ? "1.5px solid var(--bleu)"
                        : "1px solid var(--bordure)",
                    background:
                      reviewTab === tab.id
                        ? "rgba(38, 132, 255, 0.16)"
                        : "var(--fond-secondaire)",
                    color:
                      reviewTab === tab.id
                        ? "var(--bleu-clair)"
                        : "var(--texte-secondaire)",
                    fontWeight: 600,
                    fontSize: "13.5px",
                    cursor: "pointer",
                  }}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {reviewTab === "exigences" && (
              <>
                <section className="rapport-statistiques">
                  <article className="rapport-statistique">
                    <span className="rapport-statistique-icone"><FlaskConical size={22} strokeWidth={1.8} /></span>
                    <h3>{t("testsPublics")}</h3>
                    <p>{report.scores.tests} <small>/ 40</small></p>
                    <span>{t("sandbox")}</span>
                  </article>

                  <article className="rapport-statistique">
                    <span className="rapport-statistique-icone"><HelpCircle size={22} strokeWidth={1.8} /></span>
                    <h3>{t("questionsCiblees")}</h3>
                    <p>{report.scores.questions} <small>/ 30</small></p>
                    <span>
                      {report.details.filter((d) => d.correct).length} / {report.details.length} {t("correctes")}
                    </span>
                  </article>

                  <article className="rapport-statistique">
                    <span className="rapport-statistique-icone"><Code2 size={22} strokeWidth={1.8} /></span>
                    <h3>{t("defiPratique")}</h3>
                    <p>{report.scores.challenge} <small>/ 30</small></p>
                    <span>{t("testsCaches")}</span>
                  </article>
                </section>

                {((report.requirements_coverage && report.requirements_coverage.length > 0) ||
                  report.coverage_summary) && (
                  <section className="rapport-conseils">
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "10px",
                        flexWrap: "wrap",
                        marginBottom: "12px",
                      }}
                    >
                      <h2 style={{ margin: 0, display: "inline-flex", alignItems: "center", gap: "8px" }}>
                        <CheckCircle2 size={19} style={{ color: "var(--bleu-clair)" }} />
                        Couverture des exigences (3 états)
                      </h2>
                      {(() => {
                        const items = report.requirements_coverage || [];
                        const summary = report.coverage_summary || {
                          total: items.length,
                          verified: items.filter((r) => r.status === "verified").length,
                          failed: items.filter((r) => r.status === "failed").length,
                          unverified: items.filter((r) => r.status === "unverified").length,
                        };
                        return (
                          <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", fontSize: "12px", fontWeight: 600 }}>
                            <span style={{ padding: "3px 9px", borderRadius: "999px", background: "rgba(34, 197, 94, 0.16)", color: "#4ade80", border: "1px solid rgba(34, 197, 94, 0.35)" }}>
                              Vérifiées : {summary.verified}
                            </span>
                            <span style={{ padding: "3px 9px", borderRadius: "999px", background: "rgba(239, 68, 68, 0.16)", color: "#f87171", border: "1px solid rgba(239, 68, 68, 0.35)" }}>
                              En échec : {summary.failed}
                            </span>
                            <span style={{ padding: "3px 9px", borderRadius: "999px", background: "rgba(245, 158, 11, 0.16)", color: "#fbbf24", border: "1px solid rgba(245, 158, 11, 0.35)" }}>
                              Non vérifiées : {summary.unverified}
                            </span>
                          </div>
                        );
                      })()}
                    </div>

                    {report.requirements_coverage && report.requirements_coverage.length > 0 && (
                      <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                        {report.requirements_coverage.map((req) => {
                          const badgeStyle =
                            req.status === "verified"
                              ? { background: "rgba(34, 197, 94, 0.16)", color: "#4ade80", border: "1px solid rgba(34, 197, 94, 0.35)" }
                              : req.status === "failed"
                                ? { background: "rgba(239, 68, 68, 0.16)", color: "#f87171", border: "1px solid rgba(239, 68, 68, 0.35)" }
                                : { background: "rgba(245, 158, 11, 0.16)", color: "#fbbf24", border: "1px solid rgba(245, 158, 11, 0.35)" };
                          const fallbackLabel =
                            req.status === "verified"
                              ? "Vérifiée"
                              : req.status === "failed"
                                ? "En échec"
                                : "Non vérifiée";
                          return (
                            <div
                              key={req.id}
                              style={{
                                padding: "12px 14px",
                                borderRadius: "10px",
                                border: "1px solid var(--bordure)",
                                background: "var(--fond-secondaire)",
                              }}
                            >
                              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px", flexWrap: "wrap", marginBottom: "4px" }}>
                                <strong style={{ fontSize: "14px" }}>
                                  <code>{req.id}</code> — {req.title}
                                </strong>
                                <span
                                  style={{
                                    ...badgeStyle,
                                    fontSize: "11.5px",
                                    fontWeight: 700,
                                    padding: "3px 9px",
                                    borderRadius: "999px",
                                  }}
                                >
                                  {req.label || fallbackLabel}
                                </span>
                              </div>
                              {req.reason && (
                                <p style={{ margin: "4px 0", fontSize: "13px", color: "var(--texte-secondaire)" }}>
                                  {req.reason}
                                </p>
                              )}
                              {req.counts && req.counts.total > 0 && (
                                <p style={{ margin: "4px 0 0", fontSize: "12px", color: "var(--texte-secondaire)" }}>
                                  Tests liés : <strong>{req.counts.passed} / {req.counts.total}</strong> réussis
                                  {req.counts.failed > 0 ? ` (${req.counts.failed} en échec)` : ""}
                                </p>
                              )}
                              {req.missing_tests && req.missing_tests.length > 0 && (
                                <p style={{ margin: "4px 0 0", fontSize: "12px", color: "#fbbf24" }}>
                                  Tests manquants : <code>{req.missing_tests.join(", ")}</code>
                                </p>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </section>
                )}

                <section className="rapport-conseils">
                  <h2>{t("conseils")}</h2>
                  {report.refactor_suggestions.map((suggestion, idx) => (
                    <div className="rapport-conseil" key={idx}>
                      <span>{String(idx + 1).padStart(2, "0")}</span>
                      <div>
                        <h3>{t("piste")} {idx + 1}</h3>
                        <p>{suggestion}</p>
                      </div>
                    </div>
                  ))}
                </section>
              </>
            )}

            {reviewTab === "anomalies" && (
              <>
                <AgentGraphLive submissionId={submissionId} replayMode />

                <section className="rapport-conseils">
                  <h2>Anomalies regroupées par cause racine (0 LLM)</h2>
                  {!fixData || fixData.anomalies_grouped.length === 0 ? (
                    <p style={{ color: "#4ade80", margin: 0 }}>
                      Aucune anomalie de test public détectée sur cette soumission.
                    </p>
                  ) : (
                    fixData.anomalies_grouped.map((grp) => (
                      <div className="rapport-conseil" key={grp.cluster_id}>
                        <span style={{ background: "rgba(239, 68, 68, 0.16)", color: "#f87171" }}>
                          {grp.count}x
                        </span>
                        <div>
                          <h3>{grp.cluster_title_fr}</h3>
                          <p style={{ margin: "4px 0" }}>{grp.root_cause_fr}</p>
                          <p style={{ margin: "4px 0", fontSize: "13px", color: "#4ade80" }}>
                            Piste : {grp.hint_fr}
                          </p>
                          <p style={{ margin: "4px 0 0", fontSize: "12.5px", color: "var(--texte-secondaire)" }}>
                            Tests impactés : <code>{grp.affected_tests.join(", ")}</code>
                          </p>
                        </div>
                      </div>
                    ))
                  )}
                </section>

                {isTeacher && agentTrace.length > 0 && (
                  <section className="rapport-conseils">
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "12px", flexWrap: "wrap" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                        <Cpu size={20} strokeWidth={1.8} style={{ color: "var(--bleu-clair)" }} />
                        <h2 style={{ margin: 0 }}>{t("journal")} ({agentTrace.length} {t("etapes")})</h2>
                      </div>
                      <button type="button" onClick={() => setShowAgentTrace((v) => !v)} style={{ padding: "7px 12px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)", color: "var(--texte)", cursor: "pointer", fontSize: "13px", display: "inline-flex", alignItems: "center", gap: "6px" }}>
                        {showAgentTrace ? <>{t("masquer")} <ChevronUp size={15} /></> : <>{t("afficherTrace")} <ChevronDown size={15} /></>}
                      </button>
                    </div>

                    {showAgentTrace && (
                      <div style={{ display: "flex", flexDirection: "column", gap: "10px", marginTop: "14px" }}>
                        {agentTrace.map((step, i) => (
                          <div key={`${step.agent}-${step.action}-${i}`} style={{ padding: "12px 14px", borderRadius: "10px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px", flexWrap: "wrap", marginBottom: "4px" }}>
                              <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                                <strong>{step.agent}</strong>
                                <span style={{ fontSize: "11px", fontWeight: 600, padding: "2px 8px", borderRadius: "999px", border: "1px solid var(--bordure)", background: step.uses_llm ? "rgba(38, 132, 255, 0.16)" : "rgba(34, 197, 94, 0.14)", color: step.uses_llm ? "var(--bleu-clair)" : "#4ade80" }}>
                                  {step.uses_llm ? t("hybride") : t("deterministe")}
                                </span>
                              </div>
                              <span style={{ fontSize: "12px", color: "var(--texte-secondaire)" }}>{step.duration_ms} ms</span>
                            </div>
                            <p style={{ margin: "2px 0", fontSize: "13px", color: "var(--texte)" }}>{step.summary}</p>
                            <p style={{ margin: 0, fontSize: "12px", color: "var(--texte-secondaire)" }}>{t("role")} {step.role}</p>
                          </div>
                        ))}
                      </div>
                    )}
                  </section>
                )}
              </>
            )}

            {reviewTab === "soutenance" && (
              <>
                {report.details.length > 0 && (
                  <section className="rapport-conseils">
                    <h2>{t("preuves")}</h2>
                    {report.details.map((item, idx) => (
                      <div className="rapport-conseil" key={item.question_id}>
                        <span style={item.correct ? { background: "rgba(34, 197, 94, 0.16)", color: "#4ade80", display: "inline-flex", alignItems: "center", justifyContent: "center" } : { background: "rgba(239, 68, 68, 0.16)", color: "#f87171", display: "inline-flex", alignItems: "center", justifyContent: "center" }}>
                          {item.correct ? <Check size={16} strokeWidth={2.4} /> : <X size={16} strokeWidth={2.4} />}
                        </span>
                        <div>
                          <h3>
                            {t("question")} {idx + 1} — {item.target.file} · <code>{item.target.function}()</code> ({t("ligne")} {item.target.lineno})
                          </h3>
                          <p>
                            {t("reponseDonnee")} <strong>{item.given || t("nonRepondue")}</strong>
                            {item.expected ? <> | {t("reponseAttendue")} <strong>{item.expected}</strong></> : ` | ${t("corrigeMasque")}`}
                          </p>
                          {item.evidence && <p>{t("preuveExecution")} <code>{item.evidence}</code></p>}
                        </div>
                      </div>
                    ))}
                  </section>
                )}

                {isTeacher && report.oral_sheet && (
                  <section className="rapport-conseils">
                    <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "6px" }}>
                      <ClipboardCheck size={20} strokeWidth={1.8} style={{ color: "var(--bleu-clair)" }} />
                      <h2 style={{ margin: 0 }}>{t("ficheOral")} ({report.oral_sheet.duration_minutes} {t("minutes")})</h2>
                    </div>
                    <p style={{ margin: "0 0 14px", fontSize: "14px", color: "var(--texte-secondaire)" }}>{report.oral_sheet.summary}</p>

                    {report.oral_sheet.points.length > 0 && (
                      <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                        {report.oral_sheet.points.map((pt, idx) => (
                          <div key={`${pt.function}-${idx}`} style={{ padding: "12px 14px", borderRadius: "10px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                            <div style={{ fontWeight: 600, fontSize: "14px", marginBottom: "4px" }}>
                              {t("point")} {idx + 1} — {pt.file} · <code>{pt.function}()</code> ({t("ligne")} {pt.lineno})
                            </div>
                            <p style={{ margin: "2px 0", fontSize: "13px", color: "var(--texte-secondaire)" }}>{t("preuveExecution")} <code>{pt.evidence}</code></p>
                            <p style={{ margin: "4px 0", fontSize: "13px", color: "var(--texte)" }}><strong>{t("questionPoser")}</strong> {pt.suggested_question}</p>
                          </div>
                        ))}
                      </div>
                    )}

                    {report.oral_sheet.free_text_answers.length > 0 && (
                      <div style={{ marginTop: "14px" }}>
                        <h3 style={{ fontSize: "14px", display: "inline-flex", alignItems: "center", gap: "6px", marginBottom: "8px" }}>
                          <MessageSquareText size={16} /> {t("explicationsLibres")}
                        </h3>
                        <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
                          {report.oral_sheet.free_text_answers.map((ft, idx) => (
                            <div key={idx} style={{ padding: "10px 12px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond)", fontSize: "13px" }}>
                              <div><strong>{ft.function}()</strong> — {ft.question}</div>
                              {ft.answer && (
                                <div style={{ marginTop: "4px", color: "var(--texte)" }}>
                                  {t("reponseNote")} <strong>{ft.answer}</strong>
                                </div>
                              )}
                              {ft.note && ft.note !== ft.answer && (
                                <div style={{ marginTop: "4px", fontSize: "12px", color: "var(--texte-secondaire)" }}>
                                  {ft.note}
                                </div>
                              )}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </section>
                )}

                {report.vscode_typing_proof && (
                  <section className="rapport-conseils">
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "10px", flexWrap: "wrap", marginBottom: "10px" }}>
                      <h2 style={{ margin: 0, display: "inline-flex", alignItems: "center", gap: "8px" }}>
                        <Keyboard size={19} style={{ color: "var(--bleu-clair)" }} />
                        Preuve de rédaction VS Code (Compagnon)
                      </h2>
                      {(() => {
                        const vc = report.vscode_typing_proof.verdict_code;
                        const style =
                          vc === "authentic_progressive"
                            ? { background: "rgba(34, 197, 94, 0.16)", color: "#4ade80", border: "1px solid rgba(34, 197, 94, 0.35)" }
                            : vc === "mixed_editing"
                              ? { background: "rgba(38, 132, 255, 0.16)", color: "var(--bleu-clair)", border: "1px solid rgba(38, 132, 255, 0.35)" }
                              : vc === "high_paste_ratio"
                                ? { background: "rgba(251, 146, 60, 0.16)", color: "#fb923c", border: "1px solid rgba(251, 146, 60, 0.4)" }
                                : { background: "rgba(239, 68, 68, 0.16)", color: "#f87171", border: "1px solid rgba(239, 68, 68, 0.35)" };
                        const label =
                          vc === "authentic_progressive"
                            ? "Rédaction progressive authentique"
                            : vc === "mixed_editing"
                              ? "Rédaction mixte vérifiée"
                              : vc === "high_paste_ratio"
                                ? "Fort ratio de copier-coller (signal neutre)"
                                : "Signature / intégrité non vérifiée";
                        return (
                          <span style={{ ...style, fontSize: "12px", fontWeight: 700, padding: "4px 10px", borderRadius: "999px" }}>
                            {label}
                          </span>
                        );
                      })()}
                    </div>

                    <p style={{ margin: "0 0 12px", fontSize: "13.5px", color: "var(--texte-secondaire)" }}>
                      {report.vscode_typing_proof.summary_fr}
                    </p>

                    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", fontSize: "12.5px" }}>
                      <span style={{ padding: "5px 10px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                        Signature HMAC : <strong style={{ color: report.vscode_typing_proof.signature_valid ? "#4ade80" : "#f87171" }}>{report.vscode_typing_proof.signature_valid ? "Valide" : "Invalide"}</strong>
                      </span>
                      <span style={{ padding: "5px 10px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                        Hash SHA-256 : <strong style={{ color: report.vscode_typing_proof.content_hash_match ? "#4ade80" : "#f87171" }}>{report.vscode_typing_proof.content_hash_match ? "Conforme" : "Divergent"}</strong>
                      </span>
                      {typeof report.vscode_typing_proof.keystrokes === "number" && (
                        <span style={{ padding: "5px 10px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                          Frappes : <strong>{report.vscode_typing_proof.keystrokes}</strong>
                        </span>
                      )}
                      {typeof report.vscode_typing_proof.typed_chars === "number" && (
                        <span style={{ padding: "5px 10px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                          Saisis : <strong>{report.vscode_typing_proof.typed_chars} car.</strong>
                        </span>
                      )}
                      {typeof report.vscode_typing_proof.pasted_chars === "number" && (
                        <span style={{ padding: "5px 10px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                          Collés : <strong>{report.vscode_typing_proof.pasted_chars} car.</strong>
                          {typeof report.vscode_typing_proof.paste_ratio === "number"
                            ? ` (${Math.round(report.vscode_typing_proof.paste_ratio * 100)} %)`
                            : ""}
                        </span>
                      )}
                      {typeof report.vscode_typing_proof.active_seconds === "number" && (
                        <span style={{ padding: "5px 10px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                          Édition active : <strong>{report.vscode_typing_proof.active_seconds}s</strong>
                        </span>
                      )}
                    </div>
                  </section>
                )}

                {isTeacher && report.exam_telemetry && (
                  <section className="rapport-conseils">
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "10px", flexWrap: "wrap", marginBottom: "10px" }}>
                      <h2 style={{ margin: 0, display: "inline-flex", alignItems: "center", gap: "8px" }}>
                        <Shield size={19} style={{ color: "var(--bleu-clair)" }} />
                        Télémétrie Salle d'Examen (Enseignant — 0 LLM)
                      </h2>
                      <span
                        style={{
                          fontSize: "12px",
                          fontWeight: 700,
                          padding: "4px 10px",
                          borderRadius: "999px",
                          border: "1px solid var(--bordure)",
                          background: report.exam_telemetry.desktop_exam_mode
                            ? "rgba(38, 132, 255, 0.16)"
                            : "var(--fond-secondaire)",
                          color: report.exam_telemetry.desktop_exam_mode
                            ? "var(--bleu-clair)"
                            : "var(--texte-secondaire)",
                        }}
                      >
                        {report.exam_telemetry.desktop_exam_mode
                          ? "Salle d'Examen Desktop"
                          : "Navigateur Web"}
                      </span>
                    </div>

                    <p style={{ margin: "0 0 12px", fontSize: "13.5px", color: "var(--texte-secondaire)" }}>
                      {report.exam_telemetry.summary_fr}
                    </p>

                    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", fontSize: "12.5px" }}>
                      <span style={{ padding: "5px 10px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                        Pertes de focus : <strong>{report.exam_telemetry.blur_count}</strong>
                      </span>
                      <span style={{ padding: "5px 10px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                        Alt+Tab : <strong>{report.exam_telemetry.alt_tab_count}</strong>
                      </span>
                      <span style={{ padding: "5px 10px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                        Sorties plein écran : <strong>{report.exam_telemetry.fullscreen_exit_count}</strong>
                      </span>
                      <span style={{ padding: "5px 10px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                        Collages &gt; 80 car. : <strong>{report.exam_telemetry.large_paste_count}</strong>
                        {report.exam_telemetry.total_pasted_chars
                          ? ` (${report.exam_telemetry.total_pasted_chars} car.)`
                          : ""}
                      </span>
                      <span style={{ padding: "5px 10px", borderRadius: "8px", border: "1px solid var(--bordure)", background: "var(--fond-secondaire)" }}>
                        Temps hors fenêtre : <strong>{(report.exam_telemetry.total_unfocused_ms / 1000).toFixed(1)}s</strong>
                      </span>
                    </div>

                    {report.exam_telemetry.events && report.exam_telemetry.events.length > 0 && (
                      <div style={{ marginTop: "12px", display: "flex", flexDirection: "column", gap: "6px" }}>
                        {report.exam_telemetry.events.slice(-8).map((ev, idx) => (
                          <div
                            key={`${ev.event_type}-${ev.timestamp || idx}`}
                            style={{
                              padding: "7px 10px",
                              borderRadius: "8px",
                              border: "1px solid var(--bordure)",
                              background: "var(--fond)",
                              fontSize: "12px",
                              color: "var(--texte-secondaire)",
                              display: "flex",
                              justifyContent: "space-between",
                              gap: "8px",
                              flexWrap: "wrap",
                            }}
                          >
                            <span>
                              <code>{ev.event_type}</code>
                              {ev.phase ? ` (${ev.phase})` : ""}
                              {ev.detail ? ` — ${ev.detail}` : ""}
                            </span>
                            <span>
                              {ev.duration_ms ? `${(ev.duration_ms / 1000).toFixed(1)}s` : ""}
                              {ev.pasted_chars ? `${ev.pasted_chars} car.` : ""}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </section>
                )}

                {isTeacher && auditSignals && (
                  <section className="rapport-conseils">
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px", flexWrap: "wrap", marginBottom: "8px" }}>
                      <h2 style={{ margin: 0 }}>
                        Signaux de corrélation Mode Audit (0 LLM)
                      </h2>
                      <span
                        style={{
                          fontSize: "12px",
                          fontWeight: 600,
                          padding: "4px 10px",
                          borderRadius: "999px",
                          border: "1px solid var(--bordure)",
                          background: auditSignals.allow_self_audit
                            ? "rgba(34, 197, 94, 0.14)"
                            : auditSignals.count > 0
                              ? "rgba(251, 146, 60, 0.16)"
                              : "rgba(34, 197, 94, 0.14)",
                          color: auditSignals.allow_self_audit
                            ? "#4ade80"
                            : auditSignals.count > 0
                              ? "#fb923c"
                              : "#4ade80",
                        }}
                      >
                        {auditSignals.allow_self_audit
                          ? "Auto-audit autorisé sur ce TP"
                          : auditSignals.count > 0
                            ? `${auditSignals.count} signal(aux) factuel(s)`
                            : "Aucun signal détecté"}
                      </span>
                    </div>

                    {auditSignals.signals.length === 0 ? (
                      <p style={{ margin: 0, fontSize: "13.5px", color: "var(--texte-secondaire)" }}>
                        {auditSignals.allow_self_audit
                          ? "Ce TP autorise explicitement le Mode Audit Autonome avant rendu (0 % faux positifs)."
                          : "Aucun audit préalable similaire à cette copie n'a été détecté avant le rendu."}
                      </p>
                    ) : (
                      <div style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
                        {auditSignals.signals.map((sig, idx) => (
                          <div
                            key={`${sig.audit_id || idx}`}
                            style={{
                              padding: "12px 14px",
                              borderRadius: "10px",
                              border: "1px solid rgba(251, 146, 60, 0.4)",
                              background: "var(--fond-secondaire)",
                              fontSize: "13px",
                            }}
                          >
                            <div style={{ fontWeight: 600, marginBottom: "4px" }}>
                              {sig.same_account ? "Audit préalable (même compte)" : "Audit préalable (autre compte)"}
                              {typeof sig.ast_similarity_pct === "number"
                                ? ` · Similarité AST ${sig.ast_similarity_pct} %`
                                : ""}
                              {typeof sig.signature_similarity_pct === "number"
                                ? ` · Signatures ${sig.signature_similarity_pct} %`
                                : ""}
                            </div>
                            <p style={{ margin: 0, color: "var(--texte-secondaire)" }}>
                              {sig.signal_fr ||
                                "Similarité factuelle détectée entre un audit autonome et cette soumission (à vérifier à l'oral)."}
                            </p>
                          </div>
                        ))}
                      </div>
                    )}
                  </section>
                )}
              </>
            )}

            {reviewTab === "correctif" && (
              <>
                <section className="rapport-conseils">
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "12px", flexWrap: "wrap", marginBottom: "10px" }}>
                    <div>
                      <h2 style={{ margin: "0 0 4px", display: "inline-flex", alignItems: "center", gap: "8px" }}>
                        <Wrench size={18} style={{ color: "var(--bleu-clair)" }} />
                        Prouver un correctif (Copie isolée + Diff)
                      </h2>
                      <p style={{ margin: 0, fontSize: "13.5px", color: "var(--texte-secondaire)" }}>
                        {fixData?.reason || "Testez une correction sur copie isolée sans altérer la note officielle."}
                      </p>
                    </div>
                    {fixData?.can_prove_fix && (
                      <button
                        type="button"
                        className="rapport-bouton-principal"
                        style={{ border: "none", cursor: "pointer", display: "inline-flex", alignItems: "center", gap: "7px" }}
                        onClick={() => setFixModalOpen(true)}
                      >
                        <Wrench size={15} /> Prouver un correctif
                      </button>
                    )}
                  </div>

                  {fixData && fixData.fix_proofs.length > 0 && (
                    <div style={{ display: "flex", flexDirection: "column", gap: "10px", marginTop: "12px" }}>
                      {fixData.fix_proofs.map((fp) => (
                        <div
                          key={fp.proof_id}
                          style={{
                            padding: "12px 14px",
                            borderRadius: "10px",
                            border: `1px solid ${fp.is_proven_green ? "#4ade80" : "var(--bordure)"}`,
                            background: "var(--fond-secondaire)",
                          }}
                        >
                          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "8px", marginBottom: "6px" }}>
                            <strong style={{ color: fp.is_proven_green ? "#4ade80" : "#fb923c" }}>
                              {fp.is_proven_green
                                ? "Correctif prouvé au vert en sandbox"
                                : "Correctif testé en sandbox"}{" "}
                              ({fp.before.passed}/{fp.before.total} → {fp.after.passed}/{fp.after.total})
                            </strong>
                            <span style={{ fontSize: "12px", color: "var(--texte-secondaire)" }}>
                              {fp.execution_ms} ms · Note officielle figée
                            </span>
                          </div>
                          {fp.unified_diff && (
                            <pre style={{ margin: 0, padding: "8px 10px", borderRadius: "8px", background: "#0b1120", color: "#e2e8f0", fontSize: "12px", overflowX: "auto" }}>
                              {fp.unified_diff}
                            </pre>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </section>

                {isTeacher && (
                  <section className="rapport-conseils">
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "12px", flexWrap: "wrap", marginBottom: "14px" }}>
                      <div>
                        <h2 style={{ margin: "0 0 4px" }}>{t("decisionControle")}</h2>
                        <p style={{ margin: 0, fontSize: "14px", color: "var(--texte-secondaire)" }}>{t("decisionExplication")}</p>
                      </div>
                      <button type="button" onClick={() => setInspectorOpen(true)} style={{ padding: "10px 16px", borderRadius: "10px", border: "1px solid var(--bleu)", background: "rgba(38, 132, 255, 0.16)", color: "var(--bleu-clair)", fontWeight: 600, fontSize: "14px", cursor: "pointer", display: "inline-flex", alignItems: "center", gap: "8px" }}>
                        <FileCode2 size={17} /> {t("inspecter")}
                      </button>
                    </div>

                    {report.teacher_note && (
                      <p style={{ marginBottom: "14px", color: "var(--texte-secondaire)" }}><strong>{t("noteActuelle")}</strong> {report.teacher_note}</p>
                    )}

                    <form onSubmit={handleValidate} style={{ display: "flex", flexDirection: "column", gap: "12px", marginTop: "12px" }}>
                      <label style={{ fontWeight: 600, fontSize: "14px" }}>{t("decisionPedagogique")}</label>
                      <select value={decision} onChange={(e) => setDecision(e.target.value as TeacherDecision)} style={{ padding: "10px 12px", border: "1px solid var(--bordure)", borderRadius: "8px", fontSize: "14px", background: "var(--fond-secondaire)", color: "var(--texte)" }}>
                        <option value="approved">{t("approuver")}</option>
                        <option value="oral_review_needed">{t("oralNecessaire")}</option>
                        <option value="adjusted">{t("ajuster")}</option>
                      </select>

                      <label style={{ fontWeight: 600, fontSize: "14px" }}>{t("commentaire")}</label>
                      <textarea rows={3} placeholder={t("commentairePlaceholder")} value={teacherNote} onChange={(e) => setTeacherNote(e.target.value)} style={{ padding: "10px 12px", border: "1px solid var(--bordure)", borderRadius: "8px", fontSize: "14px", fontFamily: "inherit", background: "var(--fond-secondaire)", color: "var(--texte)" }} />

                      <div>
                        <button type="submit" className="rapport-bouton-principal" style={{ border: "none", cursor: "pointer" }} disabled={validating}>
                          {validating ? t("enregistrement") : t("enregistrerDecision")}
                        </button>
                      </div>

                      {validationMsg && <p style={{ fontSize: "14px", color: "var(--bleu-clair)", margin: 0 }}>{validationMsg}</p>}
                    </form>
                  </section>
                )}

                {!isTeacher && report.evaluation_complete && (
                  <section
                    className="rapport-conseils"
                    style={{
                      border: "1px solid var(--bleu)",
                      background: "rgba(38, 132, 255, 0.08)",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "16px", flexWrap: "wrap" }}>
                      <div style={{ flex: "1 1 320px" }}>
                        <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "6px" }}>
                          <Sparkles size={20} strokeWidth={1.8} style={{ color: "var(--bleu-clair)" }} />
                          <h2 style={{ margin: 0 }}>{t("tuteurTitre")}</h2>
                        </div>
                        <p style={{ margin: 0, fontSize: "14px", color: "var(--texte-secondaire)" }}>
                          {t("tuteurDesc")}
                        </p>
                      </div>
                      <Link
                        to={`/tuteur/${submissionId}`}
                        className="rapport-bouton-principal"
                        style={{ textDecoration: "none", whiteSpace: "nowrap" }}
                      >
                        {t("tuteurBouton")}
                      </Link>
                    </div>
                  </section>
                )}
              </>
            )}

            <div className="rapport-actions">
              <Link to={`/suivi/${submissionId}`} className="rapport-bouton-secondaire">{t("suivi")}</Link>
              {isTeacher && <Link to="/enseignant" className="rapport-bouton-secondaire">{t("tableauEnseignant")}</Link>}
              <Link to="/" className="rapport-bouton-principal">{t("nouvelleSoumission")}</Link>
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

      {fixModalOpen && fixData && (
        <FixProverModal
          submissionId={submissionId}
          editableFiles={fixData.editable_files}
          officialScore={report?.scores.total ?? null}
          onClose={() => setFixModalOpen(false)}
          onProved={(proof: SubmissionFixProofItem) => {
            setFixData((prev) =>
              prev ? { ...prev, fix_proofs: [proof, ...prev.fix_proofs] } : prev
            );
          }}
        />
      )}
    </main>
  );
}

export default RapportPage;
