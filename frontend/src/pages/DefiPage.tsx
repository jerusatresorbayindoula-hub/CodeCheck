
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Bug, Clock, Code2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import {
  getChallenge,
  getLastSubmissionId,
  getSubmission,
  getStoredToken,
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
    choixMode: "Choix du mode de défi",
    choixModeIntro: "Choisissez votre épreuve pratique avant de lancer le chronomètre.",
    classiqueExplication: "Adaptez votre code selon la consigne et les tests cachés.",
    bugHuntExplication: "Diagnostiquez et réparez le bug injecté dans votre propre code.",
    lancerClassique: "Lancer le défi classique →",
    lancerBugHunt: "Lancer le mode Bug Hunt →",
    essais: "Essais",
    essaisEpuises: "Essais épuisés",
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
    choixMode: "Choose a challenge mode",
    choixModeIntro: "Choose your practical challenge before starting the timer.",
    classiqueExplication: "Adapt your code to the prompt and hidden tests.",
    bugHuntExplication: "Diagnose and repair the bug injected into your own code.",
    lancerClassique: "Start the classic challenge →",
    lancerBugHunt: "Start Bug Hunt →",
    essais: "Attempts",
    essaisEpuises: "No attempts left",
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
    choixMode: "Tànn xeetu défi bi",
    choixModeIntro: "Tànnal sa défi bala waxtu wi di tàmbali.",
    classiqueExplication: "Soppi sa kod ni li ñu la sant, seetal ko ak test yi nëbbu.",
    bugHuntExplication: "Seetal te jubale bug bi ñu dugal ci sa kod.",
    lancerClassique: "Tàmbali défi bu jëf →",
    lancerBugHunt: "Tàmbali Bug Hunt →",
    essais: "Jéem",
    essaisEpuises: "Jéem yi jeex nañu",
  },
} as const;

function formatTimer(totalSeconds: number): string {
  const safe = Math.max(0, totalSeconds);
  const minutes = Math.floor(safe / 60);
  const seconds = safe % 60;

  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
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
  const { user, loading: authLoading } = useAuth();
  const isTeacher = user?.role === "teacher";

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
    // B32 : reinitialise l'etat complet du defi sur changement de soumission
    setChallenge(null);
    setDefiMode("classic");
    setModeChoiceRequired(false);
    setAttemptsUsed(0);
    setMaxAttempts(3);
    setBugHunt(null);
    setBugHuntResult(null);
    setResultat(null);
    setCode("");
    setRemainingSeconds(null);

    const loadClassic = async () => {
      const data = await getChallenge(submissionId);
      if (cancelled) return;
      setChallenge(data);
      setAttemptsUsed(data.attempts_used ?? 0);
      setMaxAttempts(data.max_attempts ?? 3);
      setCode(data.starter_code || "");
      setRemainingSeconds(
        typeof data.remaining_seconds === "number"
          ? data.remaining_seconds
          : data.time_limit_seconds ?? 60
      );
      setModeChoiceRequired(false);
      if (data.bug_hunt_active) {
        setDefiMode("bughunt");
        try {
          const bugHuntData = await startBugHunt(submissionId);
          if (cancelled) return;
          setBugHunt(bugHuntData);
          setCode(bugHuntData.buggy_code);
          setRemainingSeconds(bugHuntData.remaining_seconds);
          setAttemptsUsed(bugHuntData.attempts_used ?? 0);
          setMaxAttempts(bugHuntData.max_attempts ?? 3);
        } catch (err) {
          if (!cancelled) {
            setErreur(err instanceof Error ? err.message : t.erreurChargement);
          }
        }
      } else {
        setDefiMode("classic");
      }
    };

    const loadBugHunt = async () => {
      const bugHuntData = await startBugHunt(submissionId);
      if (cancelled) return;
      setBugHunt(bugHuntData);
      setDefiMode("bughunt");
      setCode(bugHuntData.buggy_code);
      setRemainingSeconds(bugHuntData.remaining_seconds);
      setAttemptsUsed(bugHuntData.attempts_used ?? 0);
      setMaxAttempts(bugHuntData.max_attempts ?? 3);
      setModeChoiceRequired(false);
    };

    getSubmission(submissionId)
      .then(async (sub) => {
        if (cancelled) return;
        if (sub.status !== "ready") {
          setErreur(`Défi non disponible (statut : ${sub.status}).`);
          return;
        }
        if (isTeacher || sub.challenge_started_at || sub.bug_hunt_active) {
          if (sub.bug_hunt_active) {
            try {
              await loadBugHunt();
            } catch {
              await loadClassic();
            }
          } else {
            await loadClassic();
          }
        } else {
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
  }, [submissionId, authLoading, isTeacher]);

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
  const attemptsExhausted = maxAttempts > 0 && attemptsUsed >= maxAttempts;
  const challengeCompleted = Boolean(resultat?.passed || bugHuntResult?.fixed);
  const classicLockedForStudent =
    !isTeacher && Boolean(challenge) && !bugHunt && !challenge?.bug_hunt_active;

  // Telemetrie comportementale discrete pendant le Defi chronometre (PDF #2 & #20)
  useEffect(() => {
    if (!submissionId) return;
    const pyApi = (
      window as unknown as {
        pywebview?: {
          api?: {
            enter_exam_lock?: (id: string, token: string) => void;
            exit_exam_lock?: () => void;
          };
        };
      }
    ).pywebview?.api;
    if (timeExpired) {
      try {
        pyApi?.exit_exam_lock?.();
      } catch {
        // Desktop bridge failures must not prevent the challenge from closing.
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
        // Desktop bridge failures must not prevent navigation.
      }
    };
  }, [submissionId, timeExpired]);

  async function activerBugHunt() {
    if (!submissionId || bugHuntLoading || classicLoading) return;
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
      setBugHunt(data);
      setModeChoiceRequired(false);
      setDefiMode("bughunt");
      setCode(data.buggy_code);
      setRemainingSeconds(data.remaining_seconds);
      setAttemptsUsed(data.attempts_used ?? 0);
      setMaxAttempts(data.max_attempts ?? 3);
    } catch (err) {
      setDefiMode("classic");
      setErreur(
        err instanceof Error
          ? err.message
          : "Impossible d'injecter un bug automatique sur cette soumission."
      );
    } finally {
      setBugHuntLoading(false);
    }
  }

  async function demarrerDefiClassique() {
    if (!submissionId || classicLoading || bugHuntLoading) return;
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
        setDefiMode("bughunt");
        const bugHuntData = await startBugHunt(submissionId);
        setBugHunt(bugHuntData);
        setCode(bugHuntData.buggy_code);
        setRemainingSeconds(bugHuntData.remaining_seconds);
        setAttemptsUsed(bugHuntData.attempts_used ?? 0);
        setMaxAttempts(bugHuntData.max_attempts ?? 3);
      } else {
        setDefiMode("classic");
      }
    } catch (err) {
      setErreur(err instanceof Error ? err.message : t.erreurChargement);
    } finally {
      setClassicLoading(false);
    }
  }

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
              <span className="defi-badge">{t.choixMode}</span>
            </div>
            <h2>{t.choixModeIntro}</h2>
            <p>
              {langue === "en"
                ? "The server timer starts only after you select a mode. The selection is locked once the challenge begins."
                : "Le chronomètre serveur démarre après votre choix. Le mode est verrouillé dès le début du défi."}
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
              <div className="defi-carte">
                <strong style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                  <Code2 size={18} />
                  {t.defiPratique}
                </strong>
                <p>{t.classiqueExplication}</p>
                <button
                  type="button"
                  className="defi-bouton-principal"
                  disabled={classicLoading || bugHuntLoading}
                  onClick={() => void demarrerDefiClassique()}
                >
                  {classicLoading ? t.chargement : t.lancerClassique}
                </button>
              </div>
              <div className="defi-carte">
                <strong style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                  <Bug size={18} />
                  Bug Hunt
                </strong>
                <p>{t.bugHuntExplication}</p>
                <button
                  type="button"
                  className="defi-bouton-secondaire"
                  disabled={classicLoading || bugHuntLoading}
                  onClick={() => void activerBugHunt()}
                >
                  <Bug size={15} />
                  {bugHuntLoading ? t.chargement : t.lancerBugHunt}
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
              <Link to={`/suivi/${submissionId}`}>{t.questions}</Link>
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
                    ? "Le défi classique a démarré : le mode ne peut plus être changé."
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
                    {t.essais} : {attemptsUsed} / {maxAttempts}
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
                  if (timeExpired || attemptsExhausted || challengeCompleted) return;
                  setCode(e.target.value);
                  setErreur("");
                }}
                onPaste={(e) => {
                  if (
                    !submissionId ||
                    timeExpired ||
                    attemptsExhausted ||
                    challengeCompleted ||
                    isDesktopProctoringInjected()
                  ) return;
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
                        ? t.essaisEpuises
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
