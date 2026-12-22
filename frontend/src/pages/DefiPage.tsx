import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Clock } from "lucide-react";
import {
  getChallenge,
  getLastSubmissionId,
  setLastSubmissionId,
  submitChallenge,
} from "../api/client";
import type { ChallengeResponse, ChallengeResult } from "../types/api";
import "./DefiPage.css";

function formatTimer(totalSeconds: number): string {
  const safe = Math.max(0, totalSeconds);
  const minutes = Math.floor(safe / 60);
  const seconds = safe % 60;
  return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
}

function DefiPage() {
  const { submissionId: paramId } = useParams();
  const submissionId = paramId || getLastSubmissionId() || "";

  const [challenge, setChallenge] = useState<ChallengeResponse | null>(null);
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
    setLastSubmissionId(submissionId);
    setChargement(true);
    setErreur("");

    getChallenge(submissionId)
      .then((data) => {
        setChallenge(data);
        setCode(data.starter_code || "");
        setRemainingSeconds(
          typeof data.remaining_seconds === "number"
            ? data.remaining_seconds
            : data.time_limit_seconds ?? 600
        );
      })
      .catch((err) => {
        setErreur(
          err instanceof Error
            ? err.message
            : "Impossible de charger le défi pour cette soumission."
        );
      })
      .finally(() => setChargement(false));
  }, [submissionId]);

  // Compte a rebours local synchronise avec remaining_seconds du serveur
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

  async function verifierCode() {
    if (!submissionId || timeExpired) return;
    if (code.trim() === "") {
      setErreur("Veuillez écrire du code avant de vérifier.");
      return;
    }

    setErreur("");
    setVerification(true);
    try {
      const res = await submitChallenge(submissionId, code);
      setResultat(res);
    } catch (err) {
      setErreur(
        err instanceof Error
          ? err.message
          : "Erreur lors de l'exécution des tests du défi."
      );
    } finally {
      setVerification(false);
    }
  }

  function reinitialiserCode() {
    if (timeExpired) return;
    setCode(challenge?.starter_code || "");
    setResultat(null);
    setErreur("");
  }

  const timerStyle =
    remainingSeconds !== null && remainingSeconds <= 60
      ? { background: "#fee2e2", color: "#b91c1c" }
      : remainingSeconds !== null && remainingSeconds <= 180
        ? { background: "#fef3c7", color: "#92400e" }
        : { background: "#eef2ff", color: "#3730a3" };

  return (
    <main className="defi-page">
      <div className="defi-conteneur">
        <p className="defi-etiquette">CODECHECK · DÉFI DE MODIFICATION</p>

        <h1>Défi de programmation</h1>

        <p className="defi-introduction">
          Adaptez votre propre code dans le temps imparti pour répondre à cette
          nouvelle consigne. Des tests cachés vérifient automatiquement votre
          modification.
        </p>

        {!submissionId ? (
          <section className="defi-carte">
            <h2>Aucune soumission active</h2>
            <p>
              Soumettez d'abord un dépôt GitHub afin d'accéder à votre défi personnalisé.
            </p>
            <Link to="/#soumission">Soumettre un TP →</Link>
          </section>
        ) : chargement ? (
          <section className="defi-carte">
            <h2>Chargement du défi...</h2>
          </section>
        ) : (
          <>
            <section className="defi-carte">
              <div className="defi-carte-entete">
                <span className="defi-badge">Défi pratique</span>
                <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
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
                        ? "Temps écoulé (00:00)"
                        : `Temps restant : ${formatTimer(remainingSeconds)}`}
                    </span>
                  )}
                  <span className="defi-difficulte">
                    {challenge?.target_file || "stats.py"}
                  </span>
                </div>
              </div>

              <h2>Modification demandée sur votre code</h2>

              <p>
                {challenge?.prompt ||
                  "Modifiez votre code selon les consignes du TP."}
              </p>

              <p className="defi-conseil">
                Conseil : modifiez directement votre fichier{" "}
                <code>{challenge?.target_file || "stats.py"}</code> ci-dessous
                avant la fin du chronomètre, puis cliquez sur « Vérifier mon code ».
              </p>
            </section>

            <section className="defi-editeur">
              <div className="defi-editeur-entete">
                <div>
                  <span className="defi-point defi-point-rouge" />
                  <span className="defi-point defi-point-jaune" />
                  <span className="defi-point defi-point-vert" />
                </div>
                <span>{challenge?.target_file || "stats.py"}</span>
                <span>Python</span>
              </div>

              <label htmlFor="code-solution">Votre solution</label>

              <textarea
                id="code-solution"
                className="defi-zone-code"
                value={code}
                onChange={(e) => {
                  if (timeExpired) return;
                  setCode(e.target.value);
                  setErreur("");
                }}
                disabled={timeExpired}
                spellCheck={false}
                autoCapitalize="off"
                autoComplete="off"
                autoCorrect="off"
                aria-label="Éditeur de code Python"
              />

              <div className="defi-actions">
                <button
                  type="button"
                  className="defi-bouton-secondaire"
                  onClick={reinitialiserCode}
                  disabled={verification || timeExpired}
                >
                  Réinitialiser
                </button>

                <button
                  type="button"
                  className="defi-bouton-principal"
                  onClick={verifierCode}
                  disabled={verification || timeExpired}
                >
                  {timeExpired
                    ? "Temps écoulé"
                    : verification
                      ? "Exécution des tests..."
                      : "Vérifier mon code →"}
                </button>
              </div>

              {timeExpired && (
                <div className="defi-resultat" role="alert">
                  <h3>Temps imparti écoulé</h3>
                  <p style={{ color: "#b91c1c" }}>
                    La limite de temps pour ce défi est atteinte. Vous pouvez
                    maintenant consulter votre rapport final.
                  </p>
                </div>
              )}

              {erreur && (
                <div className="defi-resultat" role="alert">
                  <h3>Erreur</h3>
                  <p style={{ color: "#b91c1c" }}>{erreur}</p>
                </div>
              )}

              {resultat && (
                <div className="defi-resultat" role="status">
                  <h3>
                    {resultat.passed
                      ? "Défi réussi !"
                      : "Défi partiellement ou non validé"}
                  </h3>
                  <p>
                    Tests cachés validés :{" "}
                    <strong>
                      {resultat.tests_passed} / {resultat.tests_total}
                    </strong>
                    .
                  </p>
                </div>
              )}
            </section>

            <div className="defi-navigation">
              <Link to={`/questions/${submissionId}`}>
                ← Questions de compréhension
              </Link>
              <Link to={`/rapport/${submissionId}`}>
                Consulter le rapport →
              </Link>
            </div>
          </>
        )}

        <Link to="/" className="defi-retour">
          ← Retour à l'accueil
        </Link>
      </div>
    </main>
  );
}

export default DefiPage;
