import { Download, ExternalLink, Monitor, Puzzle } from "lucide-react";
import { useTranslation } from "react-i18next";

const GITHUB_REPO = "https://github.com/papi343/CodeCheck";
const RELEASES_URL = `${GITHUB_REPO}/releases`;
const DESKTOP_SOURCE_URL = `${GITHUB_REPO}/tree/main/desktop`;
const VSCODE_SOURCE_URL = `${GITHUB_REPO}/tree/main/vscode-extension`;
const VSCODE_INSTALL_URL =
  "vscode:extension/codecheck-isi.codecheck-companion";

export default function ApplicationsPage() {
  const { t } = useTranslation();

  return (
    <main className="accueil" style={{ maxWidth: "980px", margin: "0 auto" }}>
      <section style={{ textAlign: "center", marginBottom: "32px" }}>
        <h1>{t("applications.title")}</h1>
        <p style={{ maxWidth: "720px", margin: "10px auto 0", color: "var(--texte-secondaire)" }}>
          {t("applications.subtitle")}
        </p>
      </section>

      <section
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))",
          gap: "20px",
        }}
      >
        <article
          style={{
            padding: "24px",
            border: "1px solid var(--bordure)",
            borderRadius: "14px",
            background: "var(--fond-secondaire)",
          }}
        >
          <Monitor size={34} color="var(--bleu-clair)" />
          <h2>{t("applications.desktop.title")}</h2>
          <p>{t("applications.desktop.description")}</p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "10px", marginTop: "18px" }}>
            <a
              href={RELEASES_URL}
              target="_blank"
              rel="noreferrer"
              className="bouton-principal"
            >
              <Download size={16} /> {t("applications.desktop.download")}
            </a>
            <a
              href={DESKTOP_SOURCE_URL}
              target="_blank"
              rel="noreferrer"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "7px",
                padding: "10px 14px",
                border: "1px solid var(--bordure)",
                borderRadius: "8px",
                color: "var(--texte)",
                background: "var(--fond)",
                textDecoration: "none",
              }}
            >
              <ExternalLink size={16} /> {t("applications.desktop.source")}
            </a>
          </div>
          <p style={{ marginTop: "14px", fontSize: "13px", color: "var(--texte-secondaire)" }}>
            {t("applications.desktop.note")}
          </p>
        </article>

        <article
          style={{
            padding: "24px",
            border: "1px solid var(--bordure)",
            borderRadius: "14px",
            background: "var(--fond-secondaire)",
          }}
        >
          <Puzzle size={34} color="var(--bleu-clair)" />
          <h2>{t("applications.vscode.title")}</h2>
          <p>{t("applications.vscode.description")}</p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "10px", marginTop: "18px" }}>
            <a href={VSCODE_INSTALL_URL} className="bouton-principal">
              <Puzzle size={16} /> {t("applications.vscode.install")}
            </a>
            <a
              href={RELEASES_URL}
              target="_blank"
              rel="noreferrer"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "7px",
                padding: "10px 14px",
                border: "1px solid var(--bordure)",
                borderRadius: "8px",
                color: "var(--texte)",
                background: "var(--fond)",
                textDecoration: "none",
              }}
            >
              <Download size={16} /> {t("applications.vscode.vsix")}
            </a>
            <a
              href={VSCODE_SOURCE_URL}
              target="_blank"
              rel="noreferrer"
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "7px",
                padding: "10px 14px",
                border: "1px solid var(--bordure)",
                borderRadius: "8px",
                color: "var(--texte)",
                background: "var(--fond)",
                textDecoration: "none",
              }}
            >
              <ExternalLink size={16} /> {t("applications.vscode.source")}
            </a>
          </div>
          <p style={{ marginTop: "14px", fontSize: "13px", color: "var(--texte-secondaire)" }}>
            {t("applications.vscode.note")}
          </p>
        </article>
      </section>
    </main>
  );
}
