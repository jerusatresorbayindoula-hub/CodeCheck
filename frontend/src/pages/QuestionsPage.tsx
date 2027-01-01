
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { Check, Clock, Cpu, ListChecks, Loader2, Mic, X } from "lucide-react";
import OralDefensePanel from "../components/OralDefensePanel";
import {
  getAssignment,
  getExaminerState,
  getLastSubmissionId,
  getQuestions,
  getSubmission,
  setLastSubmissionId,
  startExaminer,
  submitAnswers,
  submitExaminerAnswer,
} from "../api/client";
import type {
  AssignmentOut,
  AnswersSubmittedResponse,
  ExaminerStateResponse,
  QuestionPublic,
} from "../types/api";
import "./QuestionsPage.css";

type Langue = "fr" | "en" | "wo";

const traductions = {
  fr: {
    etiquette: "CODECHECK · COMPRÉHENSION",
    titre: "Mini-soutenance de compréhension",
    introduction:
      "L'Agent Examinateur choisit des cas réels sur votre code, les exécute dans la sandbox et adapte chaque question suivante selon vos réponses.",
    entretien: "Entretien adaptatif (Examinateur)",
    questionIntention: "Question d’intention",
    intentionInfo:
      "Votre réponse est obligatoire et ne reçoit aucune note automatique.",
    enonceExercice: "Énoncé de l'exercice",
    lireEnonceAvant: "Lisez l'énoncé avant de répondre à la question d'intention.",
    continuerApresEnonce: "J'ai lu l'énoncé — continuer",
    enonceIndisponible: "L'énoncé de cet exercice n'est pas disponible.",
    qcm: "QCM classique (secours)",
    aucuneSoumission: "Aucune soumission active",
    aucuneSoumissionTexte:
      "Soumettez d'abord votre dépôt GitHub pour lancer la vérification.",
    soumettre: "Soumettre un TP →",
    preparation: "Préparation de l'entretien...",
    preparationTexte:
      "L'Agent Examinateur exécute un premier cas sur votre code dans la sandbox.",
    indisponibles: "Questions indisponibles",
    retourSuivi: "← Retourner au suivi de l'analyse",
    entretienTermine: "Entretien adaptatif terminé",
    reponsesVerrouillees:
      "Vos réponses sont enregistrées et verrouillées.",
    question: "Question",
    correct: "Correct",
    revoir: "À revoir",
    votreReponse: "Votre réponse :",
    preuve: "Preuve d'exécution :",
    defi: "Passer au défi de modification →",
    minimum: "minimum",
    etape: "Étape",
    adaptation: "Adaptation :",
    explication: "Expliquez avec vos propres mots...",
    choixReponse: "Choix de réponse",
    noteEnseignant:
      "Explication courte pour l'enseignant (optionnel, transmise sans notation automatique) :",
    exempleNote:
      "Ex. : Car len(notes) vaut 0 donc Python lève ZeroDivisionError",
    reponseDefinitive:
      "Chaque réponse est définitive et guide la question suivante.",
    analyseExaminateur: "L'examinateur analyse...",
    validerContinuer: "Valider et continuer →",
    reponsesEnregistrees: "Réponses enregistrées et verrouillées",
    resultat: "Résultat sur les questions de compréhension :",
    bonnesReponses: "bonne(s) réponse(s).",
    impossiblesModifier: "Vos réponses ne peuvent plus être modifiées.",
    dejaSoumis:
      "Vous avez déjà soumis vos réponses pour cette évaluation. Elles sont verrouillées et ne peuvent plus être modifiées.",
    sur: "sur",
    precedente: "← Précédente",
    enregistrement: "Enregistrement...",
    validerDefinitivement: "Valider définitivement",
    suivante: "Question suivante →",
    retourAccueil: "← Retour à l'accueil",
    extraitCode: "Extrait de votre code",
    ligne: "ligne",
    erreurChargement:
      "Impossible de charger les questions pour cette soumission.",
    erreurExaminateur:
      "Impossible d'envoyer votre réponse à l'examinateur.",
    erreurDemarrageExaminateur:
      "Impossible de démarrer la question obligatoire. Veuillez réessayer.",
    erreurReponse:
      "Veuillez sélectionner ou saisir votre réponse avant de valider.",
    erreurChoix:
      "Veuillez sélectionner une réponse avant de continuer.",
    erreurEnregistrement:
      "Erreur lors de l'enregistrement de vos réponses.",
    erreurInconnue: "Une erreur inattendue est survenue.",
    tempsRestant: "Temps restant",
    tempsDepasse:
      "Temps dépassé — vous pouvez toujours valider votre réponse.",
  },
  en: {
    etiquette: "CODECHECK · UNDERSTANDING",
    titre: "Code comprehension interview",
    introduction:
      "The Examiner Agent selects real cases from your code, runs them in the sandbox, and adapts each next question to your answers.",
    entretien: "Adaptive interview (Examiner)",
    questionIntention: "Reasoning question",
    intentionInfo:
      "Your answer is required and will not receive an automatic grade.",
    enonceExercice: "Assignment instructions",
    lireEnonceAvant: "Read the instructions before answering the reasoning question.",
    continuerApresEnonce: "I have read the instructions — continue",
    enonceIndisponible: "The instructions for this assignment are unavailable.",
    qcm: "Classic multiple-choice quiz (fallback)",
    aucuneSoumission: "No active submission",
    aucuneSoumissionTexte:
      "Submit your GitHub repository first to start the verification.",
    soumettre: "Submit an assignment →",
    preparation: "Preparing the interview...",
    preparationTexte:
      "The Examiner Agent is running an initial case against your code in the sandbox.",
    indisponibles: "Questions unavailable",
    retourSuivi: "← Back to analysis progress",
    entretienTermine: "Adaptive interview completed",
    reponsesVerrouillees: "Your answers have been saved and locked.",
    question: "Question",
    correct: "Correct",
    revoir: "Review",
    votreReponse: "Your answer:",
    preuve: "Execution evidence:",
    defi: "Continue to the code modification challenge →",
    minimum: "minimum",
    etape: "Step",
    adaptation: "Adaptation:",
    explication: "Explain in your own words...",
    choixReponse: "Answer choices",
    noteEnseignant:
      "Short explanation for the teacher (optional; not automatically graded):",
    exempleNote:
      "E.g.: len(notes) is 0, so Python raises ZeroDivisionError",
    reponseDefinitive:
      "Each answer is final and guides the next question.",
    analyseExaminateur: "The examiner is analyzing...",
    validerContinuer: "Submit and continue →",
    reponsesEnregistrees: "Answers saved and locked",
    resultat: "Comprehension question result:",
    bonnesReponses: "correct answer(s).",
    impossiblesModifier: "Your answers can no longer be changed.",
    dejaSoumis:
      "You have already submitted your answers for this assessment. They are locked and cannot be changed.",
    sur: "of",
    precedente: "← Previous",
    enregistrement: "Saving...",
    validerDefinitivement: "Submit final answers",
    suivante: "Next question →",
    retourAccueil: "← Back to home",
    extraitCode: "Code excerpt",
    ligne: "line",
    erreurChargement:
      "Unable to load the questions for this submission.",
    erreurExaminateur:
      "Unable to send your answer to the examiner.",
    erreurDemarrageExaminateur:
      "Unable to start the required reasoning question. Please try again.",
    erreurReponse:
      "Please select or enter your answer before submitting.",
    erreurChoix: "Please select an answer before continuing.",
    erreurEnregistrement: "Error while saving your answers.",
    erreurInconnue: "An unexpected error occurred.",
    tempsRestant: "Time remaining",
    tempsDepasse: "Time is up — you can still submit your answer.",
  },
  wo: {
    etiquette: "CODECHECK · XAM-XAM",
    titre: "Waxtaan ci xam-xam",
    introduction:
      "Agent Examinateur bi dafay tann ay misaal ci sa code, doxal leen ci sandbox, te soppi laaj yi ci sa tontu yi.",
    entretien: "Waxtaan bu soppeeku (Examinateur)",
    questionIntention: "Laaj ci sa xalaat",
    intentionInfo:
      "War nga tontu; duñu la natt ci boppam.",
    enonceExercice: "Ndigal yi ci devoir bi",
    lireEnonceAvant: "Jàngal ndigal yi bala ngay tontu laaj bi.",
    continuerApresEnonce: "Jàng naa ndigal yi — demal kanam",
    enonceIndisponible: "Ndigal yi ci devoir bii amuñu.",
    qcm: "Laaj yu tann tontu (secoors)",
    aucuneSoumission: "Amul liggéey bu ñu tàmbali",
    aucuneSoumissionTexte:
      "Yónnee sa repository GitHub ngir tàmbali seetlu bi.",
    soumettre: "Yónnee ab devoir →",
    preparation: "Mi ngi waajal waxtaan bi...",
    preparationTexte:
      "Agent Examinateur bi mi ngi doxal njëkk misaal ci sa code ci sandbox.",
    indisponibles: "Laaj yi kenn mënu leen a jot",
    retourSuivi: "← Dellu ci toppatoo bi",
    entretienTermine: "Waxtaan bi jeex na",
    reponsesVerrouillees: "Sa tontu yiñ denc nañu leen te tëj nañu leen.",
    question: "Laaj",
    correct: "Dëgg na",
    revoir: "Jàngaat",
    votreReponse: "Sa tontu:",
    preuve: "Misaal bu doxal gi:",
    defi: "Demal ci défi soppi code bi →",
    minimum: "lu néew",
    etape: "Jàllukaay",
    adaptation: "Soppi gi:",
    explication: "Leeralal ak say wax...",
    choixReponse: "Tànn tontu",
    noteEnseignant:
      "Leeral bu gàtt ngir jàngalekat bi (du lu war; duñu ko natt ci boppam):",
    exempleNote:
      "Misaal: len(notes) tollu na ci 0, moo tax Python génne ZeroDivisionError",
    reponseDefinitive:
      "Tontu bu nekk dafay aar laaj bi ci topp.",
    analyseExaminateur: "Examinateur bi mi ngi seet...",
    validerContinuer: "Wóotal te dem kanam →",
    reponsesEnregistrees: "Tontu yiñ denc nañu leen te tëj nañu leen",
    resultat: "Natt ci laaj yi:",
    bonnesReponses: "tontu yu jub.",
    impossiblesModifier: "Mënoo soppi sa tontu yi.",
    dejaSoumis:
      "Yónnee nga sa tontu yi ba noppi. Tëj nañu leen te mënoo leen soppi.",
    sur: "ci",
    precedente: "← Bi jiitu",
    enregistrement: "Mi ngi denc...",
    validerDefinitivement: "Wóotal tontu yi",
    suivante: "Laaj bi ci topp →",
    retourAccueil: "← Dellu ci dal bi",
    extraitCode: "Wàll ci sa code",
    ligne: "rënk",
    erreurChargement: "Mënuñu yeb laaj yi.",
    erreurExaminateur: "Mënuñu yónnee sa tontu ci examinateur bi.",
    erreurDemarrageExaminateur:
      "Mënuñu tàmbali laaj bi. Jéemaatal.",
    erreurReponse: "Tànnal walla bindal sa tontu bala ngay wóotal.",
    erreurChoix: "Tànnal tontu bala ngay jàll.",
    erreurEnregistrement: "Njumte ci denc tontu yi.",
    erreurInconnue: "Am na njumte bu kenn xamul.",
    tempsRestant: "Waxtu wi des",
    tempsDepasse:
      "Waxtu wi jeex na — mën nga wóotal sa tontu ba tey.",
  },
} as const;

type CleTraduction = keyof typeof traductions.fr;

function renderCodeBlock(
  file: string,
  funcName: string,
  lineno: number,
  snippet: string,
  startLineno: number,
  labelExtrait: string,
  labelLigne: string
) {
  if (!snippet) return null;

  return (
    <div
      style={{
        marginTop: "18px",
        marginBottom: "18px",
        borderRadius: "10px",
        overflow: "hidden",
        border: "1px solid var(--bordure)",
        background: "#0f172a",
      }}
    >
      <div
        onCopy={(e) => e.preventDefault()}
        onCut={(e) => e.preventDefault()}
        onContextMenu={(e) => e.preventDefault()}
        onDragStart={(e) => e.preventDefault()}
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          padding: "10px 14px",
          background: "#1e293b",
          color: "#cbd5e1",
          fontSize: "12px",
          fontFamily: 'Consolas, "Courier New", monospace',
          userSelect: "none",
          WebkitUserSelect: "none",
        }}
      >
        <span>{labelExtrait} — {file}</span>
        <span>
          def {funcName}() · {labelLigne} {lineno}
        </span>
      </div>

      <pre
        onCopy={(e) => e.preventDefault()}
        onCut={(e) => e.preventDefault()}
        onContextMenu={(e) => e.preventDefault()}
        onDragStart={(e) => e.preventDefault()}
        style={{
          margin: 0,
          padding: "14px 16px",
          overflowX: "auto",
          color: "#e2e8f0",
          fontFamily: 'Consolas, "Courier New", monospace',
          fontSize: "14px",
          lineHeight: 1.75,
          userSelect: "none",
          WebkitUserSelect: "none",
        }}
      >
        {snippet.split("\n").map((line, lineIdx) => {
          const lineNum = (startLineno || 1) + lineIdx;
          const isTarget = lineNum === lineno;

          return (
            <div
              key={`${lineNum}-${lineIdx}`}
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
  );
}

function formatTimer(totalSeconds: number): string {
  const safe = Math.max(0, totalSeconds);
  const minutes = Math.floor(safe / 60);
  const seconds = safe % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

function QuestionsPage() {
  const { i18n } = useTranslation();
  const { submissionId: paramId } = useParams();

  const langueBrute = i18n.resolvedLanguage?.split("-")[0];
  const langue: Langue =
    langueBrute === "en" || langueBrute === "wo" ? langueBrute : "fr";

  const t = (cle: CleTraduction): string => traductions[langue][cle];

  const submissionId = paramId || getLastSubmissionId() || "";

  const [mode, setMode] = useState<"examiner" | "classic" | "oral">("examiner");

  const [examinerState, setExaminerState] =
    useState<ExaminerStateResponse | null>(null);
  const [assignment, setAssignment] = useState<AssignmentOut | null>(null);
  const [assignmentRead, setAssignmentRead] = useState(false);
  const [examAnswer, setExamAnswer] = useState("");
  const [examNote, setExamNote] = useState("");
  const [examSending, setExamSending] = useState(false);
  const [examRemainingSeconds, setExamRemainingSeconds] = useState<number | null>(null);

  const [questions, setQuestions] = useState<QuestionPublic[]>([]);
  const [indexQuestion, setIndexQuestion] = useState(0);
  const [reponses, setReponses] = useState<Record<string, string>>({});
  const [chargement, setChargement] = useState(Boolean(submissionId));
  const [envoi, setEnvoi] = useState(false);
  const [erreur, setErreur] = useState("");
  const [verrouille, setVerrouille] = useState(false);
  const [resultat, setResultat] =
    useState<AnswersSubmittedResponse | null>(null);

  useEffect(() => {
    if (!submissionId) {
      setChargement(false);
      return;
    }

    let cancelled = false;

    setLastSubmissionId(submissionId);
    setChargement(true);
    setErreur("");
    // B32 : reinitialise tout l'etat local sur changement de soumission
    setVerrouille(false);
    setExaminerState(null);
    setAssignment(null);
    setAssignmentRead(false);
    setQuestions([]);
    setIndexQuestion(0);
    setReponses({});
    setResultat(null);
    setExamAnswer("");
    setExamNote("");
    setExamRemainingSeconds(null);

    Promise.all([
      getSubmission(submissionId),
      getQuestions(submissionId),
      startExaminer(submissionId).catch(() => null),
    ])
      .then(async ([subState, classicQs, exam]) => {
        const assignmentDetails = await getAssignment(subState.assignment_id);
        if (cancelled) return;

        setAssignment(assignmentDetails);
        setAssignmentRead(
          Boolean(
            subState.answers_locked ||
              exam?.status === "concluded" ||
              exam?.intention_answered ||
              (exam?.questions_answered ?? 0) > 0
          )
        );
        setQuestions(classicQs);
        setIndexQuestion(0);

        if (exam) {
          setExaminerState(exam);
          setMode("examiner");
        } else if (subState.answers_locked) {
          setMode("classic");
        } else {
          setMode("examiner");
          setErreur("EXAMINER_START_ERROR");
        }

        if (subState.answers_locked || exam?.status === "concluded") {
          setVerrouille(true);
        }
      })
      .catch((err: unknown) => {
        if (cancelled) return;

        setErreur(
          err instanceof Error && err.message
            ? err.message
            : "LOAD_QUESTIONS_ERROR"
        );
      })
      .finally(() => {
        if (!cancelled) setChargement(false);
      });

    return () => {
      cancelled = true;
    };
  }, [submissionId]);

  const questionActuelle = questions[indexQuestion];
  const pendingExamQ = examinerState?.pending_question || null;
  const examinerStarted = (examinerState?.questions_answered ?? 0) > 0;
  const canChooseEvaluation =
    examinerState?.intention_answered === true || examinerStarted;
  const assignmentStatement =
    assignment?.instructions?.trim() || assignment?.description?.trim() || "";

  useEffect(() => {
    if (mode !== "examiner" || !pendingExamQ) {
      setExamRemainingSeconds(null);
      return;
    }
    setExamRemainingSeconds(
      typeof pendingExamQ.remaining_seconds === "number"
        ? pendingExamQ.remaining_seconds
        : (pendingExamQ.time_limit_seconds ?? 90)
    );
  }, [
    mode,
    pendingExamQ?.id,
    pendingExamQ?.remaining_seconds,
    pendingExamQ?.time_limit_seconds,
  ]);

  useEffect(() => {
    if (
      mode !== "examiner" ||
      !pendingExamQ ||
      examRemainingSeconds === null ||
      examRemainingSeconds <= 0
    ) {
      return;
    }
    const interval = window.setInterval(() => {
      setExamRemainingSeconds((prev) =>
        prev === null || prev <= 1 ? 0 : prev - 1
      );
    }, 1000);
    return () => window.clearInterval(interval);
  }, [
    mode,
    pendingExamQ?.id,
    examRemainingSeconds !== null && examRemainingSeconds > 0,
  ]);

  useEffect(() => {
    if (mode !== "examiner" || !submissionId || !pendingExamQ) return;
    const onVisibilityChange = () => {
      if (document.visibilityState !== "visible") return;
      getExaminerState(submissionId)
        .then((fresh) => {
          const freshQ = fresh.pending_question;
          if (freshQ && freshQ.id === pendingExamQ.id) {
            setExamRemainingSeconds(
              typeof freshQ.remaining_seconds === "number"
                ? freshQ.remaining_seconds
                : (freshQ.time_limit_seconds ?? 90)
            );
          }
        })
        .catch(() => {});
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () =>
      document.removeEventListener("visibilitychange", onVisibilityChange);
  }, [mode, submissionId, pendingExamQ?.id]);

  function afficherErreur(message: string): string {
    const erreursTraduites: Record<string, CleTraduction> = {
      LOAD_QUESTIONS_ERROR: "erreurChargement",
      EXAMINER_START_ERROR: "erreurDemarrageExaminateur",
      EXAMINER_SUBMIT_ERROR: "erreurExaminateur",
      ANSWER_REQUIRED: "erreurReponse",
      CHOICE_REQUIRED: "erreurChoix",
      SAVE_ANSWERS_ERROR: "erreurEnregistrement",
      UNKNOWN_ERROR: "erreurInconnue",
    };

    const cle = erreursTraduites[message];
    return cle ? t(cle) : message;
  }

  async function handleExaminerSubmit() {
    if (
      (!examinerState?.pending_question && !examinerState?.intention_question) ||
      !examAnswer.trim()
    ) {
      setErreur("ANSWER_REQUIRED");
      return;
    }

    setErreur("");
    setExamSending(true);

    try {
      const updated = await submitExaminerAnswer(
        submissionId,
        examAnswer.trim(),
        examNote.trim()
      );

      setExaminerState(updated);
      setExamAnswer("");
      setExamNote("");

      if (updated.status === "concluded") {
        setVerrouille(true);
      }
    } catch (err) {
      setErreur(
        err instanceof Error && err.message
          ? err.message
          : "EXAMINER_SUBMIT_ERROR"
      );
    } finally {
      setExamSending(false);
    }
  }

  function choisirReponse(questionId: string, valeur: string) {
    if (verrouille) return;

    setReponses((prev) => ({ ...prev, [questionId]: valeur }));
  }

  async function questionSuivante() {
    if (!questionActuelle || verrouille) return;

    const choixCourant = reponses[questionActuelle.question_id] || "";

    if (!choixCourant.trim()) {
      setErreur("CHOICE_REQUIRED");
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
        err instanceof Error && err.message
          ? err.message
          : "SAVE_ANSWERS_ERROR"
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
        <p className="questions-etiquette">{t("etiquette")}</p>

        <h1>{t("titre")}</h1>

        <p className="questions-introduction">{t("introduction")}</p>

        {canChooseEvaluation &&
          !verrouille &&
          examinerState &&
          examinerState.status !== "concluded" && (
            <div
              style={{
                display: "flex",
                gap: "10px",
                marginBottom: "18px",
                flexWrap: "wrap",
              }}
            >
              <button
                type="button"
                onClick={() => {
                  setMode("examiner");
                  setErreur("");
                }}
                style={{
                  padding: "8px 14px",
                  borderRadius: "8px",
                  border:
                    mode === "examiner"
                      ? "1px solid var(--bleu)"
                      : "1px solid var(--bordure)",
                  background:
                    mode === "examiner"
                      ? "rgba(38, 132, 255, 0.16)"
                      : "var(--fond-secondaire)",
                  color:
                    mode === "examiner"
                      ? "var(--bleu-clair)"
                      : "var(--texte)",
                  fontSize: "13px",
                  fontWeight: 600,
                  cursor: "pointer",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "6px",
                }}
              >
                <Cpu size={15} />
                {t("entretien")}
              </button>

              <button
                type="button"
                onClick={() => {
                  setMode("oral");
                  setErreur("");
                }}
                style={{
                  padding: "8px 14px",
                  borderRadius: "8px",
                  border:
                    mode === "oral"
                      ? "1px solid var(--bleu)"
                      : "1px solid var(--bordure)",
                  background:
                    mode === "oral"
                      ? "rgba(38, 132, 255, 0.16)"
                      : "var(--fond-secondaire)",
                  color:
                    mode === "oral"
                      ? "var(--bleu-clair)"
                      : "var(--texte)",
                  fontSize: "13px",
                  fontWeight: 600,
                  cursor: "pointer",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "6px",
                }}
              >
                <Mic size={15} />
                Soutenance orale vocale
              </button>

              <button
                type="button"
                disabled={examinerStarted}
                title={
                  examinerStarted
                    ? "L'entretien Examinateur est déjà engagé : terminez-le directement."
                    : undefined
                }
                onClick={() => {
                  if (examinerStarted) return;
                  setMode("classic");
                  setErreur("");
                }}
                style={{
                  padding: "8px 14px",
                  borderRadius: "8px",
                  border:
                    mode === "classic"
                      ? "1px solid var(--bleu)"
                      : "1px solid var(--bordure)",
                  background:
                    mode === "classic"
                      ? "rgba(38, 132, 255, 0.16)"
                      : "var(--fond-secondaire)",
                  color:
                    mode === "classic"
                      ? "var(--bleu-clair)"
                      : "var(--texte)",
                  fontSize: "13px",
                  fontWeight: 600,
                  cursor: examinerStarted ? "not-allowed" : "pointer",
                  opacity: examinerStarted ? 0.5 : 1,
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "6px",
                }}
              >
                <ListChecks size={15} />
                {t("qcm")}
              </button>
            </div>
          )}

        {!submissionId ? (
          <section className="questions-carte">
            <h2>{t("aucuneSoumission")}</h2>
            <p className="questions-aide">{t("aucuneSoumissionTexte")}</p>
            <Link
              to="/#soumission"
              className="questions-bouton-principal"
              style={{ textDecoration: "none", display: "inline-block" }}
            >
              {t("soumettre")}
            </Link>
          </section>
        ) : chargement ? (
          <section className="questions-carte">
            <h2>{t("preparation")}</h2>
            <p className="questions-aide">{t("preparationTexte")}</p>
          </section>
        ) : erreur && !examinerState ? (
          <section className="questions-carte">
            <h2>{t("indisponibles")}</h2>
            <p className="questions-aide" style={{ color: "#f87171" }}>
              {afficherErreur(erreur)}
            </p>
            <Link to={`/suivi/${submissionId}`} className="questions-lien-defi">
              {t("retourSuivi")}
            </Link>
          </section>
        ) : mode === "oral" ? (
          <OralDefensePanel
            submissionId={submissionId}
            language={langue}
            gradedComplete={verrouille || examinerState?.status === "concluded"}
            onReturnToGraded={() => setMode(examinerState ? "examiner" : "classic")}
          />
        ) : mode === "examiner" && examinerState ? (
          examinerState.status === "concluded" || verrouille ? (
            <section className="questions-carte questions-fin">
              <div className="questions-succes">
                <Check size={28} strokeWidth={2.5} />
              </div>

              <h2>{t("entretienTermine")}</h2>
              <p>
                {examinerState.bilan || t("reponsesVerrouillees")}
              </p>

              {examinerState.history.length > 0 && (
                <div className="questions-resume">
                  {examinerState.history.map((item, idx) => (
                    <div className="questions-resume-item" key={item.id}>
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          gap: "8px",
                        }}
                      >
                        <strong>
                          {t("question")} {idx + 1} —{" "}
                          <code>{item.function}()</code>{" "}
                          ({t("ligne")} {item.lineno})
                        </strong>

                        {item.is_correct !== null &&
                          item.is_correct !== undefined && (
                            <span
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: "4px",
                                fontSize: "12px",
                                fontWeight: 600,
                                color: item.is_correct
                                  ? "#4ade80"
                                  : "#f87171",
                              }}
                            >
                              {item.is_correct ? (
                                <>
                                  <Check size={14} /> {t("correct")}
                                </>
                              ) : (
                                <>
                                  <X size={14} /> {t("revoir")}
                                </>
                              )}
                            </span>
                          )}
                      </div>

                      <p>{item.question}</p>

                      <p>
                        {t("votreReponse")} <code>{item.given}</code>
                        {item.evidence ? (
                          <>
                            {" "}
                            · {t("preuve")} <code>{item.evidence}</code>
                          </>
                        ) : null}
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
                {t("defi")}
              </Link>
            </section>
          ) : examinerState.intention_question && !assignmentRead ? (
            <section className="questions-carte">
              <span className="questions-numero">{t("enonceExercice")}</span>
              <h2>{assignment?.title}</h2>
              {assignment?.description?.trim() &&
                assignment.description.trim() !== assignment.instructions?.trim() && (
                  <p>{assignment.description}</p>
                )}
              <div style={{ whiteSpace: "pre-wrap", marginBottom: "18px" }}>
                {assignmentStatement || t("enonceIndisponible")}
              </div>
              <p>{t("lireEnonceAvant")}</p>
              <button
                type="button"
                className="questions-bouton-principal"
                disabled={!assignmentStatement}
                onClick={() => setAssignmentRead(true)}
              >
                {t("continuerApresEnonce")}
              </button>
            </section>
          ) : examinerState.intention_question ? (
            <section className="questions-carte">
              <span className="questions-numero">{t("questionIntention")}</span>
              <p>{t("intentionInfo")}</p>
              <h2>{examinerState.intention_question}</h2>
              <textarea
                rows={5}
                required
                maxLength={1000}
                aria-label={t("questionIntention")}
                placeholder={t("explication")}
                value={examAnswer}
                onChange={(e) => setExamAnswer(e.target.value)}
                style={{
                  width: "100%",
                  padding: "12px",
                  borderRadius: "10px",
                  border: "1px solid var(--bordure)",
                  background: "var(--fond-secondaire)",
                  color: "var(--texte)",
                  marginBottom: "14px",
                  fontFamily: "inherit",
                }}
              />

              {erreur && (
                <p style={{ color: "#f87171", fontSize: "14px" }}>
                  {afficherErreur(erreur)}
                </p>
              )}

              <div className="questions-actions">
                <button
                  type="button"
                  className="questions-bouton-principal"
                  onClick={handleExaminerSubmit}
                  disabled={examSending || !examAnswer.trim()}
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: "8px",
                  }}
                >
                  {examSending ? (
                    <>
                      <Loader2 size={15} /> {t("analyseExaminateur")}
                    </>
                  ) : (
                    t("validerContinuer")
                  )}
                </button>
              </div>
            </section>
          ) : pendingExamQ ? (
            <>
              <div className="questions-progression">
                <div className="questions-progression-texte">
                  <span>
                    {t("question")} {examinerState.questions_answered + 1} (
                    {t("minimum")} {examinerState.min_questions}) ·{" "}
                    {t("etape")} {examinerState.step_count}/
                    {examinerState.max_steps}
                  </span>

                  <span>
                    {Math.min(
                      100,
                      Math.round(
                        ((examinerState.questions_answered + 1) /
                          examinerState.min_questions) *
                          100
                      )
                    )}
                    %
                  </span>
                </div>

                <div className="questions-barre">
                  <div
                    className="questions-barre-remplie"
                    style={{
                      width: `${Math.min(
                        100,
                        ((examinerState.questions_answered + 1) /
                          examinerState.min_questions) *
                          100
                      )}%`,
                    }}
                  />
                </div>
              </div>

              <section className="questions-carte">
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "12px",
                    flexWrap: "wrap",
                  }}
                >
                  <span
                    className="questions-numero"
                    onCopy={(e) => e.preventDefault()}
                    onCut={(e) => e.preventDefault()}
                    onContextMenu={(e) => e.preventDefault()}
                    onDragStart={(e) => e.preventDefault()}
                    style={{
                      userSelect: "none",
                      WebkitUserSelect: "none",
                    }}
                  >
                    Examinateur · {pendingExamQ.file} →{" "}
                    {pendingExamQ.function}() ({t("ligne")}{" "}
                    {pendingExamQ.lineno})
                  </span>

                  {examRemainingSeconds !== null && (
                    <span
                      role="timer"
                      aria-live="off"
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "6px",
                        padding: "6px 12px",
                        borderRadius: "999px",
                        fontSize: "13px",
                        fontWeight: 700,
                        fontVariantNumeric: "tabular-nums",
                        border:
                          examRemainingSeconds <= 0
                            ? "1px solid rgba(248, 113, 113, 0.5)"
                            : examRemainingSeconds <= 15
                              ? "1px solid rgba(251, 146, 60, 0.5)"
                              : "1px solid var(--bordure)",
                        background:
                          examRemainingSeconds <= 0
                            ? "rgba(239, 68, 68, 0.14)"
                            : examRemainingSeconds <= 15
                              ? "rgba(251, 146, 60, 0.14)"
                              : "var(--fond-secondaire)",
                        color:
                          examRemainingSeconds <= 0
                            ? "#f87171"
                            : examRemainingSeconds <= 15
                              ? "#fb923c"
                              : "var(--texte)",
                      }}
                    >
                      <Clock size={14} />
                      {t("tempsRestant")} : {formatTimer(examRemainingSeconds)}
                    </span>
                  )}
                </div>

                {examRemainingSeconds === 0 && (
                  <p
                    style={{
                      marginTop: "10px",
                      marginBottom: 0,
                      fontSize: "13px",
                      color: "#fb923c",
                      fontWeight: 500,
                    }}
                  >
                    {t("tempsDepasse")}
                  </p>
                )}

                {pendingExamQ.reason && (
                  <p
                    onCopy={(e) => e.preventDefault()}
                    onCut={(e) => e.preventDefault()}
                    onContextMenu={(e) => e.preventDefault()}
                    onDragStart={(e) => e.preventDefault()}
                    style={{
                      marginTop: "10px",
                      fontSize: "13px",
                      color: "var(--bleu-clair)",
                      userSelect: "none",
                      WebkitUserSelect: "none",
                    }}
                  >
                    <strong>{t("adaptation")}</strong> {pendingExamQ.reason}
                  </p>
                )}

                {renderCodeBlock(
                  pendingExamQ.file,
                  pendingExamQ.function,
                  pendingExamQ.lineno,
                  pendingExamQ.code_snippet,
                  pendingExamQ.start_lineno,
                  t("extraitCode"),
                  t("ligne")
                )}

                <h2
                  onCopy={(e) => e.preventDefault()}
                  onCut={(e) => e.preventDefault()}
                  onContextMenu={(e) => e.preventDefault()}
                  onDragStart={(e) => e.preventDefault()}
                  style={{
                    userSelect: "none",
                    WebkitUserSelect: "none",
                  }}
                >
                  {pendingExamQ.question}
                </h2>

                {pendingExamQ.free_text ||
                pendingExamQ.choices.length === 0 ? (
                  <textarea
                    rows={4}
                    placeholder={t("explication")}
                    value={examAnswer}
                    onChange={(e) => setExamAnswer(e.target.value)}
                    style={{
                      width: "100%",
                      padding: "12px",
                      borderRadius: "10px",
                      border: "1px solid var(--bordure)",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                      marginBottom: "14px",
                      fontFamily: "inherit",
                    }}
                  />
                ) : (
                  <div
                    role="radiogroup"
                    aria-label={t("choixReponse")}
                    onCopy={(e) => e.preventDefault()}
                    onCut={(e) => e.preventDefault()}
                    onContextMenu={(e) => e.preventDefault()}
                    onDragStart={(e) => e.preventDefault()}
                    style={{
                      display: "flex",
                      flexDirection: "column",
                      gap: "12px",
                      marginBottom: "14px",
                      userSelect: "none",
                      WebkitUserSelect: "none",
                    }}
                  >
                    {pendingExamQ.choices.map((choice, idx) => {
                      const selected = examAnswer === choice;

                      return (
                        <label
                          key={`${pendingExamQ.id}-${idx}`}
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
                            name={`exam-${pendingExamQ.id}`}
                            value={choice}
                            checked={selected}
                            onChange={() => setExamAnswer(choice)}
                          />
                          <code>{choice}</code>
                        </label>
                      );
                    })}
                  </div>
                )}

                <div style={{ marginBottom: "14px" }}>
                  <label
                    htmlFor="exam-note"
                    style={{
                      display: "block",
                      fontSize: "13px",
                      color: "var(--texte-secondaire)",
                      marginBottom: "6px",
                    }}
                  >
                    {t("noteEnseignant")}
                  </label>

                  <input
                    id="exam-note"
                    type="text"
                    placeholder={t("exempleNote")}
                    value={examNote}
                    onChange={(e) => setExamNote(e.target.value)}
                    style={{
                      width: "100%",
                      padding: "10px 12px",
                      borderRadius: "8px",
                      border: "1px solid var(--bordure)",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                      fontSize: "14px",
                    }}
                  />
                </div>

                {erreur && (
                  <p
                    style={{
                      color: "#f87171",
                      fontSize: "14px",
                      marginBottom: "12px",
                    }}
                  >
                    {afficherErreur(erreur)}
                  </p>
                )}

                <div className="questions-actions">
                  <span
                    style={{
                      fontSize: "13px",
                      color: "var(--texte-secondaire)",
                    }}
                  >
                    {t("reponseDefinitive")}
                  </span>

                  <button
                    type="button"
                    className="questions-bouton-principal"
                    onClick={handleExaminerSubmit}
                    disabled={examSending}
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: "8px",
                    }}
                  >
                    {examSending ? (
                      <>
                        <Loader2 size={15} /> {t("analyseExaminateur")}
                      </>
                    ) : (
                      t("validerContinuer")
                    )}
                  </button>
                </div>
              </section>
            </>
          ) : null
        ) : verrouille ? (
          <section className="questions-carte questions-fin">
            <div className="questions-succes">
              <Check size={28} strokeWidth={2.5} />
            </div>

            <h2>{t("reponsesEnregistrees")}</h2>

            {resultat ? (
              <p>
                {t("resultat")}{" "}
                <strong>
                  {resultat.correct} / {resultat.total}
                </strong>{" "}
                {t("bonnesReponses")} {t("impossiblesModifier")}
              </p>
            ) : (
              <p>{t("dejaSoumis")}</p>
            )}

            <Link
              to={`/defi/${submissionId}`}
              className="questions-bouton-principal"
              style={{ textDecoration: "none", display: "inline-block" }}
            >
              {t("defi")}
            </Link>
          </section>
        ) : questionActuelle ? (
          <>
            <div className="questions-progression">
              <div className="questions-progression-texte">
                <span>
                  {t("question")} {indexQuestion + 1} {t("sur")}{" "}
                  {questions.length}
                </span>

                <span>
                  {Math.round(
                    ((indexQuestion + 1) / questions.length) * 100
                  )}
                  %
                </span>
              </div>

              <div className="questions-barre">
                <div
                  className="questions-barre-remplie"
                  style={{
                    width: `${
                      ((indexQuestion + 1) / questions.length) * 100
                    }%`,
                  }}
                />
              </div>
            </div>

            <section className="questions-carte">
              <span
                className="questions-numero"
                onCopy={(e) => e.preventDefault()}
                onCut={(e) => e.preventDefault()}
                onContextMenu={(e) => e.preventDefault()}
                onDragStart={(e) => e.preventDefault()}
                style={{
                  userSelect: "none",
                  WebkitUserSelect: "none",
                }}
              >
                {t("question")} {indexQuestion + 1} ·{" "}
                {questionActuelle.target.file} →{" "}
                {questionActuelle.target.function}() ({t("ligne")}{" "}
                {questionActuelle.target.lineno})
              </span>

              {renderCodeBlock(
                questionActuelle.target.file,
                questionActuelle.target.function,
                questionActuelle.target.lineno,
                questionActuelle.code_snippet || "",
                questionActuelle.start_lineno || 1,
                t("extraitCode"),
                t("ligne")
              )}

              <h2
                onCopy={(e) => e.preventDefault()}
                onCut={(e) => e.preventDefault()}
                onContextMenu={(e) => e.preventDefault()}
                onDragStart={(e) => e.preventDefault()}
                style={{
                  userSelect: "none",
                  WebkitUserSelect: "none",
                }}
              >
                {questionActuelle.text}
              </h2>

              <div
                role="radiogroup"
                aria-label={t("choixReponse")}
                onCopy={(e) => e.preventDefault()}
                onCut={(e) => e.preventDefault()}
                onContextMenu={(e) => e.preventDefault()}
                onDragStart={(e) => e.preventDefault()}
                style={{
                  display: "flex",
                  flexDirection: "column",
                  gap: "12px",
                  marginBottom: "16px",
                  userSelect: "none",
                  WebkitUserSelect: "none",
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
                          choisirReponse(
                            questionActuelle.question_id,
                            choice
                          )
                        }
                      />
                      <code>{choice}</code>
                    </label>
                  );
                })}
              </div>

              {erreur && (
                <p
                  style={{
                    color: "#f87171",
                    fontSize: "14px",
                    marginBottom: "12px",
                  }}
                >
                  {afficherErreur(erreur)}
                </p>
              )}

              <div className="questions-actions">
                <button
                  type="button"
                  className="questions-bouton-secondaire"
                  onClick={questionPrecedente}
                  disabled={indexQuestion === 0 || envoi}
                >
                  {t("precedente")}
                </button>

                <button
                  type="button"
                  className="questions-bouton-principal"
                  onClick={questionSuivante}
                  disabled={envoi}
                >
                  {envoi
                    ? t("enregistrement")
                    : indexQuestion === questions.length - 1
                      ? t("validerDefinitivement")
                      : t("suivante")}
                </button>
              </div>
            </section>
          </>
        ) : null}

        <Link to="/" className="questions-retour">
          {t("retourAccueil")}
        </Link>
      </div>
    </main>
  );
}

export default QuestionsPage;
