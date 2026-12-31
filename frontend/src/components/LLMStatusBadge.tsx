import { useEffect, useState } from "react";
import { Cpu, Wifi, WifiOff } from "lucide-react";
import { getLlmHealth, setLlmMode, type LLMHealthResponse } from "../api/client";

export default function LLMStatusBadge() {
  const [health, setHealth] = useState<LLMHealthResponse | null>(null);
  const [switching, setSwitching] = useState(false);
  const [switchError, setSwitchError] = useState("");

  useEffect(() => {
    let active = true;
    getLlmHealth()
      .then((data) => {
        if (active) setHealth(data);
      })
      .catch(() => {
        // Ignore si serveur indisponible
      });
    return () => {
      active = false;
    };
  }, []);

  if (!health) return null;

  const isOffline = health.mode === "offline";

  async function toggleOfflineMode() {
    if (switching) return;
    setSwitching(true);
    setSwitchError("");
    try {
      const next = isOffline ? "auto" : "offline";
      const res = await setLlmMode(next);
      setHealth(res.health);
    } catch (err) {
      setSwitchError(
        err instanceof Error ? err.message : "Changement de mode LLM refusé."
      );
    } finally {
      setSwitching(false);
    }
  }

  return (
    <div
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: "8px",
        padding: "6px 10px",
        borderRadius: "9px",
        border: `1px solid ${isOffline ? "#f59e0b" : "var(--bordure)"}`,
        background: isOffline ? "rgba(245, 158, 11, 0.14)" : "var(--fond-secondaire)",
        fontSize: "12.5px",
      }}
    >
      <Cpu size={14} style={{ color: isOffline ? "#fbbf24" : "var(--bleu-clair)" }} />
      <span>
        LLM : <strong>{health.active_provider}</strong> ({isOffline ? "Hors-ligne" : "Auto"})
      </span>
      <button
        type="button"
        onClick={toggleOfflineMode}
        disabled={switching}
        title="Basculer entre Multi-LLM cloud + failover et Mode Salle d'Examen 100 % Hors-Ligne (Ollama)"
        style={{
          padding: "4px 8px",
          borderRadius: "6px",
          border: "1px solid var(--bordure)",
          background: isOffline ? "#d97706" : "var(--fond)",
          color: isOffline ? "#fff" : "var(--texte)",
          fontSize: "12px",
          fontWeight: 600,
          cursor: "pointer",
          display: "inline-flex",
          alignItems: "center",
          gap: "4px",
        }}
      >
        {isOffline ? (
          <>
            <WifiOff size={12} /> Mode Hors-Ligne (Ollama)
          </>
        ) : (
          <>
            <Wifi size={12} /> Passer Hors-Ligne
          </>
        )}
      </button>
      {switchError && (
        <span style={{ color: "#f87171", fontSize: "11.5px", fontWeight: 600 }}>
          {switchError}
        </span>
      )}
    </div>
  );
}
