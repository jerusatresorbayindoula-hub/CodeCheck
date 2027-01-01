import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FileCode2,
  FolderUp,
  HelpCircle,
  Loader2,
  Lock,
  Play,
  ShieldAlert,
  Sparkles,
  Wrench,
} from "lucide-react";
import {
  proveAuditFix,
  runProjectAudit,
  type ProjectAuditResponse,
  type ProveFixResponse,
} from "../api/client";
import { useAuth } from "../context/AuthContext";
import "./AuditProjetPage.css";

type AuditTab = "exigences" | "securite" | "tests" | "correctif";

const AUDIT_SKIP_DIRS = new Set([
  ".git",
  "node_modules",
  "__pycache__",
  ".pytest_cache",
  ".venv",
  "venv",
  "env",
  "dist",
  "build",
  ".next",
  ".idea",
  ".vscode",
  "__MACOSX",
  "target",
  ".dart_tool",
  "vendor",
  ".gradle",
  "out",
]);

export default function AuditProjetPage() {
  const { user, openGithubAuth } = useAuth();

  const [projectName, setProjectName] = useState("Mon projet Python");
  const [specsText, setSpecsText] = useState("");
  const [specsFile, setSpecsFile] = useState<File | null>(null);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const [audit, setAudit] = useState<ProjectAuditResponse | null>(null);
  const [activeTab, setActiveTab] = useState<AuditTab>("exigences");

  // Onglet 4 : Prouver un correctif
  const [fixTargetFile, setFixTargetFile] = useState("");
  const [fixCode, setFixCode] = useState("");
  const [fixLoading, setFixLoading] = useState(false);
  const [fixResult, setFixResult] = useState<ProveFixResponse | null>(null);
  const [fixError, setFixError] = useState("");

  const folderInputRef = useRef<HTMLInputElement | null>(null);
  const zipInputRef = useRef<HTMLInputElement | null>(null);

  // B33 : nettoie les resultats d'audit precedent en cas de deconnexion ou changement de compte
  useEffect(() => {
    setAudit(null);
    setSelectedFiles([]);
    setSpecsFile(null);
    setFixTargetFile("");
    setFixCode("");
    setFixResult(null);
    setFixError("");
    setError("");
  }, [user?.id]);

  function handleFilesSelected(e: ChangeEvent<HTMLInputElement>) {
    const rawList = Array.from(e.target.files || []);
    const list = rawList.filter((file) => {
      const rel =
        (file as File & { webkitRelativePath?: string }).webkitRelativePath ||
        file.name;
      return !rel.replace(/\\/g, "/").split("/").some((p) => AUDIT_SKIP_DIRS.has(p));
    });
    if (list.length > 0) {
      setSelectedFiles(list);
      const firstRel =
        (list[0] as File & { webkitRelativePath?: string }).webkitRelativePath ||
        list[0].name;
      const inferred = firstRel.split("/")[0].replace(/\.zip$/i, "");
      if (inferred) setProjectName(inferred);
    }
    e.target.value = "";
  }

  function applyAuditResult(res: ProjectAuditResponse) {
    setAudit(res);
    setFixResult(null);
    setFixError("");
    setActiveTab("exigences");
    const firstPy =
      res.files.find((f) => f.path.endsWith(".py")) || res.files[0];
    if (firstPy) {
      setFixTargetFile(firstPy.path);
      setFixCode(firstPy.content);
    }
  }

  async function handleRunAudit(e: FormEvent) {
    e.preventDefault();
    setError("");
    if (selectedFiles.length === 0) {
      setError(
        "Importez un dossier ou une archive .zip, ou cliquez sur « Tester avec le projet démo »."
      );
      return;
    }
    if (!specsText.trim() && !specsFile) {
      setError(
        "Collez votre cahier des charges ou importez un fichier .md / .txt / .pdf."
      );
      return;
    }
    setLoading(true);
    try {
      const res = await runProjectAudit({
        project_name: projectName.trim() || "Projet importé",
        specs_text: specsText,
        files: selectedFiles,
        specs_file: specsFile,
      });
      applyAuditResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Échec de l'audit.");
    } finally {
      setLoading(false);
    }
  }

  async function handleRunDemo() {
    setError("");
    setLoading(true);
    try {
      const res = await runProjectAudit({
        project_name: "demo_facturation_audit",
        specs_text: "",
        use_demo: true,
      });
      setProjectName(res.project_name);
      setSpecsText(res.specs_text);
      applyAuditResult(res);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Impossible de lancer l'audit démo."
      );
    } finally {
      setLoading(false);
    }
  }

  async function handleProveFix() {
    if (!audit || !fixTargetFile || !fixCode.trim()) return;
    setFixError("");
    setFixLoading(true);
    try {
      const res = await proveAuditFix(audit.audit_id, fixTargetFile, fixCode);
      setFixResult(res);
    } catch (err) {
      setFixError(
        err instanceof Error
          ? err.message
          : "Impossible de prouver le correctif."
      );
    } finally {
      setFixLoading(false);
    }
  }

  return (
    <main className="audit-page">
      <div className="audit-hero">
        <div className="audit-badge-top">
          <ShieldAlert size={15} />
          MODE AUDIT DE PROJET AUTONOME · CAHIER DES CHARGES & SÉCURITÉ
        </div>
        <h1>Auditer mon projet face au cahier des charges</h1>
        <p>
          Importez un dossier local ou une archive <code>.zip</code> avec votre
          cahier des charges (Python, JS/TS, Java, PHP, Dart, Rust…). CodeCheck
          exécute de vrais tests en sandbox avec couverture en{" "}
          <strong>3 états</strong> (vérifiée, en échec, non vérifiée), détecte
          vos failles de sécurité et vous permet de{" "}
          <strong>prouver un correctif</strong> sur copie isolée.
        </p>
      </div>

      {!user ? (
        <section className="audit-card">
          <div style={{ display: "flex", alignItems: "center", gap: "10px", marginBottom: "10px" }}>
            <Lock size={20} style={{ color: "var(--bleu-clair)" }} />
            <strong>Connexion requise pour lancer un audit de projet</strong>
          </div>
          <p style={{ color: "var(--texte-secondaire)", marginBottom: "14px" }}>
            Connectez-vous avec votre compte étudiant GitHub ou enseignant pour
            analyser votre projet dans la sandbox sécurisée.
          </p>
          <button
            type="button"
            className="audit-btn audit-btn-primary"
            onClick={() => {
              void openGithubAuth();
            }}
          >
            Se connecter avec GitHub
          </button>
        </section>
      ) : (
        <section className="audit-card">
          <form onSubmit={handleRunAudit}>
            <div className="audit-form-grid">
              <div className="audit-field">
                <label htmlFor="audit-project-name">Nom du projet</label>
                <input
                  id="audit-project-name"
                  className="audit-input"
                  value={projectName}
                  onChange={(e) => setProjectName(e.target.value)}
                  placeholder="Ex. : api_facturation"
                />

                <label>1. Code source du projet (Dossier ou .zip sécurisé)</label>
                <div className="audit-upload-zone">
                  <div className="audit-upload-actions">
                    <button
                      type="button"
                      className="audit-btn audit-btn-secondary"
                      onClick={() => folderInputRef.current?.click()}
                    >
                      <FolderUp size={15} /> Choisir un dossier
                    </button>
                    <button
                      type="button"
                      className="audit-btn"
                      onClick={() => zipInputRef.current?.click()}
                    >
                      <FileCode2 size={15} /> Importer un .zip
                    </button>
                    <button
                      type="button"
                      className="audit-btn"
                      onClick={handleRunDemo}
                      disabled={loading}
                    >
                      <Sparkles size={15} /> Tester avec le projet démo
                    </button>
                  </div>

                  <input
                    ref={folderInputRef}
                    type="file"
                    multiple
                    style={{ display: "none" }}
                    webkitdirectory=""
                    onChange={handleFilesSelected}
                  />
                  <input
                    ref={zipInputRef}
                    type="file"
                    accept=".zip"
                    style={{ display: "none" }}
                    onChange={handleFilesSelected}
                  />

                  <small style={{ color: "var(--texte-secondaire)" }}>
                    Protection anti-ZipSlip, anti-symlinks et anti-ZipBomb (max 150
                    fichiers / 40 Mo).
                  </small>

                  {selectedFiles.length > 0 && (
                    <div style={{ fontSize: "13px", color: "#4ade80", fontWeight: 600 }}>
                      {selectedFiles.length} fichier(s) sélectionné(s) :{" "}
                      {selectedFiles
                        .slice(0, 4)
                        .map((f) => f.name)
                        .join(", ")}
                      {selectedFiles.length > 4 ? " ..." : ""}
                    </div>
                  )}
                </div>
              </div>

              <div className="audit-field">
                <label htmlFor="audit-specs">
                  2. Cahier des charges (exigences & exemples attendus)
                </label>
                <textarea
                  id="audit-specs"
                  className="audit-textarea"
                  value={specsText}
                  onChange={(e) => setSpecsText(e.target.value)}
                  placeholder={`Ex. :\nEX-01 : calculer_moyenne([10, 14, 16]) == 13.33\nEX-02 : calculer_moyenne([]) doit lever ValueError\nEX-03 : Interface web responsive en mode sombre`}
                />
                <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
                  <input
                    type="file"
                    accept=".md,.txt,.pdf"
                    onChange={(e) => setSpecsFile(e.target.files?.[0] || null)}
                    style={{ fontSize: "13px" }}
                  />
                  {specsFile && (
                    <span style={{ fontSize: "12.5px", color: "var(--bleu-clair)" }}>
                      Fichier joint : {specsFile.name}
                    </span>
                  )}
                </div>
              </div>
            </div>

            {error && (
              <p style={{ color: "#f87171", fontWeight: 600, marginTop: "14px" }}>
                {error}
              </p>
            )}

            <div style={{ marginTop: "18px", display: "flex", gap: "12px", flexWrap: "wrap" }}>
              <button
                type="submit"
                className="audit-btn audit-btn-primary"
                disabled={loading}
              >
                {loading ? (
                  <>
                    <Loader2 size={16} /> Analyse & tests sandbox en cours...
                  </>
                ) : (
                  <>
                    <Play size={16} /> Lancer l'audit complet
                  </>
                )}
              </button>
            </div>
          </form>
        </section>
      )}

      {user && audit && (
        <section className="audit-card">
          <div style={{ marginBottom: "14px" }}>
            <h2 style={{ margin: "0 0 6px" }}>
              Résultat de l'audit — {audit.project_name}
            </h2>
            <p style={{ margin: 0, color: "var(--texte-secondaire)", fontSize: "14px" }}>
              {audit.summary_fr}
            </p>
          </div>

          <div className="audit-kpis">
            <div className="audit-kpi">
              <div className="audit-kpi-label">Score global</div>
              <div className="audit-kpi-val" style={{ color: "var(--bleu-clair)" }}>
                {audit.overall_score}/100
              </div>
            </div>
            <div className="audit-kpi">
              <div className="audit-kpi-label">Exigences vérifiées</div>
              <div className="audit-kpi-val" style={{ color: "#4ade80" }}>
                {audit.coverage_counts.verifiee}
              </div>
            </div>
            <div className="audit-kpi">
              <div className="audit-kpi-label">En échec / Non vérifiées</div>
              <div className="audit-kpi-val" style={{ color: "#f87171" }}>
                {audit.coverage_counts.en_echec}{" "}
                <span style={{ fontSize: "0.95rem", color: "#94a3b8" }}>
                  / {audit.coverage_counts.non_verifiee}
                </span>
              </div>
            </div>
            <div className="audit-kpi">
              <div className="audit-kpi-label">Failles sécurité</div>
              <div className="audit-kpi-val" style={{ color: "#fb923c" }}>
                {audit.security.total}
              </div>
            </div>
          </div>

          <div className="audit-tabs">
            <button
              type="button"
              className={`audit-tab ${activeTab === "exigences" ? "active" : ""}`}
              onClick={() => setActiveTab("exigences")}
            >
              <CheckCircle2 size={15} /> Exigences 3 états ({audit.requirements.length})
            </button>
            <button
              type="button"
              className={`audit-tab ${activeTab === "securite" ? "active" : ""}`}
              onClick={() => setActiveTab("securite")}
            >
              <ShieldAlert size={15} /> Failles & Sécurité ({audit.security.total})
            </button>
            <button
              type="button"
              className={`audit-tab ${activeTab === "tests" ? "active" : ""}`}
              onClick={() => setActiveTab("tests")}
            >
              <AlertTriangle size={15} /> Tests & Anomalies ({audit.tests_summary.passed}/{audit.tests_summary.total})
            </button>
            <button
              type="button"
              className={`audit-tab ${activeTab === "correctif" ? "active" : ""}`}
              onClick={() => setActiveTab("correctif")}
            >
              <Wrench size={15} /> Prouver un correctif
            </button>
          </div>

          {activeTab === "exigences" && (
            <div>
              {audit.requirements.map((req) => (
                <div key={req.id} className="audit-item">
                  <div style={{ display: "flex", justifyContent: "space-between", gap: "12px", alignItems: "center", flexWrap: "wrap" }}>
                    <strong>
                      {req.id} — {req.text}
                    </strong>
                    <span className={`audit-pill pill-${req.status}`}>
                      {req.status === "verifiee"
                        ? "Vérifiée"
                        : req.status === "en_echec"
                          ? "En échec"
                          : "Non vérifiée"}
                    </span>
                  </div>
                  <p style={{ margin: "8px 0 0", fontSize: "13.5px", color: "var(--texte-secondaire)" }}>
                    {req.status === "non_verifiee" && <HelpCircle size={13} style={{ marginRight: "5px", verticalAlign: "-2px" }} />}
                    {req.reason_fr}
                  </p>
                </div>
              ))}
            </div>
          )}

          {activeTab === "securite" && (
            <div>
              {audit.security.findings.length === 0 ? (
                <div className="audit-item" style={{ color: "#4ade80" }}>
                  Aucune faille statique détectée sur les fichiers importés !
                </div>
              ) : (
                audit.security.findings.map((f) => (
                  <div key={f.id} className="audit-item">
                    <div style={{ display: "flex", justifyContent: "space-between", gap: "10px", alignItems: "center", flexWrap: "wrap" }}>
                      <strong>
                        [{f.rule_id}] {f.title}
                      </strong>
                      <span className={`audit-pill pill-${f.severity}`}>
                        {f.severity}
                      </span>
                    </div>
                    <p style={{ margin: "6px 0", fontSize: "13.5px", color: "var(--texte-secondaire)" }}>
                      <code>
                        {f.file}:{f.line}
                      </code>{" "}
                      — {f.description_fr}
                    </p>
                    {f.snippet && (
                      <pre
                        style={{
                          margin: "6px 0",
                          padding: "8px 10px",
                          borderRadius: "7px",
                          background: "#0b1120",
                          color: "#e2e8f0",
                          fontSize: "12.5px",
                          overflowX: "auto",
                        }}
                      >
                        {f.snippet}
                      </pre>
                    )}
                    <p style={{ margin: "6px 0 0", fontSize: "13px", color: "#4ade80" }}>
                      Correction conseillée : {f.remediation_fr}
                    </p>
                  </div>
                ))
              )}
            </div>
          )}

          {activeTab === "tests" && (
            <div>
              {audit.anomalies_grouped.length > 0 && (
                <div style={{ marginBottom: "14px" }}>
                  <h3 style={{ fontSize: "15px", marginBottom: "8px" }}>
                    Anomalies regroupées par cause racine
                  </h3>
                  {audit.anomalies_grouped.map((g) => (
                    <div key={g.group} className="audit-item">
                      <strong>
                        {g.file} :: {g.function}()
                      </strong>{" "}
                      <span className="audit-pill pill-en_echec">
                        {g.count} échec(s)
                      </span>
                      <p style={{ margin: "6px 0 0", fontSize: "13.5px", color: "var(--texte-secondaire)" }}>
                        {g.root_cause_fr}
                      </p>
                    </div>
                  ))}
                </div>
              )}

              <h3 style={{ fontSize: "15px", marginBottom: "8px" }}>
                Journal d'exécution sandbox ({audit.tests_summary.passed}/
                {audit.tests_summary.total})
              </h3>
              {audit.tests_summary.executions.map((ex, i) => (
                <div key={`${ex.requirement_id}-${i}`} className="audit-item">
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                    <code>
                      {ex.file}::{ex.function}({JSON.stringify(ex.args)})
                    </code>
                    <span className={`audit-pill ${ex.passed ? "pill-verifiee" : "pill-en_echec"}`}>
                      {ex.passed ? "OK" : "Échec"}
                    </span>
                  </div>
                  <div style={{ fontSize: "13px", color: "var(--texte-secondaire)", marginTop: "6px" }}>
                    Attendu : <code>{ex.expected}</code> · Obtenu : <code>{ex.actual}</code>
                  </div>
                  {!ex.passed && ex.diagnosis_fr && (
                    <div style={{ fontSize: "13px", color: "#f87171", marginTop: "4px" }}>
                      {ex.diagnosis_fr}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {activeTab === "correctif" && (
            <div>
              <p style={{ color: "var(--texte-secondaire)", fontSize: "14px", marginTop: 0 }}>
                Modifiez un fichier ci-dessous puis cliquez sur{" "}
                <strong>« Prouver ce correctif »</strong> : CodeCheck exécute vos
                modifications sur une <strong>copie isolée</strong> en sandbox et
                compare avant/après avec un diff exact.
              </p>

              <div style={{ marginBottom: "10px", display: "flex", gap: "10px", alignItems: "center", flexWrap: "wrap" }}>
                <label htmlFor="fix-file-select" style={{ fontWeight: 600, fontSize: "14px" }}>
                  Fichier à corriger :
                </label>
                <select
                  id="fix-file-select"
                  className="audit-select"
                  style={{ width: "auto", minWidth: "240px" }}
                  value={fixTargetFile}
                  onChange={(e) => {
                    const next = e.target.value;
                    setFixTargetFile(next);
                    const found = audit.files.find((f) => f.path === next);
                    if (found) setFixCode(found.content);
                  }}
                >
                  {audit.files.map((f) => (
                    <option key={f.path} value={f.path}>
                      {f.path}
                    </option>
                  ))}
                </select>
              </div>

              <textarea
                className="audit-code-editor"
                value={fixCode}
                onChange={(e) => setFixCode(e.target.value)}
                spellCheck={false}
              />

              <div style={{ marginTop: "12px", display: "flex", gap: "10px" }}>
                <button
                  type="button"
                  className="audit-btn audit-btn-primary"
                  onClick={handleProveFix}
                  disabled={fixLoading}
                >
                  {fixLoading ? (
                    <>
                      <Loader2 size={15} /> Exécution sur copie isolée...
                    </>
                  ) : (
                    <>
                      <Wrench size={15} /> Prouver ce correctif (avant/après + diff)
                    </>
                  )}
                </button>
              </div>

              {fixError && (
                <p style={{ color: "#f87171", fontWeight: 600, marginTop: "10px" }}>
                  {fixError}
                </p>
              )}

              {fixResult && (
                <div style={{ marginTop: "16px" }}>
                  <div
                    className="audit-item"
                    style={{
                      borderColor: fixResult.proved ? "#4ade80" : "#fb923c",
                    }}
                  >
                    <strong style={{ color: fixResult.proved ? "#4ade80" : "#fb923c" }}>
                      {fixResult.verdict_fr}
                    </strong>
                    <div style={{ marginTop: "8px", fontSize: "13.5px", color: "var(--texte-secondaire)" }}>
                      Score : <strong>{fixResult.before.overall_score}</strong> →{" "}
                      <strong>{fixResult.after.overall_score}/100</strong> · Tests :{" "}
                      <strong>
                        {fixResult.before.tests_passed}/{fixResult.before.tests_total}
                      </strong>{" "}
                      →{" "}
                      <strong>
                        {fixResult.after.tests_passed}/{fixResult.after.tests_total}
                      </strong>{" "}
                      · Failles sécurité :{" "}
                      <strong>{fixResult.before.security_issues}</strong> →{" "}
                      <strong>{fixResult.after.security_issues}</strong>
                    </div>
                  </div>

                  {fixResult.diff && (
                    <div className="audit-diff">
                      {fixResult.diff.split("\n").map((line, idx) => {
                        const cls = line.startsWith("+") && !line.startsWith("+++")
                          ? "diff-add"
                          : line.startsWith("-") && !line.startsWith("---")
                            ? "diff-del"
                            : line.startsWith("@@") || line.startsWith("---") || line.startsWith("+++")
                              ? "diff-hdr"
                              : "";
                        return (
                          <div key={idx} className={cls}>
                            {line}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </section>
      )}
    </main>
  );
}
