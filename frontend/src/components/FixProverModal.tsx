import { useState } from "react";
import { CheckCircle2, Loader2, ShieldCheck, Wrench, X } from "lucide-react";
import { proveSubmissionFix, type SubmissionFixProofItem } from "../api/client";

interface FixProverModalProps {
  submissionId: string;
  editableFiles: Record<string, string>;
  officialScore: number | null;
  onClose: () => void;
  onProved: (proof: SubmissionFixProofItem) => void;
}

export default function FixProverModal({
  submissionId,
  editableFiles,
  officialScore,
  onClose,
  onProved,
}: FixProverModalProps) {
  const fileNames = Object.keys(editableFiles);
  const [selectedFile, setSelectedFile] = useState(fileNames[0] || "stats.py");
  const [drafts, setDrafts] = useState<Record<string, string>>(() => ({
    ...editableFiles,
  }));
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<SubmissionFixProofItem | null>(null);

  const currentCode = drafts[selectedFile] ?? "";

  async function handleRunProof() {
    if (running) return;
    setError("");
    setRunning(true);
    try {
      // B51 : envoie TOUS les fichiers modifies (ou le fichier courant si aucune difference)
      const modifiedFiles: Record<string, string> = {};
      for (const [path, content] of Object.entries(drafts)) {
        if (content !== (editableFiles[path] ?? "")) {
          modifiedFiles[path] = content;
        }
      }
      const payload =
        Object.keys(modifiedFiles).length > 0
          ? modifiedFiles
          : { [selectedFile]: currentCode };
      const res = await proveSubmissionFix(submissionId, payload);
      setResult(res);
      onProved(res);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Impossible de tester le correctif."
      );
    } finally {
      setRunning(false);
    }
  }

  return (
    <div
      style={{
        position: "fixed",
        inset: 0,
        background: "rgba(2, 6, 23, 0.78)",
        zIndex: 1000,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "16px",
      }}
    >
      <div
        style={{
          width: "100%",
          maxWidth: "880px",
          maxHeight: "90vh",
          overflowY: "auto",
          background: "var(--fond-secondaire)",
          border: "1px solid var(--bordure)",
          borderRadius: "14px",
          padding: "22px",
        }}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: "12px",
          }}
        >
          <h2 style={{ margin: 0, display: "inline-flex", alignItems: "center", gap: "8px", fontSize: "1.15rem" }}>
            <Wrench size={18} style={{ color: "var(--bleu-clair)" }} />
            Prouver un correctif en sandbox isolée
          </h2>
          <button
            type="button"
            onClick={onClose}
            style={{
              border: "none",
              background: "transparent",
              color: "var(--texte-secondaire)",
              cursor: "pointer",
            }}
            aria-label="Fermer"
          >
            <X size={20} />
          </button>
        </div>

        <p style={{ margin: "0 0 12px", fontSize: "13.5px", color: "var(--texte-secondaire)" }}>
          <ShieldCheck size={14} style={{ verticalAlign: "-2px", marginRight: "5px", color: "#4ade80" }} />
          Exécution sur <strong>copie isolée</strong> uniquement : la note officielle figée
          {officialScore !== null ? ` (${officialScore}/100)` : ""} ne sera jamais modifiée.
        </p>

        {fileNames.length > 1 && (
          <div style={{ marginBottom: "10px" }}>
            <select
              value={selectedFile}
              onChange={(e) => setSelectedFile(e.target.value)}
              style={{
                padding: "8px 12px",
                borderRadius: "8px",
                border: "1px solid var(--bordure)",
                background: "var(--fond)",
                color: "var(--texte)",
              }}
            >
              {fileNames.map((f) => (
                <option key={f} value={f}>
                  {f}
                </option>
              ))}
            </select>
          </div>
        )}

        <textarea
          value={currentCode}
          onChange={(e) =>
            setDrafts((prev) => ({ ...prev, [selectedFile]: e.target.value }))
          }
          spellCheck={false}
          style={{
            width: "100%",
            minHeight: "240px",
            padding: "12px",
            borderRadius: "10px",
            border: "1px solid var(--bordure)",
            background: "#0b1120",
            color: "#e2e8f0",
            fontFamily: "Consolas, monospace",
            fontSize: "13px",
            lineHeight: 1.5,
          }}
        />

        {error && (
          <p style={{ color: "#f87171", fontWeight: 600, marginTop: "10px" }}>
            {error}
          </p>
        )}

        <div style={{ marginTop: "14px", display: "flex", gap: "10px", justifyContent: "flex-end" }}>
          <button
            type="button"
            onClick={onClose}
            style={{
              padding: "9px 14px",
              borderRadius: "8px",
              border: "1px solid var(--bordure)",
              background: "var(--fond)",
              color: "var(--texte)",
              cursor: "pointer",
            }}
          >
            Fermer
          </button>
          <button
            type="button"
            onClick={handleRunProof}
            disabled={running}
            style={{
              padding: "9px 16px",
              borderRadius: "8px",
              border: "none",
              background: "var(--bleu)",
              color: "#fff",
              fontWeight: 700,
              cursor: "pointer",
              display: "inline-flex",
              alignItems: "center",
              gap: "7px",
            }}
          >
            {running ? (
              <>
                <Loader2 size={15} /> Exécution en sandbox...
              </>
            ) : (
              <>
                <Wrench size={15} /> Tester mon correctif en sandbox
              </>
            )}
          </button>
        </div>

        {result && (
          <div
            style={{
              marginTop: "16px",
              padding: "14px",
              borderRadius: "10px",
              border: `1px solid ${result.is_proven_green ? "#4ade80" : "#fb923c"}`,
              background: "var(--fond)",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "8px" }}>
              <CheckCircle2
                size={18}
                style={{ color: result.is_proven_green ? "#4ade80" : "#fb923c" }}
              />
              <strong>
                {result.is_proven_green
                  ? "Correctif prouvé au vert en sandbox isolée !"
                  : "Correctif testé sur copie isolée"}
              </strong>
              <span style={{ fontSize: "13px", color: "var(--texte-secondaire)" }}>
                ({result.before.passed}/{result.before.total} → {result.after.passed}/
                {result.after.total} · {result.execution_ms} ms)
              </span>
            </div>
            {result.unified_diff && (
              <pre
                style={{
                  margin: 0,
                  padding: "10px",
                  borderRadius: "8px",
                  background: "#0b1120",
                  color: "#e2e8f0",
                  fontSize: "12px",
                  overflowX: "auto",
                }}
              >
                {result.unified_diff}
              </pre>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
