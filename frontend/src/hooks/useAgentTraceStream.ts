import { useEffect, useState } from "react";
import { getStoredToken } from "../api/client";

export interface AgentTraceNode {
  step_id: string;
  agent_name: string;
  role: string;
  action: string;
  category: "deterministic" | "llm";
  engine_badge: string;
  status: "pending" | "running" | "done" | "warning" | "failed";
  started_at: string;
  duration_ms: number;
  proof_summary: string;
  metadata?: Record<string, unknown>;
}

export interface AgentTraceSnapshot {
  run_id: string;
  mode: string;
  status: string;
  error?: string | null;
  events: AgentTraceNode[];
  summary: {
    total_duration_ms: number;
    deterministic_steps: number;
    llm_steps: number;
    total_steps: number;
    estimated_cost_fcfa: number;
  };
}

const API_BASE =
  (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ||
  "/api";

export function useAgentTraceStream(
  submissionId: string,
  kind: "submission" | "audit" = "submission"
) {
  const [snapshot, setSnapshot] = useState<AgentTraceSnapshot | null>(null);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    setSnapshot(null);
    setConnected(false);
    if (!submissionId) return;
    let cancelled = false;
    let pollTimer: number | undefined;
    const abortCtrl = new AbortController();

    const basePath =
      kind === "audit"
        ? `/audit/${encodeURIComponent(submissionId)}`
        : `/submissions/${encodeURIComponent(submissionId)}`;

    async function fetchSnapshotOnce(): Promise<{
      snapshot: AgentTraceSnapshot | null;
      status: number;
    }> {
      const token = getStoredToken();
      const resp = await fetch(`${API_BASE}${basePath}/trace`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        signal: abortCtrl.signal,
      });
      if (!resp.ok) return { snapshot: null, status: resp.status };
      return {
        snapshot: (await resp.json()) as AgentTraceSnapshot,
        status: resp.status,
      };
    }

    function startFallbackPolling() {
      let attempts = 0;
      const poll = async () => {
        if (cancelled || attempts >= 40) return;
        attempts += 1;
        try {
          const { snapshot: snap, status } = await fetchSnapshotOnce();
          if (cancelled) return;
          if (snap) {
            setSnapshot(snap);
            if (snap.status !== "ready" && snap.status !== "failed") {
              pollTimer = window.setTimeout(poll, 1500);
            }
          } else if (status !== 401 && status !== 403 && status !== 404) {
            // A31 : reprograme le polling sur erreur serveur transitoire (5xx/429)
            pollTimer = window.setTimeout(poll, 1500);
          }
        } catch (err) {
          if (cancelled) return;
          if (err instanceof DOMException && err.name === "AbortError") return;
          pollTimer = window.setTimeout(poll, 1500);
        }
      };
      void poll();
    }

    async function startStreaming() {
      const token = getStoredToken();
      let lastStatus = "";
      try {
        const resp = await fetch(`${API_BASE}${basePath}/stream`, {
          headers: {
            Accept: "text/event-stream",
            ...(token ? { Authorization: `Bearer ${token}` } : {}),
          },
          signal: abortCtrl.signal,
        });
        if (!resp.ok || !resp.body) {
          throw new Error("SSE unavailable");
        }
        if (!cancelled) setConnected(true);
        const reader = resp.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (!cancelled) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const frames = buffer.split(/\r?\n\r?\n/);
          buffer = frames.pop() || "";

          for (const frame of frames) {
            const dataLine = frame
              .split(/\r?\n/)
              .find((l) => l.startsWith("data:"));
            if (!dataLine) continue;
            try {
              const payload = JSON.parse(dataLine.slice(5).trim());
              if (payload && Array.isArray(payload.events)) {
                lastStatus = String(payload.status || "");
                if (!cancelled) setSnapshot(payload as AgentTraceSnapshot);
              }
            } catch {
              // Ignore heartbeat / non-snapshot frame
            }
          }
        }
        if (!cancelled) setConnected(false);
        // B49 : si le flux SSE se termine avant l'etat final (ex. limite 60s), reprend en polling
        if (!cancelled && lastStatus !== "ready" && lastStatus !== "failed") {
          startFallbackPolling();
        }
      } catch {
        if (!cancelled) {
          setConnected(false);
          startFallbackPolling();
        }
      }
    }

    void startStreaming();

    return () => {
      cancelled = true;
      abortCtrl.abort();
      if (pollTimer !== undefined) window.clearTimeout(pollTimer);
    };
  }, [submissionId, kind]);

  return { snapshot, connected };
}
