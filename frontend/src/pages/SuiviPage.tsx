import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertTriangle, Check, CheckCircle2, Info, RefreshCw } from "lucide-react";
import { getLastSubmissionId, getSubmission, setLastSubmissionId } from "../api/client";
import type { SubmissionStateResponse } from "../types/api";
import "./SuiviPage.css";

function SuiviPage() {
  const { submissionId: paramId } = useParams();
  const submissionId = paramId || getLastSubmissionId() || "";

  const [submission, setSubmission] = useState<SubmissionStateResponse | null>(null);
  const [erreur, setErreur] = useState("");
  const [chargement, setChargement] = useState(Boolean(submissionId));

  useEffect(() => {
    if (!submissionId) {
      setChargement(false);
      return;
    }
    setLastSubmissionId(submissionId);

    let cancelled = false;
    let timer: number | undefined;

    async function poll() {
      try {
        const data = await getSubmission(submissionId);
        if (cancelled) return;
        setSubmission(data);
        setErreur("");
        setChargement(false);

        if (data.status !== "ready" && data.status !== "failed") {
          timer = window.setTimeout(poll, 1500);
        }
      } catch (err) {
        if (cancelled) return;
        setErreur(
          err instanceof Error
            ? err.message
            : "Impossible de récupérer l'état de la soumission."
        );
        setChargement(false);
      }
    }

    poll();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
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
              ? 50
              : 0;

  const stepsDoneCount =
    status === "ready"
      ? 4
      : status === "analyzing"
        ? 3
        : status === "testing"
          ? 2
          : status === "queued"
            ? 1
            : 0;

  const etapes = [
    {
      numero: 1,
      titre: "Soumission du TP",
      description: submission
        ? `Dépôt reçu pour ${submission.student_name} (${submission.assignment_id}).`
        : "Transmission de votre dépôt GitHub.",
      statut: submission ? "termine" : "en_attente",
    },
    {
      numero: 2,
      titre: "Exécution des tests en sandbox",
      description:
        status === "ready" || status === "analyzing"
          ? `Tests publics terminés : ${submission?.tests_passed ?? 0} / ${submission?.tests_total ?? 0} réussis.`
          : status === "failed"
            ? submission?.error || "Échec lors de l'exécution des tests."
            : "Clonage du dépôt et exécution isolée des tests publics.",
      statut:
        status === "analyzing" || status === "ready"
          ? "termine"
          : status === "testing" || status === "queued"
            ? "en_cours"
            : "en_attente",
    },
    {
      numero: 3,
      titre: "Analyse AST & Questions de compréhension",
      description:
        status === "ready"
          ? "3 questions ciblées générées à partir de votre code."
          : "Analyse statique AST et calcul des réponses de référence.",
      statut:
        status === "ready"
          ? "termine"
          : status === "analyzing"
            ? "en_cours"
            : "en_attente",
    },
    {
      numero: 4,
      titre: "Prêt pour l'évaluation",
      description:
        status === "ready"
          ? "Vous pouvez maintenant répondre aux questions puis réaliser le défi."
          : "Accès aux questions, au défi pratique et au rapport final.",
      statut: status === "ready" ? "termine" : "en_attente",
    },
  ];

  return (
    <main className="suivi-page">
      <div className="suivi-conteneur">
        <p className="suivi-etiquette">CODECHECK</p>

        <h1>Suivi de l'analyse</h1>

        <p className="suivi-introduction">
          Consultez en temps réel les étapes de traitement de votre travail de programmation.
        </p>

        {!submissionId ? (
          <section className="suivi-statut">
            <div className="suivi-statut-icone">
              <Info size={24} strokeWidth={1.8} />
            </div>
            <div>
              <h2>Aucune soumission sélectionnée</h2>
              <p>
                Soumettez d'abord votre dépôt GitHub depuis la page d'accueil pour suivre son analyse.
              </p>
            </div>
            <Link to="/#soumission" className="suivi-bouton-principal">
              Soumettre un TP
            </Link>
          </section>
        ) : (
          <>
            <section className="suivi-statut">
              <div className="suivi-statut-icone">
                {status === "ready" ? (
                  <CheckCircle2 size={24} strokeWidth={1.8} />
                ) : status === "failed" ? (
                  <AlertTriangle size={24} strokeWidth={1.8} />
                ) : (
                  <RefreshCw size={24} strokeWidth={1.8} />
                )}
              </div>

              <div>
                <h2>
                  {chargement
                    ? "Chargement..."
                    : status === "ready"
                      ? "Analyse terminée — Prêt !"
                      : status === "failed"
                        ? "Analyse interrompue"
                        : status === "analyzing"
                          ? "Analyse AST et préparation des questions..."
                          : status === "testing"
                            ? "Exécution des tests en cours..."
                            : "Soumission en file d'attente..."}
                </h2>
                <p>
                  {erreur
                    ? erreur
                    : status === "failed"
                      ? submission?.error ||
                        "Le dépôt est inaccessible ou le code n'a pas pu être exécuté."
                      : status === "ready"
                        ? `Tests publics : ${submission?.tests_passed}/${submission?.tests_total}. Passez aux questions de compréhension.`
                        : "Votre travail est en cours de traitement. Cette page se met à jour automatiquement."}
                </p>
              </div>

              <span className="suivi-badge">
                {status === "ready"
                  ? "Prêt"
                  : status === "failed"
                    ? "Échec"
                    : "En cours"}
              </span>
            </section>

            <section className="suivi-progression">
              <div className="suivi-progression-titre">
                <h2>Progression</h2>
                <span>{stepsDoneCount} étapes sur 4</span>
              </div>

              <div
                className="suivi-barre"
                role="progressbar"
                aria-label="Progression de l'analyse"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={progressPct}
              >
                <div
                  className="suivi-barre-remplie"
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            </section>

            <section className="suivi-etapes">
              <h2>Étapes de l'analyse</h2>

              {etapes.map((etape) => (
                <div className="suivi-etape" key={etape.numero}>
                  <div
                    className={`suivi-numero ${etape.statut}`}
                    aria-label={
                      etape.statut === "termine"
                        ? "Étape terminée"
                        : etape.statut === "en_cours"
                          ? "Étape en cours"
                          : "Étape en attente"
                    }
                  >
                    {etape.statut === "termine" ? (
                      <Check size={16} strokeWidth={2.5} />
                    ) : (
                      etape.numero
                    )}
                  </div>

                  <div className="suivi-etape-contenu">
                    <h3>{etape.titre}</h3>
                    <p>{etape.description}</p>
                  </div>

                  <span className={`suivi-etape-badge ${etape.statut}`}>
                    {etape.statut === "termine"
                      ? "Terminé"
                      : etape.statut === "en_cours"
                        ? "En cours"
                        : "En attente"}
                  </span>
                </div>
              ))}
            </section>

            <div className="suivi-actions">
              <Link to="/" className="suivi-bouton-secondaire">
                ← Retour à l'accueil
              </Link>

              {status === "ready" ? (
                <Link
                  to={`/questions/${submissionId}`}
                  className="suivi-bouton-principal"
                >
                  Accéder aux questions →
                </Link>
              ) : (
                <Link
                  to="/#soumission"
                  className="suivi-bouton-secondaire"
                >
                  Soumettre un autre dépôt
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
