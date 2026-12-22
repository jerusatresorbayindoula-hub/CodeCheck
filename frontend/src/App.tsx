import { useEffect, useState, type ReactNode, type FormEvent } from "react";
import { Routes, Route, Link, useNavigate, useSearchParams } from "react-router-dom";
import { Sun, Moon } from "lucide-react";
import "./App.css";
import {
  createSubmission,
  getGithubLoginUrl,
  getGithubRepos,
  getGithubStatus,
  listAssignments,
  setLastSubmissionId,
} from "./api/client";
import { AuthProvider, useAuth } from "./context/AuthContext";
import type { AssignmentOut, GithubRepoItem } from "./types/api";
import SuiviAnalyse from "./components/SuiviAnalyse.jsx";
import SuiviPage from "./pages/SuiviPage";
import QuestionsPage from "./pages/QuestionsPage";
import DefiPage from "./pages/DefiPage";
import RapportPage from "./pages/RapportPage";
import EnseignantPage from "./pages/EnseignantPage";
import CreerTpPage from "./pages/CreerTpPage";

function Layout({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<"dark" | "light">(() => {
    const themeEnregistre = localStorage.getItem("codecheck-theme");
    return themeEnregistre === "light" ? "light" : "dark";
  });

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("codecheck-theme", theme);
  }, [theme]);

  function changerTheme() {
    setTheme((themeActuel) => (themeActuel === "dark" ? "light" : "dark"));
  }

  const { user, githubStatus, signInGithubDemo, logout } = useAuth();
  const [showDemoModal, setShowDemoModal] = useState(false);
  const [demoLogin, setDemoLogin] = useState("");
  const [demoName, setDemoName] = useState("");
  const [authError, setAuthError] = useState("");

  async function handleGithubClick() {
    setAuthError("");
    // Revérifie toujours le statut OAuth en direct pour rediriger immédiatement vers GitHub
    try {
      const freshStatus = await getGithubStatus();
      if (freshStatus.configured || !freshStatus.demo_auth_enabled) {
        window.location.href = getGithubLoginUrl();
        return;
      }
    } catch {
      if (githubStatus?.configured) {
        window.location.href = getGithubLoginUrl();
        return;
      }
    }
    setShowDemoModal((v) => !v);
  }

  async function handleDemoSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setAuthError("");
    if (!demoLogin.trim()) {
      setAuthError("Saisissez votre identifiant GitHub.");
      return;
    }
    try {
      await signInGithubDemo(demoLogin.trim(), demoName.trim() || undefined);
      setShowDemoModal(false);
      setDemoLogin("");
      setDemoName("");
    } catch (err) {
      setAuthError(
        err instanceof Error ? err.message : "Connexion impossible."
      );
    }
  }

  return (
    <>
      <header className="entete">
        <h2>
          <Link to="/" className="logo" translate="no">
            <strong>CodeCheck</strong>
          </Link>
        </h2>

        <nav style={{ alignItems: "center" }}>
          <Link to="/">Accueil</Link>
          <a href="/#soumission">Soumettre un TP</a>
          <Link to="/enseignant">Enseignant</Link>

          <button
            type="button"
            className="bouton-theme"
            onClick={changerTheme}
            aria-label={
              theme === "dark"
                ? "Activer le mode clair"
                : "Activer le mode sombre"
            }
            title={
              theme === "dark"
                ? "Activer le mode clair"
                : "Activer le mode sombre"
            }
          >
            {theme === "dark" ? (
              <Sun size={18} strokeWidth={1.8} />
            ) : (
              <Moon size={18} strokeWidth={1.8} />
            )}
          </button>

          {user ? (
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "10px",
                fontSize: "14px",
                color: "var(--texte)",
              }}
            >
              <strong>
                {user.role === "student" && user.github_login
                  ? `@${user.github_login}`
                  : user.full_name}
              </strong>
              <button
                type="button"
                className="bouton-connexion"
                style={{ padding: "7px 12px", fontSize: "13px" }}
                onClick={logout}
              >
                Déconnexion
              </button>
            </span>
          ) : (
            <button
              type="button"
              className="bouton-connexion"
              style={{ padding: "8px 14px", fontSize: "14px" }}
              onClick={handleGithubClick}
            >
              Connexion GitHub
            </button>
          )}
        </nav>
      </header>

      {showDemoModal && !user && (
        <div
          style={{
            background: "var(--fond-secondaire)",
            borderBottom: "1px solid var(--bordure)",
            padding: "16px 8%",
          }}
        >
          <form
            onSubmit={handleDemoSubmit}
            style={{
              display: "flex",
              flexWrap: "wrap",
              gap: "10px",
              alignItems: "center",
              justifyContent: "flex-end",
            }}
          >
            <span style={{ fontSize: "13px", color: "var(--texte-secondaire)" }}>
              Connexion étudiant GitHub :
            </span>
            <input
              type="text"
              placeholder="Pseudo GitHub (ex: papi343)"
              value={demoLogin}
              onChange={(e) => setDemoLogin(e.target.value)}
              style={{
                padding: "8px 10px",
                border: "1px solid var(--bordure)",
                borderRadius: "8px",
                fontSize: "14px",
                background: "var(--fond)",
                color: "var(--texte)",
              }}
              required
            />
            <input
              type="text"
              placeholder="Nom complet (optionnel)"
              value={demoName}
              onChange={(e) => setDemoName(e.target.value)}
              style={{
                padding: "8px 10px",
                border: "1px solid var(--bordure)",
                borderRadius: "8px",
                fontSize: "14px",
                background: "var(--fond)",
                color: "var(--texte)",
              }}
            />
            <button
              type="submit"
              className="bouton-connexion"
              style={{ padding: "8px 14px", fontSize: "13px" }}
            >
              Continuer
            </button>
            <button
              type="button"
              onClick={() => setShowDemoModal(false)}
              style={{
                background: "var(--verre)",
                color: "var(--texte)",
                border: "1px solid var(--bordure)",
                borderRadius: "8px",
                padding: "8px 12px",
                cursor: "pointer",
                fontSize: "13px",
              }}
            >
              Fermer
            </button>
            {authError && (
              <span style={{ color: "#f87171", fontSize: "13px" }}>
                {authError}
              </span>
            )}
          </form>
        </div>
      )}

      {children}
    </>
  );
}

function AccueilPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const tpFromLink = searchParams.get("tp") || "";
  const { user } = useAuth();
  const [assignments, setAssignments] = useState<AssignmentOut[]>([]);
  const [repos, setRepos] = useState<GithubRepoItem[]>([]);
  const [statut, setStatut] = useState("");
  const [assignmentId, setAssignmentId] = useState(tpFromLink || "tp1");
  const [studentName, setStudentName] = useState("");
  const [repoUrl, setRepoUrl] = useState("");
  const [erreur, setErreur] = useState("");
  const [chargement, setChargement] = useState(false);

  useEffect(() => {
    listAssignments()
      .then((list) => {
        setAssignments(list);
        if (tpFromLink && list.some((a) => a.id === tpFromLink)) {
          setAssignmentId(tpFromLink);
        } else if (list.length > 0 && !list.some((a) => a.id === assignmentId)) {
          setAssignmentId(list[0].id);
        }
      })
      .catch(() => {
        // L'utilisateur peut toujours saisir tp1 manuellement si le serveur demarre
      });
  }, [tpFromLink]);

  useEffect(() => {
    if (user?.role === "student") {
      if (!studentName) setStudentName(user.full_name);
      getGithubRepos()
        .then(setRepos)
        .catch(() => setRepos([]));
    } else {
      setRepos([]);
    }
  }, [user]);

  async function gererSoumission(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setErreur("");
    setStatut("");
    setChargement(true);

    try {
      const resultat = await createSubmission({
        assignment_id: assignmentId.trim(),
        student_name: studentName.trim(),
        repo_url: repoUrl.trim(),
      });

      setStatut(resultat.status);
      setLastSubmissionId(resultat.submission_id);
      navigate(`/suivi/${resultat.submission_id}`);
    } catch (err) {
      console.error(err);
      setErreur(
        err instanceof Error
          ? err.message
          : "Impossible de contacter le serveur. Vérifiez que le backend est démarré."
      );
    } finally {
      setChargement(false);
    }
  }

  return (
    <div className="application">
      <main id="accueil" className="accueil">
        <p className="etiquette">ASSISTANT INTELLIGENT POUR L'APPRENTISSAGE</p>

        <h1>
          Comprenez votre code.
          <br />
          <span>Montrez ce que vous savez.</span>
        </h1>

        <p className="description">
          CodeCheck analyse votre travail de programmation, vérifie les tests et
          vous aide à démontrer votre compréhension du code.
        </p>

        <a className="bouton-principal" href="#soumission">
          Commencer une soumission →
        </a>

        <div className="informations">
          <div>
            <strong>01</strong>
            <h3>Analyse du code</h3>
            <p>Les tests vérifient votre programme.</p>
          </div>

          <div>
            <strong>02</strong>
            <h3>Questions ciblées</h3>
            <p>Expliquez le fonctionnement de votre code.</p>
          </div>

          <div>
            <strong>03</strong>
            <h3>Rapport détaillé</h3>
            <p>Consultez vos résultats et les pistes d'amélioration.</p>
          </div>
        </div>

        <section id="soumission" className="zone-soumission">
          <h2>Soumettre un travail</h2>
          <p>Renseignez vos informations pour lancer l'analyse de votre TP.</p>

          <form className="formulaire" onSubmit={gererSoumission}>
            <label htmlFor="assignment">Identifiant du TP</label>
            {assignments.length > 0 ? (
              <select
                id="assignment"
                value={assignmentId}
                onChange={(e) => setAssignmentId(e.target.value)}
                required
                style={{
                  width: "100%",
                  padding: "13px",
                  border: "1px solid var(--bordure)",
                  borderRadius: "8px",
                  fontSize: "15px",
                  background: "var(--fond-secondaire)",
                  color: "var(--texte)",
                }}
              >
                {assignments.map((tp) => (
                  <option key={tp.id} value={tp.id}>
                    {tp.id} — {tp.title} ({tp.class_code})
                  </option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                id="assignment"
                placeholder="Ex. : tp1"
                value={assignmentId}
                onChange={(e) => setAssignmentId(e.target.value)}
                required
              />
            )}

            <label htmlFor="nom">Nom de l'étudiant</label>
            <input
              type="text"
              id="nom"
              placeholder="Ex. : Aminata Diallo"
              value={studentName}
              onChange={(e) => setStudentName(e.target.value)}
              required
            />

            <label htmlFor="repo">URL du dépôt GitHub</label>
            <input
              type="text"
              id="repo"
              placeholder="https://github.com/nom/projet (ou local://bon)"
              value={repoUrl}
              onChange={(e) => setRepoUrl(e.target.value)}
              required
            />

            {repos.length > 0 && (
              <select
                aria-label="Choisir un de vos dépôts GitHub"
                value=""
                onChange={(e) => {
                  if (e.target.value) setRepoUrl(e.target.value);
                }}
                style={{
                  width: "100%",
                  padding: "10px",
                  border: "1px solid var(--bordure)",
                  borderRadius: "8px",
                  fontSize: "14px",
                  background: "var(--fond-secondaire)",
                  color: "var(--texte)",
                }}
              >
                <option value="">
                  Ou sélectionner un de vos dépôts GitHub publics...
                </option>
                {repos.map((r) => (
                  <option key={r.full_name} value={r.html_url}>
                    {r.full_name}
                    {r.language ? ` (${r.language})` : ""}
                  </option>
                ))}
              </select>
            )}

            <button
              type="submit"
              className="bouton-principal"
              disabled={chargement}
            >
              {chargement ? "Envoi en cours..." : "Soumettre mon TP"}
            </button>
          </form>

          {erreur && (
            <p
              role="alert"
              className="message-erreur"
              style={{ color: "#f87171", marginTop: "14px", fontWeight: 600 }}
            >
              {erreur}
            </p>
          )}

          {statut && <SuiviAnalyse statut={statut} />}
        </section>
      </main>

      <footer>© 2026 CodeCheck — Projet Hackathon Agents IA ISI</footer>
    </div>
  );
}

function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route
          path="/"
          element={
            <Layout>
              <AccueilPage />
            </Layout>
          }
        />

        <Route
          path="/suivi"
          element={
            <Layout>
              <SuiviPage />
            </Layout>
          }
        />
        <Route
          path="/suivi/:submissionId"
          element={
            <Layout>
              <SuiviPage />
            </Layout>
          }
        />

        <Route
          path="/questions"
          element={
            <Layout>
              <QuestionsPage />
            </Layout>
          }
        />
        <Route
          path="/questions/:submissionId"
          element={
            <Layout>
              <QuestionsPage />
            </Layout>
          }
        />

        <Route
          path="/defi"
          element={
            <Layout>
              <DefiPage />
            </Layout>
          }
        />
        <Route
          path="/defi/:submissionId"
          element={
            <Layout>
              <DefiPage />
            </Layout>
          }
        />

        <Route
          path="/rapport"
          element={
            <Layout>
              <RapportPage />
            </Layout>
          }
        />
        <Route
          path="/rapport/:submissionId"
          element={
            <Layout>
              <RapportPage />
            </Layout>
          }
        />

        <Route
          path="/enseignant"
          element={
            <Layout>
              <EnseignantPage />
            </Layout>
          }
        />

        <Route
          path="/creer-tp"
          element={
            <Layout>
              <CreerTpPage />
            </Layout>
          }
        />

        <Route
          path="*"
          element={
            <Layout>
              <main className="accueil">
                <h1>Page introuvable</h1>
                <p>La page demandée n'existe pas.</p>
                <Link to="/" className="bouton-principal">
                  Retour à l'accueil
                </Link>
              </main>
            </Layout>
          }
        />
      </Routes>
    </AuthProvider>
  );
}

export default App;
