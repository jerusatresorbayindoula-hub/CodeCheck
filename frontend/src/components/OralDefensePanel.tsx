import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Check, Loader2, Mic, MicOff, Send, Volume2 } from "lucide-react";
import {
  startOralDefense,
  submitOralAnswer,
  type OralDefenseState,
} from "../api/client";

interface OralDefensePanelProps {
  submissionId: string;
  language: "fr" | "en" | "wo";
  gradedComplete?: boolean;
  onReturnToGraded?: () => void;
}

interface SpeechRecognitionInstance {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((event: { error?: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

export default function OralDefensePanel({
  submissionId,
  language,
  gradedComplete = false,
  onReturnToGraded,
}: OralDefensePanelProps) {
  const [state, setState] = useState<OralDefenseState | null>(null);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [transcript, setTranscript] = useState("");
  const [inputMode, setInputMode] = useState<"voice" | "text">("text");
  const [recording, setRecording] = useState(false);
  const [error, setError] = useState("");
  const [autoSpeak, setAutoSpeak] = useState(true);

  const recRef = useRef<SpeechRecognitionInstance | null>(null);
  const startedAtRef = useRef<number>(Date.now());
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  function speakText(text: string) {
    if (!mountedRef.current) return;
    if (typeof window === "undefined" || !("speechSynthesis" in window) || !text) {
      return;
    }
    try {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(text);
      utter.lang = language === "en" ? "en-US" : "fr-FR";
      utter.rate = 1.0;
      window.speechSynthesis.speak(utter);
    } catch {
      // Ignore TTS errors on unsupported browsers
    }
  }

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");

    startOralDefense(submissionId, language)
      .then((data) => {
        if (cancelled) return;
        setState(data);
        startedAtRef.current = Date.now();
        if (autoSpeak && data.current_question?.prompt) {
          speakText(data.current_question.prompt);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err instanceof Error
              ? err.message
              : "Impossible de démarrer la soutenance orale."
          );
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      recRef.current?.stop();
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, [submissionId, language]);

  function toggleRecording() {
    if (recording) {
      recRef.current?.stop();
      setRecording(false);
      return;
    }

    const win = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionInstance;
      webkitSpeechRecognition?: new () => SpeechRecognitionInstance;
    };
    const SpeechRec = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!SpeechRec) {
      setError(
        "Reconnaissance vocale non supportée sur ce navigateur — vous pouvez saisir votre réponse orale ci-dessous."
      );
      return;
    }

    setError("");
    const rec = new SpeechRec();
    rec.lang = language === "en" ? "en-US" : "fr-FR";
    rec.interimResults = true;
    rec.continuous = true;
    rec.onresult = (event) => {
      let full = "";
      for (let i = 0; i < event.results.length; i += 1) {
        full += event.results[i][0]?.transcript || "";
      }
      setTranscript(full.trim().slice(0, 4000));
      setInputMode("voice");
    };
    rec.onerror = (event) => {
      setRecording(false);
      const code = event?.error || "";
      if (code === "not-allowed" || code === "service-not-allowed") {
        setError("Accès au microphone refusé. Autorisez le micro ou répondez au clavier.");
      } else if (code === "audio-capture") {
        setError("Aucun microphone détecté sur cet appareil.");
      } else if (code === "no-speech") {
        setError("Aucune parole détectée. Réessayez ou tapez votre réponse ci-dessous.");
      } else if (code && code !== "aborted") {
        setError("Erreur de reconnaissance vocale. Vous pouvez saisir votre réponse au clavier.");
      }
    };
    rec.onend = () => {
      setRecording(false);
    };
    recRef.current = rec;
    try {
      rec.start();
      setRecording(true);
      startedAtRef.current = Date.now();
    } catch {
      recRef.current = null;
      setRecording(false);
      setError("Impossible de démarrer le microphone. Saisissez votre réponse au clavier.");
    }
  }

  async function handleSubmit() {
    if (!transcript.trim() || sending) return;
    if (recording) {
      recRef.current?.stop();
      setRecording(false);
    }
    setError("");
    setSending(true);
    // B31 : borne la duree entre 1 et 600 secondes (contrat API le=600)
    const durationSec = Math.min(
      600,
      Math.max(1, Math.round((Date.now() - startedAtRef.current) / 1000))
    );

    try {
      const updated = await submitOralAnswer(
        submissionId,
        transcript.trim().slice(0, 4000),
        inputMode,
        durationSec
      );
      if (!mountedRef.current) return;
      setState(updated);
      setTranscript("");
      setInputMode("text");
      startedAtRef.current = Date.now();

      if (autoSpeak && updated.current_question?.prompt) {
        speakText(updated.current_question.prompt);
      }
    } catch (err) {
      if (!mountedRef.current) return;
      setError(
        err instanceof Error
          ? err.message
          : "Erreur lors de l'envoi de votre réponse orale."
      );
    } finally {
      if (mountedRef.current) setSending(false);
    }
  }

  if (loading) {
    return (
      <section className="questions-carte">
        <p style={{ display: "flex", alignItems: "center", gap: "8px" }}>
          <Loader2 size={16} /> Préparation de votre soutenance orale vocale...
        </p>
      </section>
    );
  }

  if (!state) {
    return (
      <section className="questions-carte">
        <p style={{ color: "#f87171" }}>
          {error || "Soutenance orale indisponible."}
        </p>
      </section>
    );
  }

  return (
    <section className="questions-carte">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: "10px",
          marginBottom: "14px",
        }}
      >
        <div>
          <span className="questions-badge">
            Soutenance Orale Vocale (AI Viva Voce)
          </span>
          <h2 style={{ margin: "8px 0 4px" }}>
            {state.status === "completed"
              ? "Soutenance orale terminée"
              : `Question orale ${Math.min(state.current_index + 1, state.total_questions)} / ${state.total_questions}`}
          </h2>
        </div>

        <label
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: "6px",
            fontSize: "13px",
            cursor: "pointer",
          }}
        >
          <input
            type="checkbox"
            checked={autoSpeak}
            onChange={(e) => setAutoSpeak(e.target.checked)}
          />
          Lecture vocale automatique
        </label>
      </div>

      {state.status === "completed" ? (
        <div>
          <p style={{ color: "#4ade80", fontWeight: 600 }}>
            <Check size={15} style={{ verticalAlign: "-2px", marginRight: "6px" }} />
            {state.summary_fr}
          </p>

          <div style={{ marginTop: "14px", display: "flex", flexDirection: "column", gap: "10px" }}>
            {state.transcript.map((turn, idx) => (
              <div
                key={idx}
                style={{
                  padding: "12px 14px",
                  borderRadius: "10px",
                  border: "1px solid var(--bordure)",
                  background: "var(--fond-secondaire)",
                }}
              >
                <div style={{ fontSize: "12.5px", color: "var(--bleu-clair)", fontWeight: 600 }}>
                  Q{turn.question_index} · {turn.file}:{turn.lineno} ({turn.function}) ·{" "}
                  {turn.input_mode === "voice" ? "Micro" : "Texte"}
                </div>
                <p style={{ margin: "6px 0", fontWeight: 600 }}>{turn.question}</p>
                <p style={{ margin: 0, color: "var(--texte-secondaire)" }}>
                  « {turn.student_transcript} »
                </p>
              </div>
            ))}
          </div>

          <div style={{ marginTop: "18px", display: "flex", flexDirection: "column", gap: "10px" }}>
            {!gradedComplete && onReturnToGraded && (
              <div
                style={{
                  padding: "12px 14px",
                  borderRadius: "10px",
                  border: "1px solid rgba(59, 130, 246, 0.4)",
                  background: "rgba(59, 130, 246, 0.12)",
                  fontSize: "13.5px",
                }}
              >
                <p style={{ margin: "0 0 10px" }}>
                  Votre soutenance orale est enregistrée pour l'enseignant. Pour valider votre note de compréhension (30 pts) et finaliser l'évaluation, complétez également les questions notées (Examinateur ou QCM).
                </p>
                <button
                  type="button"
                  className="questions-bouton-principal"
                  style={{ border: "none", cursor: "pointer" }}
                  onClick={onReturnToGraded}
                >
                  Compléter l'entretien noté (30 pts) →
                </button>
              </div>
            )}
            <div>
              <Link
                to={`/defi/${submissionId}`}
                className={
                  !gradedComplete && onReturnToGraded
                    ? "questions-lien-defi"
                    : "questions-bouton-principal"
                }
              >
                Passer au défi pratique / Injection de Bug →
              </Link>
            </div>
          </div>
        </div>
      ) : (
        state.current_question && (
          <div>
            {state.awaiting_followup && (
              <div
                style={{
                  padding: "10px 14px",
                  borderRadius: "8px",
                  background: "rgba(249, 115, 22, 0.16)",
                  border: "1px solid rgba(249, 115, 22, 0.5)",
                  color: "#fdba74",
                  marginBottom: "12px",
                  fontSize: "13.5px",
                  fontWeight: 600,
                }}
              >
                Relance adaptative de l'examinateur : précisez votre explication sur votre code.
              </div>
            )}

            <div
              style={{
                padding: "16px",
                borderRadius: "10px",
                border: "1px solid var(--bordure)",
                background: "var(--fond-secondaire)",
                marginBottom: "14px",
              }}
            >
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: "10px",
                  marginBottom: "8px",
                  flexWrap: "wrap",
                }}
              >
                <code style={{ fontSize: "13px", color: "var(--bleu-clair)" }}>
                  {state.current_question.file} · {state.current_question.function}() · ligne{" "}
                  {state.current_question.lineno}
                </code>
                <button
                  type="button"
                  onClick={() => speakText(state.current_question?.prompt || "")}
                  style={{
                    padding: "6px 10px",
                    borderRadius: "7px",
                    border: "1px solid var(--bordure)",
                    background: "var(--fond)",
                    color: "var(--texte)",
                    fontSize: "12.5px",
                    cursor: "pointer",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: "5px",
                  }}
                >
                  <Volume2 size={14} /> Écouter la question
                </button>
              </div>
              <p style={{ margin: 0, fontSize: "15.5px", lineHeight: 1.55 }}>
                {state.current_question.prompt}
              </p>
            </div>

            <div style={{ display: "flex", gap: "10px", marginBottom: "10px", flexWrap: "wrap" }}>
              <button
                type="button"
                onClick={toggleRecording}
                style={{
                  padding: "10px 16px",
                  borderRadius: "9px",
                  border: recording ? "1px solid #ef4444" : "1px solid var(--bleu)",
                  background: recording
                    ? "rgba(239, 68, 68, 0.2)"
                    : "rgba(38, 132, 255, 0.16)",
                  color: recording ? "#fca5a5" : "var(--bleu-clair)",
                  fontWeight: 700,
                  cursor: "pointer",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "7px",
                }}
              >
                {recording ? (
                  <>
                    <MicOff size={16} /> Arrêter le micro
                  </>
                ) : (
                  <>
                    <Mic size={16} /> Répondre au micro
                  </>
                )}
              </button>
              {recording && (
                <span style={{ alignSelf: "center", fontSize: "13px", color: "#f87171", fontWeight: 600 }}>
                  Enregistrement vocal en cours... parlez clairement.
                </span>
              )}
            </div>

            <textarea
              value={transcript}
              maxLength={4000}
              onChange={(e) => {
                setTranscript(e.target.value.slice(0, 4000));
                if (!recording) setInputMode("text");
              }}
              placeholder="Votre réponse vocale s'affiche ici en direct (vous pouvez aussi la compléter au clavier)..."
              rows={4}
              style={{
                width: "100%",
                padding: "12px",
                borderRadius: "10px",
                border: "1px solid var(--bordure)",
                background: "var(--fond)",
                color: "var(--texte)",
                fontSize: "14px",
                lineHeight: 1.5,
              }}
            />

            {error && (
              <p style={{ color: "#f87171", fontSize: "13.5px", marginTop: "8px" }}>
                {error}
              </p>
            )}

            <div style={{ marginTop: "12px", display: "flex", justifyContent: "flex-end" }}>
              <button
                type="button"
                className="questions-bouton-principal"
                onClick={handleSubmit}
                disabled={sending || !transcript.trim()}
                style={{ display: "inline-flex", alignItems: "center", gap: "7px" }}
              >
                {sending ? (
                  <>
                    <Loader2 size={15} /> Envoi...
                  </>
                ) : (
                  <>
                    <Send size={15} /> Valider ma réponse orale
                  </>
                )}
              </button>
            </div>
          </div>
        )
      )}
    </section>
  );
}
