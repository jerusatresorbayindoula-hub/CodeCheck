
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Bug, Clock, Code2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  getChallenge,
  getLastSubmissionId,
  getStoredToken,
  getSubmission,
  sendExamTelemetryEvents,
  setLastSubmissionId,
  startBugHunt,
  submitBugHunt,
  submitChallenge,
  type BugHuntStartResponse,
  type BugHuntSubmitResponse,
} from "../api/client";
import { useAuth } from "../context/AuthContext";
import type { ChallengeResponse, ChallengeResult } from "../types/api";
import "./DefiPage.css";

type Langue = "fr" | "en" | "wo";

const traductions = {
  fr: {
    etiquette: "CODECHECK · DÉFI DE MODIFICATION",
    titre: "Défi de programmation",
    introduction:
      "Adaptez votre propre code dans le temps imparti pour répondre à cette nouvelle consigne. Des tests cachés vérifient automatiquement votre modification.",
    aucuneSoumission: "Aucune soumission active",
    soumettreExplication:
      "Soumettez d'abord un dépôt GitHub afin d'accéder à votre défi personnalisé.",
    soumettreTp: "Soumettre un TP →",
    chargement: "Chargement du défi...",
    defiPratique: "Défi pratique",
    tempsEcoule: "Temps écoulé (00:00)",
    tempsRestant: "Temps restant",
    modificationDemandee: "Modification demandée sur votre code",
    consigneParDefaut:
      "Modifiez votre code selon les consignes du TP.",
    conseil: "Conseil : modifiez directement votre fichier",
    conseilSuite:
      "ci-dessous avant la fin du chronomètre, puis cliquez sur « Vérifier mon code ».",
    votreSolution: "Votre solution",
    reinitialiser: "Réinitialiser",
    executionTests: "Exécution des tests...",
    verifierCode: "Vérifier mon code →",
    tempsImpartiEcoule: "Temps imparti écoulé",
    limiteTemps:
      "La limite de temps pour ce défi est atteinte. Vous pouvez maintenant consulter votre rapport final.",
    erreur: "Erreur",
    defiReussi: "Défi réussi !",
    defiNonValide: "Défi partiellement ou non validé",
    testsValides: "Tests cachés validés :",
    questions: "← Questions de compréhension",
    consulterRapport: "Consulter le rapport →",
    retourAccueil: "← Retour à l'accueil",
    erreurChargement:
      "Impossible de charger le défi pour cette soumission.",
    erreurCode: "Veuillez écrire du code avant de vérifier.",
    erreurTests: "Erreur lors de l'exécution des tests du défi.",
    editeur: "Éditeur de code Python",
  },
  en: {
    etiquette: "CODECHECK · CODE MODIFICATION CHALLENGE",
    titre: "Programming challenge",
    introduction:
      "Adapt your own code within the time limit to meet the new requirements. Hidden tests automatically check your changes.",
    aucuneSoumission: "No active submission",
    soumettreExplication:
      "Submit a GitHub repository first to access your personalized challenge.",
    soumettreTp: "Submit an assignment →",
    chargement: "Loading challenge...",
    defiPratique: "Practical challenge",
    tempsEcoule: "Time is up (00:00)",
    tempsRestant: "Time remaining",
    modificationDemandee: "Required code modification",
    consigneParDefaut:
      "Modify your code according to the assignment instructions.",
    conseil: "Tip: edit your file",
    conseilSuite:
      'below before the timer runs out, then click "Check my code".',
    votreSolution: "Your solution",
    reinitialiser: "Reset",
    executionTests: "Running tests...",
    verifierCode: "Check my code →",
    tempsImpartiEcoule: "Time is up",
    limiteTemps:
      "The time limit for this challenge has been reached. You can now view your final report.",
    erreur: "Error",
    defiReussi: "Challenge passed!",
    defiNonValide: "Challenge partially passed or not passed",
    testsValides: "Hidden tests passed:",
    questions: "← Comprehension questions",
    consulterRapport: "View report →",
    retourAccueil: "← Back to home",
    erreurChargement:
      "Unable to load the challenge for this submission.",
    erreurCode: "Please write some code before checking it.",
    erreurTests: "An error occurred while running the challenge tests.",
    editeur: "Python code editor",
  },
  wo: {
    etiquette: "CODECHECK · JËFE JU SOPPI KOD BI",
    titre: "Jëfandikoo kod bi",
    introduction:
      "Soppi sa kod ci waxtu wi ñu la jox ngir matal li ñu la sant. Test yi nëbbu dañuy seet sa coppite ci anam bu automatik.",
    aucuneSoumission: "Amul benn jëfandikoo bu ñu tambalee",
    soumettreExplication:
      "Yónnee sa dépôt GitHub njëkk ngir jot ci sa défi bu ñu la waajal.",
    soumettreTp: "Yónnee TP bi →",
    chargement: "Mi ngi yebbi défi bi...",
    defiPratique: "Défi bu jëf",
    tempsEcoule: "Waxtu wi jeex na (00:00)",
    tempsRestant: "Waxtu wi des",
    modificationDemandee: "Coppite bi ñu la laaj ci sa kod",
    consigneParDefaut:
      "Soppi sa kod ni li ñu la sant ci TP bi.",
    conseil: "Ndigal : soppi sa fichier",
    conseilSuite:
      'ci suuf bala waxtu wi jeex, ba noppi nga bës "Seetal sama kod".',
    votreSolution: "Sa tontu",
    reinitialiser: "Delloo ci ndoorte",
    executionTests: "Mi ngi doxal test yi...",
    verifierCode: "Seetal sama kod →",
    tempsImpartiEcoule: "Waxtu wi jeex na",
    limiteTemps:
      "Waxtu bi ñu jagleel défi bi jeex na. Léegi mën nga xool sa rapport bu mujj.",
    erreur: "Njuumte",
    defiReussi: "Défi bi am na ndam!",
    defiNonValide: "Défi bi matul walla mat na ci genn wàll",
    testsValides: "Test yi nëbbu te am ndam:",
    questions: "← Laaj yi ci xam-xam",
    consulterRapport: "Xool rapport bi →",
    retourAccueil: "← Dellu ci xët wu njëkk",
    erreurChargement:
      "Mëneesul yebbi défi bi ci jëfandikoo bii.",
    erreurCode: "Bindal kod bala ngay seet ko.",
    erreurTests: "Njuumte am na bi test yi di dox.",
    editeur: "Béréb bu ñuy bind kod Python",
  },
} as const;

function formatTimer(totalSeconds: number): string {
  const safe = Math.max(0, totalSeconds);
  const minutes = Math.floor(safe / 60);
  const seconds = safe % 60;

  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

function getSavedDefiMode(submissionId: string): "classic" | "bughunt" | null {
  try {
    const val = sessionStorage.getItem(`codecheck_defi_mode_${submissionId}`);
    return val === "classic" || val === "bughunt" ? val : null;
  } catch {
    return null;
  }
}

function saveDefiMode(submissionId: string, mode: "classic" | "bughunt") {
  try {
    sessionStorage.setItem(`codecheck_defi_mode_${submissionId}`, mode);
  } catch {
    // ignore storage errors
  }
}

function isDesktopProctoringInjected(): boolean {
  return (
    typeof window !== "undefined" &&
    Boolean(
      (window as unknown as { __ccDesktopProctoringInjected?: boolean })
        .__ccDesktopProctoringInjected
    )
  );
}

function DefiPage() {
  const { i18n } = useTranslation();
  const { submissionId: paramId } = useParams();
  const [searchParams] = useSearchParams();
  const { user, loading: authLoading } = useAuth();
  const isTeacher = user?.role === "teacher";
  const requestedMode = searchParams.get("mode");

  const langueBrute = i18n.resolvedLanguage?.split("-")[0];
  const langue: Langue =
    langueBrute === "en" || langueBrute === "wo" ? langueBrute : "fr";
  const t = traductions[langue];

  const submissionId = paramId || getLastSubmissionId() || "";

  const [challenge, setChallenge] = useState<ChallengeResponse | null>(null);
  const [defiMode, setDefiMode] = useState<"classic" | "bughunt">("classic");
  const [modeChoiceRequired, setModeChoiceRequired] = useState(false);
  const [classicLoading, setClassicLoading] = useState(false);
  const [bugHunt, setBugHunt] = useState<BugHuntStartResponse | null>(null);
  const [bugHuntResult, setBugHuntResult] = useState<BugHuntSubmitResponse | null>(null);
  const [bugHuntLoading, setBugHuntLoading] = useState(false);
  const [attemptsUsed, setAttemptsUsed] = useState(0);
  const [maxAttempts, setMaxAttempts] = useState(3);
  const [code, setCode] = useState("");
  const [remainingSeconds, setRemainingSeconds] = useState<number | null>(null);
  const [chargement, setChargement] = useState(Boolean(submissionId));
  const [verification, setVerification] = useState(false);
  const [resultat, setResultat] = useState<ChallengeResult | null>(null);
  const [erreur, setErreur] = useState("");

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
    // B32 / A06 : reinitialise l'etat complet du defi sur changement de soumission
    setChallenge(null);
    setDefiMode("classic");
    setModeChoiceRequired(false);
    setBugHunt(null);
    setBugHuntResult(null);
    setResultat(null);
    setAttemptsUsed(0);
    setMaxAttempts(3);
    setCode("");
    setRemainingSeconds(null);

    const loadClassic = async () => {
      const data = await getChallenge(submissionId);
      if (cancelled) return;
      setChallenge(data);
      setCode(data.starter_code || "");
      setAttemptsUsed(data.attempts_used ?? 0);
      setMaxAttempts(data.max_attempts ?? 3);
      setRemainingSeconds(
        typeof data.remaining_seconds === "number"
          ? data.remaining_seconds
          : data.time_limit_seconds ?? 60
      );
      if (data.bug_hunt_active) {
        saveDefiMode(submissionId, "bughunt");
        setDefiMode("bughunt");
        try {
          const bh = await startBugHunt(submissionId);
          if (cancelled) return;
          setBugHunt(bh);
          setCode(bh.buggy_code);
          setRemainingSeconds(bh.remaining_seconds);
          setAttemptsUsed(bh.attempts_used ?? 0);
          setMaxAttempts(bh.max_attempts ?? 3);
        } catch {
          // starter_code deja verrouille sur buggy_code par le backend
        }
      } else {
        saveDefiMode(submissionId, "classic");
        setDefiMode("classic");
      }
    };

    const loadBugHunt = async () => {
      const bh = await startBugHunt(submissionId);
      if (cancelled) return;
      saveDefiMode(submissionId, "bughunt");
      setBugHunt(bh);
      setDefiMode("bughunt");
      setCode(bh.buggy_code);
      setRemainingSeconds(bh.remaining_seconds);
      setAttemptsUsed(bh.attempts_used ?? 0);
      setMaxAttempts(bh.max_attempts ?? 3);
    };

    // A06 : lecture seule getSubmission() avant de demarrer le chrono pour laisser le choix Classique vs Bug Hunt
    getSubmission(submissionId)
      .then(async (sub) => {
        if (cancelled) return;
        if (sub.status !== "ready") {
          setErreur(`Défi non disponible (statut : ${sub.status}).`);
          return;
        }

        const savedMode = getSavedDefiMode(submissionId);
        const alreadyStarted =
          Boolean(sub.challenge_started_at) ||
          Boolean(sub.bug_hunt_active) ||
          Boolean(savedMode);

        if (requestedMode === "bughunt") {
          await loadBugHunt();
        } else if (isTeacher || requestedMode === "classic" || alreadyStarted) {
          if (sub.bug_hunt_active || savedMode === "bughunt") {
            try {
              await loadBugHunt();
            } catch {
              await loadClassic();
            }
          } else {
            await loadClassic();
          }
        } else {
          // Etudiant n'ayant pas encore demarre : affiche le selecteur de mode sans declencher challenge_started_at
          setModeChoiceRequired(true);
        }
      })
      .catch((err) => {
        if (cancelled) return;
        setErreur(
          err instanceof Error ? err.message : t.erreurChargement
        );
      })
      .finally(() => {
        if (!cancelled) setChargement(false);
      });

    return () => {
      cancelled = true;
    };
  }, [submissionId, authLoading, isTeacher, requestedMode]);

  // Décompte local du temps restant, synchronisé au chargement avec le serveur.
  useEffect(() => {
    if (remainingSeconds === null || remainingSeconds <= 0) return;

    const interval = window.setInterval(() => {
      setRemainingSeconds((prev) => {
        if (prev === null || prev <= 1) return 0;
        return prev - 1;
      });
    }, 1000);

    return () => window.clearInterval(interval);
  }, [remainingSeconds !== null && remainingSeconds > 0]);

  const timeExpired = remainingSeconds !== null && remainingSeconds <= 0;

  // Telemetrie comportementale discrete pendant le Defi chronometre (PDF #2 & #20, A33, A35)
  useEffect(() => {
    if (!submissionId) return;
    const pyApi = (
      window as unknown as {
        pywebview?: {
          api?: {
            enter_exam_lock?: (s: string, t: string) => void;
            exit_exam_lock?: () => void;
          };
        };
      }
    ).pywebview?.api;

    if (timeExpired) {
      try {
        pyApi?.exit_exam_lock?.();
      } catch {
        // ignore
      }
      return;
    }

    const isDesktop = typeof window !== "undefined" && Boolean((window as unknown as { pywebview?: unknown }).pywebview);
    const source: "desktop_pywebview" | "web_browser" = isDesktop ? "desktop_pywebview" : "web_browser";
    let hiddenSince = 0;

    const storedToken = getStoredToken() || "";
    if (pyApi?.enter_exam_lock && storedToken) {
      try {
        pyApi.enter_exam_lock(submissionId, storedToken);
      } catch {
        // ignore
      }
    }

    const onVisibility = () => {
      if (isDesktopProctoringInjected()) return;
      if (document.hidden) {
        hiddenSince = Date.now();
        void sendExamTelemetryEvents(submissionId, [
          { event_type: "visibility_hidden", source, phase: "challenge", detail: "Changement d'onglet pendant le défi" },
        ]).catch(() => {});
      } else if (hiddenSince > 0) {
        const dur = Math.min(3_600_000, Math.max(0, Date.now() - hiddenSince));
        hiddenSince = 0;
        void sendExamTelemetryEvents(submissionId, [
          { event_type: "focus_restored", source, phase: "challenge", duration_ms: dur, detail: "Retour sur le défi" },
        ]).catch(() => {});
      }
    };

    const onBlur = () => {
      if (isDesktopProctoringInjected()) return;
      if (!document.hidden) {
        void sendExamTelemetryEvents(submissionId, [
          { event_type: "window_blur", source, phase: "challenge", detail: "Perte de focus fenêtre" },
        ]).catch(() => {});
      }
    };

    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("blur", onBlur);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("blur", onBlur);
      try {
        pyApi?.exit_exam_lock?.();
      } catch {
        // ignore
      }
    };
  }, [submissionId, timeExpired]);

  async function demarrerDefiClassique() {
    if (!submissionId || classicLoading) return;
    setErreur("");
    setClassicLoading(true);
    try {
      const data = await getChallenge(submissionId);
      setChallenge(data);
      setCode(data.starter_code || "");
      setAttemptsUsed(data.attempts_used ?? 0);
      setMaxAttempts(data.max_attempts ?? 3);
      setRemainingSeconds(
        typeof data.remaining_seconds === "number"
          ? data.remaining_seconds
          : data.time_limit_seconds ?? 60
      );
      setModeChoiceRequired(false);
      if (data.bug_hunt_active) {
        saveDefiMode(submissionId, "bughunt");
        setDefiMode("bughunt");
        try {
          const bh = await startBugHunt(submissionId);
          setBugHunt(bh);
          setCode(bh.buggy_code);
          setRemainingSeconds(bh.remaining_seconds);
          setAttemptsUsed(bh.attempts_used ?? 0);
          setMaxAttempts(bh.max_attempts ?? 3);
        } catch {
          // starter_code deja verrouille
        }
      } else {
        saveDefiMode(submissionId, "classic");
        setDefiMode("classic");
      }
    } catch (err) {
      setErreur(err instanceof Error ? err.message : t.erreurChargement);
    } finally {
      setClassicLoading(false);
    }
  }

  async function activerBugHunt() {
    if (!submissionId || bugHuntLoading) return;
    setErreur("");
    setBugHuntResult(null);
    if (bugHunt) {
      setModeChoiceRequired(false);
      setDefiMode("bughunt");
      setCode(bugHunt.buggy_code);
      return;
    }
    setBugHuntLoading(true);
    try {
      const data = await startBugHunt(submissionId);
      saveDefiMode(submissionId, "bughunt");
      setBugHunt(data);
      setModeChoiceRequired(false);
      setDefiMode("bughunt");
      setCode(data.buggy_code);
      setRemainingSeconds(data.remaining_seconds);
      setAttemptsUsed(data.attempts_used ?? 0);
      setMaxAttempts(data.max_attempts ?? 3);
    } catch (err) {
      setErreur(
        err instanceof Error
          ? err.message
          : "Impossible d'injecter un bug automatique sur cette soumission."
      );
    } finally {
      setBugHuntLoading(false);
    }
  }

  const attemptsExhausted = maxAttempts > 0 && attemptsUsed >= maxAttempts;
  const challengeCompleted = Boolean(resultat?.passed || bugHuntResult?.fixed);
  const classicLockedForStudent =
    !isTeacher && Boolean(challenge) && !bugHunt && !challenge?.bug_hunt_active;

  async function verifierCode() {
    if (!submissionId || timeExpired || attemptsExhausted || challengeCompleted) return;

    if (code.trim() === "") {
      setErreur(t.erreurCode);
      return;
    }

    setErreur("");
    setVerification(true);

    try {
      if (defiMode === "bughunt") {
        const res = await submitBugHunt(submissionId, code);
        setBugHuntResult(res);
        setAttemptsUsed(res.attempts_used);
        setMaxAttempts(res.max_attempts);
      } else {
        const res = await submitChallenge(submissionId, code);
        setResultat(res);
        setAttemptsUsed((prev) => prev + 1);
      }
    } catch (err) {
      setErreur(err instanceof Error ? err.message : t.erreurTests);
    } finally {
      setVerification(false);
    }
  }

  function reinitialiserCode() {
    if (timeExpired || attemptsExhausted || challengeCompleted) return;

    setCode(
      defiMode === "bughunt"
        ? bugHunt?.buggy_code || ""
        : challenge?.starter_code || ""
    );
    setResultat(null);
    setBugHuntResult(null);
    setErreur("");
  }

  const timerStyle =
    remainingSeconds !== null && remainingSeconds <= 60
      ? { background: "#fee2e2", color: "#b91c1c" }
      : remainingSeconds !== null && remainingSeconds <= 180
        ? { background: "#fef3c7", color: "#92400e" }
        : { background: "#eef2ff", color: "#3730a3" };

  const fichierCible = bugHunt?.target_file || challenge?.target_file || "stats.py";

  return (
    <main className="defi-page">
      <div className="defi-conteneur">
        <p className="defi-etiquette">{t.etiquette}</p>

        <h1>{t.titre}</h1>

        <p className="defi-introduction">{t.introduction}</p>

        {!submissionId ? (
          <section className="defi-carte">
            <h2>{t.aucuneSoumission}</h2>
            <p>{t.soumettreExplication}</p>
            <Link to="/#soumission">{t.soumettreTp}</Link>
          </section>
        ) : chargement ? (
          <section className="defi-carte">
            <h2>{t.chargement}</h2>
          </section>
        ) : modeChoiceRequired && !challenge && !bugHunt ? (
          <section className="defi-carte">
            <div className="defi-carte-entete">
              <span className="defi-badge">Choix du mode de défi (30 pts)</span>
            </div>
            <h2>Choisissez votre épreuve pratique avant de lancer le chronomètre</h2>
            <p>
              Le chronomètre officiel (1 minute · 3 essais max) démarre uniquement lorsque vous
              sélectionnez un mode. Une fois démarré, le choix est verrouillé pour cette soumission.
            </p>
            {erreur && (
              <p role="alert" style={{ color: "#f87171", marginBottom: "14px" }}>
                {erreur}
              </p>
            )}
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
                gap: "16px",
                marginTop: "12px",
              }}
            >
              <div
                style={{
                  padding: "18px",
                  borderRadius: "12px",
                  border: "1px solid var(--bordure)",
                  background: "var(--fond-secondaire)",
                  display: "flex",
                  flexDirection: "column",
                  gap: "10px",
                }}
              >
                <strong style={{ display: "inline-flex", alignItems: "center", gap: "8px", fontSize: "16px" }}>
                  <Code2 size={18} style={{ color: "var(--bleu-clair)" }} />
                  Défi de modification classique (1 min)
                </strong>
                <p style={{ margin: 0, fontSize: "13.5px", color: "var(--texte-secondaire)" }}>
                  Adaptez directement votre code pour répondre à une nouvelle consigne vérifiée
                  par des tests cachés en sandbox.
                </p>
                <button
                  type="button"
                  className="defi-bouton-principal"
                  disabled={classicLoading || bugHuntLoading}
                  onClick={() => {
                    void demarrerDefiClassique();
                  }}
                >
                  {classicLoading ? t.chargement : "Lancer le défi classique →"}
                </button>
              </div>

              <div
                style={{
                  padding: "18px",
                  borderRadius: "12px",
                  border: "1px solid rgba(251, 146, 60, 0.45)",
                  background: "var(--fond-secondaire)",
                  display: "flex",
                  flexDirection: "column",
                  gap: "10px",
                }}
              >
                <strong style={{ display: "inline-flex", alignItems: "center", gap: "8px", fontSize: "16px" }}>
                  <Bug size={18} style={{ color: "#fb923c" }} />
                  Mode Injection de Bug (Bug Hunt)
                </strong>
                <p style={{ margin: 0, fontSize: "13.5px", color: "var(--texte-secondaire)" }}>
                  CodeCheck injecte automatiquement un bug subtil par mutation AST dans votre propre
                  code. Diagnostiquez les symptômes et réparez-le.
                </p>
                <button
                  type="button"
                  className="defi-bouton-secondaire"
                  disabled={bugHuntLoading || classicLoading}
                  onClick={() => {
                    void activerBugHunt();
                  }}
                  style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", gap: "6px" }}
                >
                  <Bug size={15} />
                  {bugHuntLoading ? "Injection de bug AST..." : "Lancer le mode Bug Hunt →"}
                </button>
              </div>
            </div>
            <div className="defi-navigation" style={{ marginTop: "18px" }}>
              <Link to={`/questions/${submissionId}`}>{t.questions}</Link>
              <Link to={`/rapport/${submissionId}`}>{t.consulterRapport}</Link>
            </div>
          </section>
        ) : erreur && !challenge && !bugHunt ? (
          <section className="defi-carte" role="alert">
            <h2>{t.erreur}</h2>
            <p style={{ color: "#f87171" }}>{erreur}</p>
            <div style={{ marginTop: "12px", display: "flex", gap: "12px", flexWrap: "wrap" }}>
              <Link to={`/questions/${submissionId}`}>{t.questions}</Link>
              <Link to={`/rapport/${submissionId}`}>{t.consulterRapport}</Link>
            </div>
          </section>
        ) : (
          <>
            <div style={{ display: "flex", gap: "10px", marginBottom: "16px", flexWrap: "wrap" }}>
              <button
                type="button"
                className={defiMode === "classic" ? "defi-bouton-principal" : "defi-bouton-secondaire"}
                disabled={Boolean(bugHunt || challenge?.bug_hunt_active)}
                title={
                  bugHunt || challenge?.bug_hunt_active
                    ? "Mode Bug Hunt verrouillé jusqu'à la fin du défi"
                    : undefined
                }
                onClick={() => {
                  if (bugHunt || challenge?.bug_hunt_active) return;
                  setDefiMode("classic");
                  setCode(challenge?.starter_code || "");
                  setErreur("");
                }}
              >
                {t.defiPratique}
              </button>
              <button
                type="button"
                className={defiMode === "bughunt" ? "defi-bouton-principal" : "defi-bouton-secondaire"}
                onClick={activerBugHunt}
                disabled={bugHuntLoading || classicLockedForStudent}
                title={
                  classicLockedForStudent
                    ? "Le défi classique est déjà démarré : impossible de basculer vers le mode Bug Hunt."
                    : undefined
                }
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "6px",
                  opacity: classicLockedForStudent ? 0.55 : 1,
                }}
              >
                <Bug size={15} />
                {bugHuntLoading
                  ? "Injection de bug AST..."
                  : "Mode Injection de Bug (Bug Hunt)"}
              </button>
            </div>

            <section className="defi-carte">
              <div className="defi-carte-entete">
                <span className="defi-badge">
                  {defiMode === "bughunt" ? "Bug Hunt AST · Auto-injecté" : t.defiPratique}
                </span>

                <div
                  style={{
                    display: "flex",
                    gap: "8px",
                    alignItems: "center",
                    flexWrap: "wrap",
                  }}
                >
                  {remainingSeconds !== null && (
                    <span
                      className="defi-difficulte"
                      style={{
                        ...timerStyle,
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "6px",
                      }}
                      aria-live="polite"
                    >
                      <Clock size={14} strokeWidth={2} />
                      {timeExpired
                        ? t.tempsEcoule
                        : `${t.tempsRestant} : ${formatTimer(remainingSeconds)}`}
                    </span>
                  )}

                  <span
                    className="defi-difficulte"
                    style={
                      attemptsExhausted
                        ? { background: "#fee2e2", color: "#b91c1c" }
                        : undefined
                    }
                  >
                    {langue === "en"
                      ? `Attempts: ${attemptsUsed} / ${maxAttempts}`
                      : `Essais : ${attemptsUsed} / ${maxAttempts}`}
                  </span>

                  <span className="defi-difficulte">{fichierCible}</span>
                </div>
              </div>

              <h2>
                {defiMode === "bughunt"
                  ? "Retrouvez et réparez le bug injecté dans votre propre code"
                  : t.modificationDemandee}
              </h2>

              <p>
                {defiMode === "bughunt"
                  ? bugHunt?.prompt || "Chargement du bug injecté..."
                  : challenge?.prompt || t.consigneParDefaut}
              </p>

              {defiMode === "bughunt" && bugHunt && bugHunt.broken_symptoms.length > 0 && (
                <ul style={{ margin: "8px 0 10px", paddingLeft: "20px", color: "#fb923c", fontSize: "13.5px" }}>
                  {bugHunt.broken_symptoms.map((sym, idx) => (
                    <li key={idx}>{sym}</li>
                  ))}
                </ul>
              )}

              {defiMode === "bughunt" && bugHuntResult && (
                <div
                  style={{
                    marginTop: "10px",
                    padding: "12px 14px",
                    borderRadius: "10px",
                    border: `1px solid ${bugHuntResult.fixed ? "#4ade80" : "#f87171"}`,
                    background: bugHuntResult.fixed
                      ? "rgba(34, 197, 94, 0.12)"
                      : "rgba(239, 68, 68, 0.12)",
                  }}
                >
                  <strong style={{ color: bugHuntResult.fixed ? "#4ade80" : "#f87171" }}>
                    {bugHuntResult.verdict_fr}
                  </strong>
                  {!bugHuntResult.fixed &&
                    bugHuntResult.failed_details &&
                    bugHuntResult.failed_details.length > 0 && (
                      <ul
                        style={{
                          margin: "8px 0 0",
                          paddingLeft: "20px",
                          color: "#fca5a5",
                          fontSize: "13px",
                        }}
                      >
                        {bugHuntResult.failed_details.map((detail, idx) => (
                          <li key={idx}>{detail}</li>
                        ))}
                      </ul>
                    )}
                  {bugHuntResult.diff && (
                    <pre
                      style={{
                        marginTop: "8px",
                        padding: "10px",
                        borderRadius: "8px",
                        background: "#0b1120",
                        color: "#e2e8f0",
                        fontSize: "12px",
                        overflowX: "auto",
                      }}
                    >
                      {bugHuntResult.diff}
                    </pre>
                  )}
                </div>
              )}

              <p className="defi-conseil">
                {t.conseil} <code>{fichierCible}</code> {t.conseilSuite}
              </p>
            </section>

            <section className="defi-editeur">
              <div className="defi-editeur-entete">
                <div>
                  <span className="defi-point defi-point-rouge" />
                  <span className="defi-point defi-point-jaune" />
                  <span className="defi-point defi-point-vert" />
                </div>

                <span>{fichierCible}</span>
                <span>
                  {(() => {
                    const lang = (challenge?.language || "").toLowerCase();
                    if (lang === "javascript" || fichierCible.endsWith(".js") || fichierCible.endsWith(".mjs")) return "JavaScript / Node.js";
                    if (lang === "java" || fichierCible.endsWith(".java")) return "Java";
                    if (lang === "php" || fichierCible.endsWith(".php")) return "PHP";
                    if (lang === "dart" || fichierCible.endsWith(".dart")) return "Dart";
                    if (lang === "rust" || fichierCible.endsWith(".rs")) return "Rust";
                    return "Python";
                  })()}
                </span>
              </div>

              <label htmlFor="code-solution">{t.votreSolution}</label>

              <textarea
                id="code-solution"
                className="defi-zone-code"
                value={code}
                onChange={(e) => {
                  if (timeExpired) return;
                  setCode(e.target.value);
                  setErreur("");
                }}
                onPaste={(e) => {
                  if (!submissionId || timeExpired || isDesktopProctoringInjected()) return;
                  const pasted = e.clipboardData?.getData("text") || "";
                  if (pasted.length >= 80) {
                    const isDesktop = Boolean((window as unknown as { pywebview?: unknown }).pywebview);
                    void sendExamTelemetryEvents(submissionId, [
                      {
                        event_type: "large_paste",
                        source: isDesktop ? "desktop_pywebview" : "web_browser",
                        phase: "challenge",
                        pasted_chars: Math.min(200_000, pasted.length),
                        detail: "Copier-coller massif dans l'éditeur du défi",
                      },
                    ]).catch(() => {});
                  }
                }}
                disabled={timeExpired || attemptsExhausted || challengeCompleted}
                spellCheck={false}
                autoCapitalize="off"
                autoComplete="off"
                autoCorrect="off"
                aria-label={t.editeur}
              />

              <div className="defi-actions">
                <button
                  type="button"
                  className="defi-bouton-secondaire"
                  onClick={reinitialiserCode}
                  disabled={verification || timeExpired || attemptsExhausted || challengeCompleted}
                >
                  {t.reinitialiser}
                </button>

                <button
                  type="button"
                  className="defi-bouton-principal"
                  onClick={verifierCode}
                  disabled={verification || timeExpired || attemptsExhausted || challengeCompleted}
                >
                  {timeExpired
                    ? t.tempsEcoule
                    : challengeCompleted
                      ? t.defiReussi
                      : attemptsExhausted
                        ? langue === "en"
                          ? `Max attempts reached (${attemptsUsed}/${maxAttempts})`
                          : `Essais épuisés (${attemptsUsed}/${maxAttempts})`
                        : verification
                          ? t.executionTests
                          : t.verifierCode}
                </button>
              </div>

              {timeExpired && (
                <div className="defi-resultat" role="alert">
                  <h3>{t.tempsImpartiEcoule}</h3>
                  <p style={{ color: "#b91c1c" }}>{t.limiteTemps}</p>
                </div>
              )}

              {erreur && (
                <div className="defi-resultat" role="alert">
                  <h3>{t.erreur}</h3>
                  <p style={{ color: "#b91c1c" }}>{erreur}</p>
                </div>
              )}

              {resultat && (
                <div className="defi-resultat" role="status">
                  <h3>
                    {resultat.passed ? t.defiReussi : t.defiNonValide}
                  </h3>

                  <p>
                    {t.testsValides}{" "}
                    <strong>
                      {resultat.tests_passed} / {resultat.tests_total}
                    </strong>
                    .
                  </p>
                </div>
              )}
            </section>

            <div className="defi-navigation">
              <Link to={`/questions/${submissionId}`}>{t.questions}</Link>
              <Link to={`/rapport/${submissionId}`}>
                {t.consulterRapport}
              </Link>
            </div>
          </>
        )}

        <Link to="/" className="defi-retour">
          {t.retourAccueil}
        </Link>
      </div>
    </main>
  );
}

export default DefiPage;
