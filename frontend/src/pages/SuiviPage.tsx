
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Info,
  RefreshCw,
} from "lucide-react";
import {
  getLastSubmissionId,
  getSubmission,
  setLastSubmissionId,
} from "../api/client";
import type { SubmissionStateResponse } from "../types/api";
import AgentGraphLive from "../components/AgentGraphLive";
import "./SuiviPage.css";

type Langue = "fr" | "en" | "wo";

const traductions = {
  fr: {
    etiquette: "CODECHECK",
    titre: "Suivi de l'analyse",
    introduction:
      "Consultez en temps réel les étapes de traitement de votre travail de programmation.",
    aucuneSoumission: "Aucune soumission sélectionnée",
    descriptionAucuneSoumission:
      "Soumettez d'abord votre dépôt GitHub depuis la page d'accueil pour suivre son analyse.",
    soumettreTP: "Soumettre un TP",
    chargement: "Chargement...",
    analyseTerminee: "Analyse terminée — Prêt !",
    analyseInterrompue: "Analyse interrompue",
    analyseEnCours: "Analyse AST et préparation des questions...",
    testsEnCours: "Exécution des tests en cours...",
    fileAttente: "Soumission en file d'attente...",
    inaccessible: "Le dépôt est inaccessible ou le code n'a pas pu être exécuté.",
    testsPublics: "Tests publics",
    passerQuestions: "Passez aux questions de compréhension.",
    traitementEnCours:
      "Votre travail est en cours de traitement. Cette page se met à jour automatiquement.",
    pret: "Prêt",
    echec: "Échec",
    enCours: "En cours",
    progression: "Progression",
    etapesSurQuatre: (n: number) => `${n} étape${n > 1 ? "s" : ""} sur 4`,
    progressionAnalyse: "Progression de l'analyse",
    etapesAnalyse: "Étapes de l'analyse",
    soumissionTP: "Soumission du TP",
    depotRecu: (nom: string, id: string) =>
      `Dépôt reçu pour ${nom} (${id}).`,
    transmissionDepot: "Transmission de votre dépôt GitHub.",
    executionTests: "Exécution des tests en sandbox",
    testsTermines: (passes: number, total: number) =>
      `Tests publics terminés : ${passes} / ${total} réussis.`,
    echecTests: "Échec lors de l'exécution des tests.",
    clonageTests:
      "Clonage du dépôt et exécution isolée des tests publics.",
    analyseQuestions: "Analyse AST et questions de compréhension",
    questionsGenerees: "3 questions ciblées générées à partir de votre code.",
    analyseStatique: "Analyse statique AST et calcul des réponses de référence.",
    pretEvaluation: "Prêt pour l'évaluation",
    accesEvaluation:
      "Vous pouvez maintenant répondre aux questions puis réaliser le défi.",
    accesQuestionsDefi:
      "Accès aux questions, au défi pratique et au rapport final.",
    etapeTerminee: "Étape terminée",
    etapeEnCours: "Étape en cours",
    etapeEnAttente: "Étape en attente",
    termine: "Terminé",
    retourAccueil: "← Retour à l'accueil",
    accederQuestions: "Accéder aux questions →",
    autreDepot: "Soumettre un autre dépôt",
    retourErreur: "Impossible de récupérer l'état de la soumission.",
  },
  en: {
    etiquette: "CODECHECK",
    titre: "Analysis progress",
    introduction:
      "Follow the processing stages of your programming assignment in real time.",
    aucuneSoumission: "No submission selected",
    descriptionAucuneSoumission:
      "First submit your GitHub repository from the home page to track its analysis.",
    soumettreTP: "Submit an assignment",
    chargement: "Loading...",
    analyseTerminee: "Analysis complete — Ready!",
    analyseInterrompue: "Analysis interrupted",
    analyseEnCours: "AST analysis and question preparation...",
    testsEnCours: "Running tests...",
    fileAttente: "Submission queued...",
    inaccessible: "The repository is inaccessible or the code could not be executed.",
    testsPublics: "Public tests",
    passerQuestions: "Continue to the comprehension questions.",
    traitementEnCours:
      "Your work is being processed. This page updates automatically.",
    pret: "Ready",
    echec: "Failed",
    enCours: "In progress",
    progression: "Progress",
    etapesSurQuatre: (n: number) => `${n} of 4 steps`,
    progressionAnalyse: "Analysis progress",
    etapesAnalyse: "Analysis steps",
    soumissionTP: "Assignment submission",
    depotRecu: (nom: string, id: string) =>
      `Repository received for ${nom} (${id}).`,
    transmissionDepot: "Submitting your GitHub repository.",
    executionTests: "Running tests in the sandbox",
    testsTermines: (passes: number, total: number) =>
      `Public tests completed: ${passes} / ${total} passed.`,
    echecTests: "An error occurred while running the tests.",
    clonageTests:
      "Cloning the repository and running public tests in isolation.",
    analyseQuestions: "AST analysis and comprehension questions",
    questionsGenerees: "3 targeted questions generated from your code.",
    analyseStatique: "AST static analysis and calculation of reference answers.",
    pretEvaluation: "Ready for evaluation",
    accesEvaluation:
      "You can now answer the questions and complete the challenge.",
    accesQuestionsDefi:
      "Access the questions, practical challenge, and final report.",
    etapeTerminee: "Step completed",
    etapeEnCours: "Step in progress",
    etapeEnAttente: "Step pending",
    termine: "Completed",
    retourAccueil: "← Back to home",
    accederQuestions: "Go to questions →",
    autreDepot: "Submit another repository",
    retourErreur: "Unable to retrieve the submission status.",
  },
  wo: {
    etiquette: "CODECHECK",
    titre: "Toppatoo ci liggéey bi",
    introduction:
      "Xool ci waxtu wi ni sa liggéeyu programasyon di jaar.",
    aucuneSoumission: "Amul benn liggéey buñu tann",
    descriptionAucuneSoumission:
      "Yónnee sa repository GitHub ci xët bu njëkk ngir toppatoo ko.",
    soumettreTP: "Yónnee ab devoir",
    chargement: "Mi ngi yeb...",
    analyseTerminee: "Toppatoo bi jeex na — Pare na!",
    analyseInterrompue: "Toppatoo bi taxaw na",
    analyseEnCours: "Toppatoo AST ak waajal laaj yi...",
    testsEnCours: "Test yi dañuy dox...",
    fileAttente: "Sa liggéey mi ngi ci wet...",
    inaccessible: "Mënuloo jot ci repository bi walla code bi mënul dox.",
    testsPublics: "Test yi ñépp mën a gis",
    passerQuestions: "Demal ci laaj yi.",
    traitementEnCours:
      "Sa liggéey mi ngi ci toppatoo. Xët wi dafay yeesal boppam.",
    pret: "Pare na",
    echec: "Laaj na",
    enCours: "Mi ngi dox",
    progression: "Jàllukaay yi",
    etapesSurQuatre: (n: number) => `${n} ci 4 jàllukaay`,
    progressionAnalyse: "Jàllukaayu toppatoo bi",
    etapesAnalyse: "Jàllukaayi toppatoo bi",
    soumissionTP: "Yónnee devoir bi",
    depotRecu: (nom: string, id: string) =>
      `Repository bi jot na ci ${nom} (${id}).`,
    transmissionDepot: "Yónnee sa repository GitHub.",
    executionTests: "Doxal test yi ci sandbox",
    testsTermines: (passes: number, total: number) =>
      `Test yi jeex nañu: ${passes} / ${total} antu nañu.`,
    echecTests: "Am na njumte ci doxal test yi.",
    clonageTests: "Dugal repository bi te doxal test yi ci kawara.",
    analyseQuestions: "Toppatoo AST ak laaj yi",
    questionsGenerees: "3 laaj yu aju ci sa code lañu defar.",
    analyseStatique: "Toppatoo AST ak waajal tontu yi.",
    pretEvaluation: "Pare nañu ngir natt",
    accesEvaluation:
      "Mën nga tontu laaj yi te def défi bi léegi.",
    accesQuestionsDefi:
      "Jot ci laaj yi, défi bi ak rapport bu mujj bi.",
    etapeTerminee: "Jàllukaay bi jeex na",
    etapeEnCours: "Jàllukaay bi mi ngi dox",
    etapeEnAttente: "Jàllukaay bi mi ngi xaar",
    termine: "Jeex na",
    retourAccueil: "← Dellu ci dal bi",
    accederQuestions: "Demal ci laaj yi →",
    autreDepot: "Yónnee beneen repository",
    retourErreur: "Mënuloo jot ci xaalisu liggéey bi.",
  },
} as const;

function SuiviPage() {
  const { i18n } = useTranslation();
  const { submissionId: paramId } = useParams();

  const langueBrute = i18n.resolvedLanguage?.split("-")[0];
  const langue: Langue =
    langueBrute === "en" || langueBrute === "wo" ? langueBrute : "fr";

  const t = traductions[langue];
  const submissionId = paramId || getLastSubmissionId() || "";

  const [submission, setSubmission] =
    useState<SubmissionStateResponse | null>(null);
  const [erreur, setErreur] = useState("");
  const [chargement, setChargement] = useState(Boolean(submissionId));
  const retourErreurRef = useRef<string>(t.retourErreur);
  retourErreurRef.current = t.retourErreur;

  useEffect(() => {
    if (!submissionId) {
      setSubmission(null);
      setErreur("");
      setChargement(false);
      return;
    }

    setLastSubmissionId(submissionId);
    setSubmission(null);
    setErreur("");
    setChargement(true);

    let cancelled = false;
    let timer: number | undefined;
    let retryCount = 0;

    async function poll() {
      try {
        const data = await getSubmission(submissionId);

        if (cancelled) return;

        retryCount = 0;
        setSubmission(data);
        setErreur("");
        setChargement(false);

        if (data.status !== "ready" && data.status !== "failed") {
          timer = window.setTimeout(poll, 1500);
        }
      } catch (err) {
        if (cancelled) return;

        const statusCode =
          typeof (err as { status?: unknown })?.status === "number"
            ? (err as { status: number }).status
            : 0;
        const isTransient = statusCode === 0 || statusCode >= 500;

        setErreur(
          err instanceof Error && err.message
            ? err.message
            : retourErreurRef.current
        );
        setChargement(false);

        if (isTransient && retryCount < 5) {
          retryCount += 1;
          timer = window.setTimeout(poll, 2500);
        }
      }
    }

    void poll();

    return () => {
      cancelled = true;

      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, [submissionId]);

  const status = submission?.status;

  const progressPct =
    status === "ready"
      ? 100
      : status === "analyzing"
        ? 75
        : status === "testing"
          ? 50
          : status === "queued"
            ? 25
            : status === "failed"
              ? 25
              : 0;

  const stepsDoneCount =
    status === "ready"
      ? 4
      : status === "analyzing"
        ? 3
        : status === "testing"
          ? 2
          : status === "queued" || status === "failed"
            ? 1
            : 0;

  const etapes = [
    {
      numero: 1,
      titre: t.soumissionTP,
      description: submission
        ? t.depotRecu(submission.student_name, submission.assignment_id)
        : t.transmissionDepot,
      statut: submission ? "termine" : "en_attente",
    },
    {
      numero: 2,
      titre: t.executionTests,
      description:
        status === "ready" || status === "analyzing"
          ? t.testsTermines(
              submission?.tests_passed ?? 0,
              submission?.tests_total ?? 0
            )
          : status === "failed"
            ? submission?.error || t.echecTests
            : t.clonageTests,
      statut:
        status === "analyzing" || status === "ready"
          ? "termine"
          : status === "failed"
            ? "echec"
            : status === "testing" || status === "queued"
              ? "en_cours"
              : "en_attente",
    },
    {
      numero: 3,
      titre: t.analyseQuestions,
      description:
        status === "ready"
          ? t.questionsGenerees
          : t.analyseStatique,
      statut:
        status === "ready"
          ? "termine"
          : status === "analyzing"
            ? "en_cours"
            : "en_attente",
    },
    {
      numero: 4,
      titre: t.pretEvaluation,
      description:
        status === "ready"
          ? t.accesEvaluation
          : t.accesQuestionsDefi,
      statut: status === "ready" ? "termine" : "en_attente",
    },
  ];

  const titreStatut = chargement
    ? t.chargement
    : erreur && !submission
      ? t.analyseInterrompue
      : status === "ready"
        ? t.analyseTerminee
        : status === "failed"
          ? t.analyseInterrompue
          : status === "analyzing"
            ? t.analyseEnCours
            : status === "testing"
              ? t.testsEnCours
              : t.fileAttente;

  const descriptionStatut = erreur
    ? erreur
    : status === "failed"
      ? submission?.error || t.inaccessible
      : status === "ready"
        ? `${t.testsPublics} : ${submission?.tests_passed ?? 0}/${submission?.tests_total ?? 0}. ${t.passerQuestions}`
        : t.traitementEnCours;

  const badgeStatut =
    erreur && !submission
      ? t.echec
      : status === "ready"
        ? t.pret
        : status === "failed"
          ? t.echec
          : t.enCours;

  return (
    <main className="suivi-page">
      <div className="suivi-conteneur">
        <p className="suivi-etiquette">{t.etiquette}</p>

        <h1>{t.titre}</h1>

        <p className="suivi-introduction">{t.introduction}</p>

        {!submissionId ? (
          <section className="suivi-statut">
            <div className="suivi-statut-icone">
              <Info size={24} strokeWidth={1.8} />
            </div>

            <div>
              <h2>{t.aucuneSoumission}</h2>
              <p>{t.descriptionAucuneSoumission}</p>
            </div>

            <Link to="/#soumission" className="suivi-bouton-principal">
              {t.soumettreTP}
            </Link>
          </section>
        ) : (
          <>
            <section className="suivi-statut">
              <div className="suivi-statut-icone">
                {status === "ready" ? (
                  <CheckCircle2 size={24} strokeWidth={1.8} />
                ) : status === "failed" || (erreur && !submission) ? (
                  <AlertTriangle size={24} strokeWidth={1.8} />
                ) : (
                  <RefreshCw size={24} strokeWidth={1.8} />
                )}
              </div>

              <div>
                <h2>{titreStatut}</h2>
                <p>{descriptionStatut}</p>
              </div>

              <span className="suivi-badge">{badgeStatut}</span>
            </section>

            <AgentGraphLive submissionId={submissionId} />

            <section className="suivi-progression">
              <div className="suivi-progression-titre">
                <h2>{t.progression}</h2>
                <span>{t.etapesSurQuatre(stepsDoneCount)}</span>
              </div>

              <div
                className="suivi-barre"
                role="progressbar"
                aria-label={t.progressionAnalyse}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={progressPct}
              >
                <div
                  className="suivi-barre-remplie"
                  style={{
                    width: `${progressPct}%`,
                    ...(status === "failed"
                      ? { background: "linear-gradient(90deg, #dc2626, #f87171)" }
                      : {}),
                  }}
                />
              </div>
            </section>

            <section className="suivi-etapes">
              <h2>{t.etapesAnalyse}</h2>

              {etapes.map((etape) => (
                <div className="suivi-etape" key={etape.numero}>
                  <div
                    className={`suivi-numero ${etape.statut}`}
                    style={
                      etape.statut === "echec"
                        ? {
                            borderColor: "rgba(239, 68, 68, 0.45)",
                            background: "rgba(239, 68, 68, 0.14)",
                            color: "#f87171",
                          }
                        : undefined
                    }
                    aria-label={
                      etape.statut === "termine"
                        ? t.etapeTerminee
                        : etape.statut === "echec"
                          ? t.echec
                          : etape.statut === "en_cours"
                            ? t.etapeEnCours
                            : t.etapeEnAttente
                    }
                  >
                    {etape.statut === "termine" ? (
                      <Check size={16} strokeWidth={2.5} />
                    ) : etape.statut === "echec" ? (
                      <AlertTriangle size={16} strokeWidth={2.2} />
                    ) : (
                      etape.numero
                    )}
                  </div>

                  <div className="suivi-etape-contenu">
                    <h3>{etape.titre}</h3>
                    <p>{etape.description}</p>
                  </div>

                  <span
                    className={`suivi-etape-badge ${etape.statut}`}
                    style={
                      etape.statut === "echec"
                        ? {
                            borderColor: "rgba(239, 68, 68, 0.4)",
                            background: "rgba(239, 68, 68, 0.14)",
                            color: "#f87171",
                          }
                        : undefined
                    }
                  >
                    {etape.statut === "termine"
                      ? t.termine
                      : etape.statut === "echec"
                        ? t.echec
                        : etape.statut === "en_cours"
                          ? t.enCours
                          : t.etapeEnAttente}
                  </span>
                </div>
              ))}
            </section>

            <div className="suivi-actions">
              <Link to="/" className="suivi-bouton-secondaire">
                {t.retourAccueil}
              </Link>

              {status === "ready" ? (
                <Link
                  to={`/questions/${submissionId}`}
                  className="suivi-bouton-principal"
                >
                  {t.accederQuestions}
                </Link>
              ) : (
                <Link
                  to="/#soumission"
                  className="suivi-bouton-secondaire"
                >
                  {t.autreDepot}
                </Link>
              )}
            </div>
          </>
        )}
      </div>
    </main>
  );
}

export default SuiviPage;
