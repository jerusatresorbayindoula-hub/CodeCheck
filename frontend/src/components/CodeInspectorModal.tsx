import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  Check,
  Copy,
  ExternalLink,
  FileCode2,
  GitCompare,
  Loader2,
  X,
} from "lucide-react";
import { getSubmissionFiles } from "../api/client";
import type { SubmissionFilesResponse } from "../types/api";

type Langue = "fr" | "en" | "wo";

const textes: Record<Langue, Record<string, string>> = {
  fr: {
    ariaDialog: "Inspection manuelle du code étudiant",
    titre: "Inspection manuelle du code",
    echecExec: "Échec d'exécution",
    tp: "TP :",
    fichierCible: "Fichier cible :",
    ouvrirGithub: "Ouvrir sur GitHub",
    fermer: "Fermer l'inspecteur de code",
    chargement: "Chargement du dépôt cloné...",
    erreurChargement: "Impossible de charger le code cloné de l'étudiant.",
    raisonEchec: "Raison de l'échec automatique :",
    aucunFichier: "Aucun fichier source n'a pu être cloné pour cette soumission (ex. dépôt inaccessible ou vide).",
    codeModifie: "Code modifié (Défi)",
    copie: "Copié",
    copier: "Copier",
    codeInitial: "Code initial cloné",
    codeDefi: "Code soumis pendant le défi",
  },
  en: {
    ariaDialog: "Manual student code inspection",
    titre: "Manual code inspection",
    echecExec: "Execution failed",
    tp: "Assignment:",
    fichierCible: "Target file:",
    ouvrirGithub: "Open on GitHub",
    fermer: "Close code inspector",
    chargement: "Loading cloned repository...",
    erreurChargement: "Unable to load the student's cloned code.",
    raisonEchec: "Reason for automatic failure:",
    aucunFichier: "No source file could be cloned for this submission (e.g. unreachable or empty repo).",
    codeModifie: "Modified code (Challenge)",
    copie: "Copied",
    copier: "Copy",
    codeInitial: "Initial cloned code",
    codeDefi: "Code submitted during challenge",
  },
  wo: {
    ariaDialog: "Seetlu kodu taalibe bi",
    titre: "Seetlu kodu taalibe bi",
    echecExec: "Doxalin bi antuwul",
    tp: "TP :",
    fichierCible: "Fichier bi ñuy seet :",
    ouvrirGithub: "Ubbi ci GitHub",
    fermer: "Tëj seetlu kod bi",
    chargement: "Mi ngi yebbi dépôt bi ñu klone...",
    erreurChargement: "Mëneesul yebbi kodu taalibe bi.",
    raisonEchec: "Li waral doxalin bi antuwul :",
    aucunFichier: "Amul benn fichier bu ñu man a klone ngir soumission bii.",
    codeModifie: "Kod bi ñu soppi (Défi)",
    copie: "Kopi na",
    copier: "Kopi",
    codeInitial: "Kod bu njëkk",
    codeDefi: "Kod bi ñu yónnee ci défi bi",
  },
};

interface CodeInspectorModalProps {
  submissionId: string | null;
  onClose: () => void;
}

const CHALLENGE_TAB = "__CHALLENGE_DIFF__";

function renderNumberedCode(content: string) {
  const lines = content.split("\n");
  return (
    <pre
      style={{
        margin: 0,
        padding: "16px",
        overflowX: "auto",
        fontFamily: "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace",
        fontSize: "13px",
        lineHeight: 1.55,
        background: "var(--fond)",
        color: "var(--texte)",
        borderRadius: "10px",
        border: "1px solid var(--bordure)",
        maxHeight: "56vh",
      }}
    >
      {lines.map((line, i) => (
        <div key={i} style={{ display: "flex", gap: "14px" }}>
          <span
            style={{
              minWidth: "34px",
              textAlign: "right",
              userSelect: "none",
              color: "var(--texte-secondaire)",
              opacity: 0.65,
            }}
          >
            {i + 1}
          </span>
          <span style={{ whiteSpace: "pre" }}>{line || " "}</span>
        </div>
      ))}
    </pre>
  );
}

export default function CodeInspectorModal({
  submissionId,
  onClose,
}: CodeInspectorModalProps) {
  const { i18n } = useTranslation();
  const langueBrute = i18n.resolvedLanguage?.split("-")[0];
  const langue: Langue =
    langueBrute === "en" || langueBrute === "wo" ? langueBrute : "fr";
  const t = (k: string) => textes[langue][k] ?? textes.fr[k] ?? k;

  const [data, setData] = useState<SubmissionFilesResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [activeTab, setActiveTab] = useState<string>("");
  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef<number | undefined>(undefined);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== undefined) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (!submissionId) {
      setData(null);
      setActiveTab("");
      return;
    }

    let cancelled = false;
    setData(null);
    setActiveTab("");
    setLoading(true);
    setError("");
    setCopied(false);

    getSubmissionFiles(submissionId)
      .then((res) => {
        if (cancelled) return;
        setData(res);
        if (res.files.length > 0) {
          setActiveTab(res.files[0].path);
        } else if (res.challenge_submitted_code) {
          setActiveTab(CHALLENGE_TAB);
        } else {
          setActiveTab("");
        }
      })
      .catch((err) => {
        if (cancelled) return;
        setError(
          err instanceof Error
            ? err.message
            : t("erreurChargement")
        );
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [submissionId]);

  useEffect(() => {
    if (!submissionId) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [submissionId, onClose]);

  if (!submissionId) return null;

  const activeFile = data?.files.find((f) => f.path === activeTab) || null;
  const originalTargetFile =
    data?.files.find(
      (f) =>
        f.path === data.target_file ||
        f.path.endsWith(`/${data.target_file}`)
    ) || data?.files[0] || null;

  const displayedCode =
    activeTab === CHALLENGE_TAB
      ? data?.challenge_submitted_code || ""
      : activeFile?.content || "";

  function handleCopy() {
    if (!displayedCode) return;
    navigator.clipboard?.writeText(displayedCode).catch(() => {});
    setCopied(true);
    if (copyTimerRef.current !== undefined) {
      window.clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = window.setTimeout(() => setCopied(false), 2000);
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={t("ariaDialog")}
      onClick={onClose}
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 1000,
        background: "rgba(3, 8, 22, 0.78)",
        backdropFilter: "blur(6px)",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: "20px",
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          width: "min(1060px, 96vw)",
          maxHeight: "90vh",
          overflowY: "auto",
          background: "var(--fond-secondaire)",
          color: "var(--texte)",
          border: "1px solid var(--bordure)",
          borderRadius: "16px",
          padding: "22px",
          boxShadow: "0 24px 60px rgba(0, 0, 0, 0.45)",
          display: "flex",
          flexDirection: "column",
          gap: "16px",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "flex-start",
            justifyContent: "space-between",
            gap: "12px",
            borderBottom: "1px solid var(--bordure)",
            paddingBottom: "14px",
          }}
        >
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
              <FileCode2 size={20} strokeWidth={1.8} style={{ color: "var(--bleu-clair)" }} />
              <h2 style={{ margin: 0, fontSize: "19px" }}>
                {t("titre")}
                {data ? ` — ${data.student_name}` : ""}
              </h2>
              {data && (
                <span
                  style={{
                    fontSize: "12px",
                    fontWeight: 600,
                    padding: "3px 10px",
                    borderRadius: "999px",
                    background:
                      data.status === "failed"
                        ? "rgba(239, 68, 68, 0.16)"
                        : "rgba(34, 197, 94, 0.16)",
                    color: data.status === "failed" ? "#f87171" : "#4ade80",
                    border: "1px solid var(--bordure)",
                  }}
                >
                  {data.status === "failed" ? t("echecExec") : data.status}
                </span>
              )}
            </div>

            {data && (
              <p
                style={{
                  margin: "6px 0 0",
                  fontSize: "13px",
                  color: "var(--texte-secondaire)",
                  display: "flex",
                  alignItems: "center",
                  gap: "10px",
                  flexWrap: "wrap",
                }}
              >
                <span>{t("tp")} <strong>{data.assignment_id}</strong></span>
                <span>•</span>
                <span>{t("fichierCible")} <code>{data.target_file}</code></span>
                {data.repo_url.startsWith("https://") && (
                  <>
                    <span>•</span>
                    <a
                      href={data.repo_url}
                      target="_blank"
                      rel="noreferrer"
                      style={{
                        color: "var(--bleu-clair)",
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "4px",
                        textDecoration: "none",
                      }}
                    >
                      {t("ouvrirGithub")} <ExternalLink size={13} />
                    </a>
                  </>
                )}
              </p>
            )}
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label={t("fermer")}
            style={{
              background: "var(--verre)",
              color: "var(--texte)",
              border: "1px solid var(--bordure)",
              borderRadius: "8px",
              padding: "8px",
              cursor: "pointer",
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            <X size={18} />
          </button>
        </div>

        {loading ? (
          <div
            style={{
              padding: "40px 20px",
              textAlign: "center",
              color: "var(--texte-secondaire)",
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              gap: "10px",
            }}
          >
            <Loader2 size={26} />
            <span>{t("chargement")}</span>
          </div>
        ) : error ? (
          <div
            style={{
              padding: "16px",
              borderRadius: "10px",
              border: "1px solid rgba(239, 68, 68, 0.4)",
              background: "rgba(239, 68, 68, 0.1)",
              color: "#f87171",
              display: "flex",
              alignItems: "center",
              gap: "10px",
              fontSize: "14px",
            }}
          >
            <AlertTriangle size={18} />
            <span>{error}</span>
          </div>
        ) : data ? (
          <>
            {data.error && (
              <div
                style={{
                  padding: "12px 14px",
                  borderRadius: "10px",
                  border: "1px solid rgba(245, 158, 11, 0.4)",
                  background: "rgba(245, 158, 11, 0.12)",
                  color: "var(--texte)",
                  display: "flex",
                  alignItems: "flex-start",
                  gap: "10px",
                  fontSize: "13px",
                }}
              >
                <AlertTriangle
                  size={18}
                  style={{ color: "#fbbf24", flexShrink: 0, marginTop: "1px" }}
                />
                <div>
                  <strong>{t("raisonEchec")}</strong>{" "}
                  <span>{data.error}</span>
                </div>
              </div>
            )}

            {data.files.length === 0 && !data.challenge_submitted_code ? (
              <div
                style={{
                  padding: "28px",
                  textAlign: "center",
                  color: "var(--texte-secondaire)",
                  border: "1px dashed var(--bordure)",
                  borderRadius: "10px",
                }}
              >
                {t("aucunFichier")}
              </div>
            ) : (
              <>
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "10px",
                    flexWrap: "wrap",
                  }}
                >
                  <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                    {data.files.map((file) => {
                      const active = activeTab === file.path;
                      return (
                        <button
                          key={file.path}
                          type="button"
                          onClick={() => setActiveTab(file.path)}
                          style={{
                            padding: "7px 12px",
                            borderRadius: "8px",
                            border: active
                              ? "1px solid var(--bleu)"
                              : "1px solid var(--bordure)",
                            background: active
                              ? "rgba(38, 132, 255, 0.18)"
                              : "var(--fond)",
                            color: active ? "var(--bleu-clair)" : "var(--texte)",
                            fontSize: "13px",
                            fontWeight: active ? 600 : 500,
                            cursor: "pointer",
                            display: "inline-flex",
                            alignItems: "center",
                            gap: "6px",
                          }}
                        >
                          <FileCode2 size={14} />
                          <span>{file.path}</span>
                          <span style={{ opacity: 0.65, fontSize: "11px" }}>
                            ({file.lines} l.)
                          </span>
                        </button>
                      );
                    })}

                    {data.challenge_submitted_code && (
                      <button
                        type="button"
                        onClick={() => setActiveTab(CHALLENGE_TAB)}
                        style={{
                          padding: "7px 12px",
                          borderRadius: "8px",
                          border:
                            activeTab === CHALLENGE_TAB
                              ? "1px solid var(--bleu)"
                              : "1px solid var(--bordure)",
                          background:
                            activeTab === CHALLENGE_TAB
                              ? "rgba(38, 132, 255, 0.18)"
                              : "var(--fond)",
                          color:
                            activeTab === CHALLENGE_TAB
                              ? "var(--bleu-clair)"
                              : "var(--texte)",
                          fontSize: "13px",
                          fontWeight: activeTab === CHALLENGE_TAB ? 600 : 500,
                          cursor: "pointer",
                          display: "inline-flex",
                          alignItems: "center",
                          gap: "6px",
                        }}
                      >
                        <GitCompare size={14} />
                        <span>{t("codeModifie")}</span>
                      </button>
                    )}
                  </div>

                  {displayedCode && (
                    <button
                      type="button"
                      onClick={handleCopy}
                      style={{
                        padding: "6px 11px",
                        borderRadius: "8px",
                        border: "1px solid var(--bordure)",
                        background: "var(--verre)",
                        color: "var(--texte)",
                        fontSize: "12px",
                        cursor: "pointer",
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "6px",
                      }}
                    >
                      {copied ? <Check size={14} /> : <Copy size={14} />}
                      <span>{copied ? t("copie") : t("copier")}</span>
                    </button>
                  )}
                </div>

                {activeTab === CHALLENGE_TAB && data.challenge_submitted_code ? (
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: originalTargetFile
                        ? "repeat(auto-fit, minmax(380px, 1fr))"
                        : "1fr",
                      gap: "12px",
                    }}
                  >
                    {originalTargetFile && (
                      <div>
                        <p
                          style={{
                            margin: "0 0 8px",
                            fontSize: "12px",
                            fontWeight: 600,
                            color: "var(--texte-secondaire)",
                          }}
                        >
                          {t("codeInitial")} ({originalTargetFile.path})
                        </p>
                        {renderNumberedCode(originalTargetFile.content)}
                      </div>
                    )}
                    <div>
                      <p
                        style={{
                          margin: "0 0 8px",
                          fontSize: "12px",
                          fontWeight: 600,
                          color: "var(--bleu-clair)",
                        }}
                      >
                        {t("codeDefi")} ({data.target_file})
                      </p>
                      {renderNumberedCode(data.challenge_submitted_code)}
                    </div>
                  </div>
                ) : activeFile ? (
                  renderNumberedCode(activeFile.content)
                ) : null}
              </>
            )}
          </>
        ) : null}
      </div>
    </div>
  );
}
