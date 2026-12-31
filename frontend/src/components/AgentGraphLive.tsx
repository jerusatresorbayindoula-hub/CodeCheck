import { useState } from "react";
import { Activity, CheckCircle2, Cpu, ShieldCheck, XCircle } from "lucide-react";
import {
  useAgentTraceStream,
  type AgentTraceNode,
} from "../hooks/useAgentTraceStream";
import "./AgentGraphLive.css";

interface AgentGraphLiveProps {
  submissionId: string;
  kind?: "submission" | "audit";
  replayMode?: boolean;
}

export default function AgentGraphLive({
  submissionId,
  kind = "submission",
  replayMode = false,
}: AgentGraphLiveProps) {
  const { snapshot, connected } = useAgentTraceStream(submissionId, kind);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  if (!snapshot || snapshot.events.length === 0) return null;

  const selectedNode: AgentTraceNode | null =
    snapshot.events.find((e) => e.step_id === selectedId) ||
    snapshot.events[snapshot.events.length - 1] ||
    null;

  const isRunning =
    snapshot.status !== "ready" && snapshot.status !== "failed";

  return (
    <section className="ag-wrap" aria-label="Graphe Multi-Agent en temps réel">
      <div className="ag-header">
        <h2>
          <Activity size={17} style={{ color: "var(--bleu-clair)" }} />
          {replayMode
            ? "Replay de la trace Multi-Agent"
            : "Graphe Multi-Agent en temps réel"}
        </h2>
        <span
          className={`ag-live-pill ${
            snapshot.status === "failed"
              ? "failed"
              : isRunning
                ? "running"
                : ""
          }`}
        >
          {snapshot.status === "failed"
            ? "Exécution interrompue"
            : isRunning
              ? connected
                ? "SSE Live en cours..."
                : "Analyse en cours..."
              : replayMode
                ? "Trace archivée"
                : "Pipeline vérifié"}
        </span>
      </div>

      <div className="ag-flow">
        {snapshot.events.map((node, idx) => (
          <div className="ag-step-wrap" key={node.step_id}>
            <button
              type="button"
              className={`ag-node status-${node.status} ${
                selectedNode?.step_id === node.step_id ? "selected" : ""
              }`}
              onClick={() => setSelectedId(node.step_id)}
            >
              <div className="ag-node-top">
                <span className="ag-node-name">{node.agent_name}</span>
                <span className="ag-latency">
                  {node.status === "done" && (
                    <CheckCircle2
                      size={12}
                      style={{ color: "#4ade80", marginRight: "4px", verticalAlign: "-1px" }}
                    />
                  )}
                  {node.status === "failed" && (
                    <XCircle
                      size={12}
                      style={{ color: "#f87171", marginRight: "4px", verticalAlign: "-1px" }}
                    />
                  )}
                  {node.duration_ms} ms
                </span>
              </div>

              <span
                className={`ag-badge ${
                  node.category === "deterministic" ? "det" : "llm"
                }`}
              >
                {node.category === "deterministic" ? (
                  <ShieldCheck size={11} />
                ) : (
                  <Cpu size={11} />
                )}
                {node.engine_badge}
              </span>

              <p className="ag-proof-preview">
                {node.proof_summary || node.role}
              </p>
            </button>

            {idx < snapshot.events.length - 1 && (
              <span className="ag-arrow" aria-hidden="true">
                →
              </span>
            )}
          </div>
        ))}
      </div>

      {selectedNode && (
        <div className="ag-drawer">
          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "8px", marginBottom: "6px" }}>
            <strong>
              Preuve produite — {selectedNode.agent_name} ({selectedNode.action})
            </strong>
            <span style={{ fontSize: "12px", color: "var(--texte-secondaire)" }}>
              Latence : <code>{selectedNode.duration_ms} ms</code> ·{" "}
              {selectedNode.engine_badge}
            </span>
          </div>
          <p style={{ margin: 0, color: "var(--texte-secondaire)" }}>
            {selectedNode.proof_summary}
          </p>
        </div>
      )}

      <div className="ag-footer">
        <span>
          Temps total pipeline :{" "}
          <strong>{(snapshot.summary.total_duration_ms / 1000).toFixed(2)} s</strong>
        </span>
        <span>
          Part déterministe (0 LLM) :{" "}
          <strong>
            {snapshot.summary.deterministic_steps} / {snapshot.summary.total_steps}{" "}
            étapes
          </strong>
        </span>
        <span>
          Coût estimé :{" "}
          <strong>
            {snapshot.summary.estimated_cost_fcfa === 0
              ? "0 FCFA (Local / Déterministe)"
              : `~${snapshot.summary.estimated_cost_fcfa} FCFA`}
          </strong>
        </span>
      </div>
    </section>
  );
}
