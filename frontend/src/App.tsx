
import { useEffect, useState, type ReactNode, type FormEvent } from "react";
import {
  Routes,
  Route,
  Link,
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { Sun, Moon, Globe, Lock } from "lucide-react";
import { useTranslation } from "react-i18next";
import "./App.css";

import {
  createSubmission,
  getGithubRepos,
  listAssignments,
  setLastSubmissionId,
  uploadSubmission,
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
import TuteurIAPage from "./pages/outils-ia/TuteurIAPage";
import AuditProjetPage from "./pages/AuditProjetPage";
import ApplicationsPage from "./pages/ApplicationsPage";

/* =========================================================
   TRADUCTIONS DE L'APPLICATION PRINCIPALE
   Français, anglais et wolof
========================================================= */

const traductions = {
  fr: {
    accueil: "Accueil",
    soumettreTP: "Soumettre un TP",
    outilsIA: "Outils IA",
    applications: "Applications",
    enseignant: "Enseignant",
    choisirLangue: "Langue",
    navigationPrincipale: "Navigation principale",
    modeClair: "Activer le mode clair",
    modeSombre: "Activer le mode sombre",
    deconnexion: "Déconnexion",
    connexionGithub: "Connexion GitHub",
    connexionCours: "Connexion en cours...",
    connexionEtudiant: "Connexion étudiant GitHub :",
    pseudoGithub: "Pseudo GitHub (ex. : papi343)",
    nomComplet: "Nom complet (optionnel)",
    continuer: "Continuer",
    fermer: "Fermer",
    erreurGithub: "Impossible de vérifier la configuration GitHub. Réessayez.",
    erreurIdentifiant: "Saisissez votre identifiant GitHub.",
    erreurConnexion: "Connexion impossible. Veuillez réessayer.",
    apprentissage: "ASSISTANT INTELLIGENT POUR L'APPRENTISSAGE",
    titreAccueil: "Comprenez votre code.",
    sousTitreAccueil: "Montrez ce que vous savez.",
    descriptionAccueil:
      "CodeCheck analyse votre travail de programmation, vérifie les tests et vous aide à démontrer votre compréhension du code.",
    commencer: "Commencer une soumission →",
    analyseCode: "Analyse du code",
    descriptionAnalyse: "Les tests vérifient votre programme.",
    questionsCiblees: "Questions ciblées",
    descriptionQuestions: "Expliquez le fonctionnement de votre code.",
    rapportDetaille: "Rapport détaillé",
    descriptionRapport: "Consultez vos résultats et les pistes d'amélioration.",
    soumettreTravail: "Soumettre un travail",
    descriptionSoumission:
      "Renseignez vos informations pour lancer l'analyse de votre TP.",
    identifiantTP: "Identifiant du TP",
    exempleTP: "Ex. : tp1",
    nomEtudiant: "Nom de l'étudiant",
    exempleNom: "Ex. : Aminata Diallo",
    urlDepot: "URL du dépôt GitHub",
    aideDepot:
      "Collez l'adresse de votre dépôt GitHub ou sélectionnez un dépôt disponible ci-dessous.",
    choisirDepot: "Ou sélectionner un de vos dépôts GitHub publics...",
    champsObligatoires: "Veuillez remplir tous les champs obligatoires.",
    envoiCours: "Envoi en cours...",
    soumettreMonTP: "Soumettre mon TP",
    erreurServeur:
      "Impossible de contacter le serveur. Vérifiez que le backend est démarré.",
    piedPage: "Projet Hackathon Agents IA ISI",
    connexionRequiseSoumission: "Connexion GitHub requise pour soumettre un TP",
    explicationConnexionSoumission:
      "Connectez-vous avec votre compte GitHub afin d'identifier votre copie, lier vos dépôts et sécuriser votre évaluation.",
    pageIntrouvable: "Page introuvable",
    descriptionPageIntrouvable: "La page demandée n'existe pas.",
    retourAccueil: "Retour à l'accueil",
    depotSelectionne: "Dépôt sélectionné",
  },

  en: {
    accueil: "Home",
    soumettreTP: "Submit an assignment",
    outilsIA: "AI Tools",
    applications: "Applications",
    enseignant: "Teacher",
    choisirLangue: "Language",
    navigationPrincipale: "Main navigation",
    modeClair: "Enable light mode",
    modeSombre: "Enable dark mode",
    deconnexion: "Sign out",
    connexionGithub: "Sign in with GitHub",
    connexionCours: "Signing in...",
    connexionEtudiant: "GitHub student sign-in:",
    pseudoGithub: "GitHub username (e.g. papi343)",
    nomComplet: "Full name (optional)",
    continuer: "Continue",
    fermer: "Close",
    erreurGithub: "Could not verify GitHub configuration. Please try again.",
    erreurIdentifiant: "Enter your GitHub username.",
    erreurConnexion: "Sign-in failed. Please try again.",
    apprentissage: "INTELLIGENT LEARNING ASSISTANT",
    titreAccueil: "Understand your code.",
    sousTitreAccueil: "Show what you know.",
    descriptionAccueil:
      "CodeCheck analyzes your programming work, runs tests, and helps you demonstrate your understanding of the code.",
    commencer: "Start a submission →",
    analyseCode: "Code analysis",
    descriptionAnalyse: "Tests check your program.",
    questionsCiblees: "Targeted questions",
    descriptionQuestions: "Explain how your code works.",
    rapportDetaille: "Detailed report",
    descriptionRapport: "Review your results and opportunities for improvement.",
    soumettreTravail: "Submit your work",
    descriptionSoumission:
      "Enter your details to start analyzing your assignment.",
    identifiantTP: "Assignment ID",
    exempleTP: "e.g. tp1",
    nomEtudiant: "Student name",
    exempleNom: "e.g. Aminata Diallo",
    urlDepot: "GitHub repository URL",
    aideDepot:
      "Paste your GitHub repository URL or select an available repository below.",
    choisirDepot: "Or select one of your public GitHub repositories...",
    champsObligatoires: "Please fill in all required fields.",
    envoiCours: "Submitting...",
    soumettreMonTP: "Submit my assignment",
    erreurServeur:
      "Could not contact the server. Make sure the backend is running.",
    piedPage: "ISI AI Agents Hackathon Project",
    connexionRequiseSoumission: "GitHub sign-in required to submit an assignment",
    explicationConnexionSoumission:
      "Sign in with your GitHub account to identify your work, list your repositories, and secure your evaluation.",
    pageIntrouvable: "Page not found",
    descriptionPageIntrouvable: "The requested page does not exist.",
    retourAccueil: "Back to home",
    depotSelectionne: "Selected repository",
  },

  wo: {
    accueil: "Dal",
    soumettreTP: "Yónnee ab devoir",
    outilsIA: "Jumtukaayi IA",
    applications: "Jumtukaayi",
    enseignant: "Jàngalekat",
    choisirLangue: "Làkk",
    navigationPrincipale: "Doxalinu dal bi",
    modeClair: "Tëral melokaan bu leer",
    modeSombre: "Tëral melokaan bu lëndëm",
    deconnexion: "Génn",
    connexionGithub: "Dugg ci GitHub",
    connexionCours: "Mi ngi dugg...",
    connexionEtudiant: "Duggug taalibe ci GitHub :",
    pseudoGithub: "Sa turu GitHub (misal: papi343)",
    nomComplet: "Sa tur ak sa sant (bu la neexee)",
    continuer: "Jall",
    fermer: "Tëj",
    erreurGithub: "Mëneesul seet configuration GitHub bi. Jéemaatal.",
    erreurIdentifiant: "Bindal sa turu GitHub.",
    erreurConnexion: "Dugg bi antuwul. Jéemaatal.",
    apprentissage: "NDIMBALU JÀNG AK XEL MU DOOLE",
    titreAccueil: "Xam sa kod.",
    sousTitreAccueil: "Wone li nga xam.",
    descriptionAccueil:
      "CodeCheck dafay seet sa liggéeyu kod, nattal ko ak test yi, te dimbali la nga wone li nga xam ci kod bi.",
    commencer: "Tambali yónnee →",
    analyseCode: "Seet kod bi",
    descriptionAnalyse: "Test yi dañuy natt sa porogaraam.",
    questionsCiblees: "Laaj yi",
    descriptionQuestions: "Leeral ni sa kod di doxee.",
    rapportDetaille: "Rapoor bu leer",
    descriptionRapport: "Xool sa njureef yi ak li nga man a gënal.",
    soumettreTravail: "Yónnee sa liggéey",
    descriptionSoumission:
      "Dugal sa xibaar ngir tambali seet sa devoir.",
    identifiantTP: "Turu devoir bi",
    exempleTP: "Misal: tp1",
    nomEtudiant: "Turu taalibe bi",
    exempleNom: "Misal: Aminata Diallo",
    urlDepot: "Adreesu dépôt GitHub",
    aideDepot:
      "Dugal adreesu sa dépôt GitHub walla tann benn ci yi nekk ci suuf.",
    choisirDepot: "Walla tann benn ci sa dépôt GitHub yu ñépp man a gis...",
    champsObligatoires: "Fàllal bépp barab bu war.",
    envoiCours: "Mi ngi yónnee...",
    soumettreMonTP: "Yónnee sama devoir",
    erreurServeur:
      "Mëneesul jokkoo ak serveur bi. Seetal ndax backend bi dox na.",
    piedPage: "Porose Hackathon Agents IA ISI",
    connexionRequiseSoumission: "Danga war a dugg ci GitHub ngir yónnee TP",
    explicationConnexionSoumission:
      "Duggal ak sa kont GitHub ngir xam sa liggéey, gis sa dépôt yi te aar sa natt.",
    pageIntrouvable: "Gisuñu xët wi",
    descriptionPageIntrouvable: "Xët wi nga seet amul.",
    retourAccueil: "Dellusi ci dal bi",
    depotSelectionne: "Dépôt bi ñu tann",
  },
} as const;

type Langue = keyof typeof traductions;

function obtenirLangue(langue?: string): Langue {
  if (langue?.startsWith("en")) return "en";
  if (langue?.startsWith("wo")) return "wo";
  return "fr";
}

function lireThemeEnregistre(): "dark" | "light" {
  try {
    return localStorage.getItem("codecheck-theme") === "light"
      ? "light"
      : "dark";
  } catch {
    return "dark";
  }
}

/* =========================================================
   LAYOUT PRINCIPAL
========================================================= */

const UPLOAD_SKIP_DIRS = new Set([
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

function filterSafeUploadFiles(files: File[]): File[] {
  return files.filter((file) => {
    const rel =
      (file as File & { webkitRelativePath?: string }).webkitRelativePath ||
      file.name;
    const parts = rel.replace(/\\/g, "/").split("/");
    return !parts.some((part) => UPLOAD_SKIP_DIRS.has(part));
  });
}

function Layout({ children }: { children: ReactNode }) {
  const { i18n } = useTranslation();

  const langue = obtenirLangue(i18n.resolvedLanguage || i18n.language);
  const texte = traductions[langue];

  const [theme, setTheme] = useState<"dark" | "light">(
    lireThemeEnregistre,
  );

  const {
    user,
    demoLoginOpen,
    setDemoLoginOpen,
    authNotice,
    setAuthNotice,
    openGithubAuth,
    signInGithubDemo,
    logout,
  } = useAuth();

  const [demoLogin, setDemoLogin] = useState("");
  const [demoName, setDemoName] = useState("");
  const [authError, setAuthError] = useState("");
  const [connexionEnCours, setConnexionEnCours] = useState(false);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;

    try {
      localStorage.setItem("codecheck-theme", theme);
    } catch {
      // Le thème reste appliqué même si le stockage local est indisponible.
    }
  }, [theme]);

  function changerTheme() {
    setTheme((themeActuel) =>
      themeActuel === "dark" ? "light" : "dark",
    );
  }

  function changerLangue(nouvelleLangue: Langue) {
    void i18n.changeLanguage(nouvelleLangue);

    try {
      localStorage.setItem("codecheck-langue", nouvelleLangue);
    } catch {
      // Le changement de langue reste actif pour la session.
    }
  }

  async function handleGithubClick() {
    if (connexionEnCours) return;
    if (demoLoginOpen) {
      setDemoLoginOpen(false);
      return;
    }
    setAuthError("");
    setConnexionEnCours(true);
    try {
      await openGithubAuth();
    } finally {
      setConnexionEnCours(false);
    }
  }

  async function handleDemoSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();

    if (connexionEnCours) return;

    setAuthError("");

    const identifiant = demoLogin.trim();

    if (!identifiant) {
      setAuthError(texte.erreurIdentifiant);
      return;
    }

    setConnexionEnCours(true);

    try {
      await signInGithubDemo(
        identifiant,
        demoName.trim() || undefined,
      );

      setDemoLoginOpen(false);
      setDemoLogin("");
      setDemoName("");
    } catch (err) {
      setAuthError(
        err instanceof Error ? err.message : texte.erreurConnexion,
      );
    } finally {
      setConnexionEnCours(false);
    }
  }

  function fermerConnexionDemo() {
    if (connexionEnCours) return;

    setDemoLoginOpen(false);
    setAuthError("");
    setAuthNotice("");
  }

  return (
    <>
      <header className="entete">
        <h2>
          <Link to="/" className="logo" translate="no">
            <strong>CodeCheck</strong>
          </Link>
        </h2>

        <nav
          aria-label={texte.navigationPrincipale}
          style={{
            display: "flex",
            alignItems: "center",
            flexWrap: "wrap",
            gap: "12px",
          }}
        >
          <Link to="/">{texte.accueil}</Link>

          <Link to="/#soumission">{texte.soumettreTP}</Link>

          <Link to="/audit-projet">Audit Projet</Link>
          <Link to="/applications">{texte.applications}</Link>

          {user?.role !== "student" && (
            <Link to="/enseignant">{texte.enseignant}</Link>
          )}

          <label
            htmlFor="codecheck-langue"
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "5px",
              color: "var(--texte)",
              fontSize: "13px",
            }}
          >
            <Globe size={16} />
            <span className="sr-only">{texte.choisirLangue}</span>
          </label>

          <select
            id="codecheck-langue"
            value={langue}
            onChange={(e) => changerLangue(e.target.value as Langue)}
            aria-label={texte.choisirLangue}
            style={{
              padding: "7px 9px",
              border: "1px solid var(--bordure)",
              borderRadius: "8px",
              background: "var(--fond-secondaire)",
              color: "var(--texte)",
              cursor: "pointer",
              maxWidth: "150px",
            }}
          >
            <option value="fr">🇫🇷 Français</option>
            <option value="en">🇬🇧 English</option>
            <option value="wo">🇸🇳 Wolof</option>
          </select>

          <button
            type="button"
            className="bouton-theme"
            onClick={changerTheme}
            aria-label={theme === "dark" ? texte.modeClair : texte.modeSombre}
            title={theme === "dark" ? texte.modeClair : texte.modeSombre}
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
                {texte.deconnexion}
              </button>
            </span>
          ) : (
            <button
              type="button"
              className="bouton-connexion"
              style={{ padding: "8px 14px", fontSize: "14px" }}
              onClick={handleGithubClick}
              aria-expanded={demoLoginOpen}
              aria-controls="connexion-demo"
              disabled={connexionEnCours}
            >
              {connexionEnCours
                ? texte.connexionCours
                : texte.connexionGithub}
            </button>
          )}
        </nav>
      </header>

      {authNotice && !user && (
        <div
          role="alert"
          style={{
            background: "rgba(239, 68, 68, 0.14)",
            borderBottom: "1px solid rgba(239, 68, 68, 0.4)",
            color: "#fca5a5",
            padding: "10px 8%",
            fontSize: "13.5px",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "12px",
          }}
        >
          <span>{authNotice}</span>
          <button
            type="button"
            onClick={() => setAuthNotice("")}
            style={{
              background: "transparent",
              border: "none",
              color: "#fca5a5",
              cursor: "pointer",
              fontWeight: 700,
            }}
          >
            ✕
          </button>
        </div>
      )}

      {demoLoginOpen && !user && (
        <section
          id="connexion-demo"
          aria-label={texte.connexionEtudiant}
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
            <span
              style={{
                fontSize: "13px",
                color: "var(--texte-secondaire)",
              }}
            >
              {texte.connexionEtudiant}
            </span>

            <input
              type="text"
              name="github-login"
              placeholder={texte.pseudoGithub}
              value={demoLogin}
              onChange={(e) => setDemoLogin(e.target.value)}
              disabled={connexionEnCours}
              autoComplete="username"
              aria-label={texte.pseudoGithub}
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
              name="full-name"
              placeholder={texte.nomComplet}
              value={demoName}
              onChange={(e) => setDemoName(e.target.value)}
              disabled={connexionEnCours}
              autoComplete="name"
              aria-label={texte.nomComplet}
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
              disabled={connexionEnCours}
            >
              {connexionEnCours ? texte.connexionCours : texte.continuer}
            </button>

            <button
              type="button"
              onClick={fermerConnexionDemo}
              disabled={connexionEnCours}
              style={{
                background: "var(--verre)",
                color: "var(--texte)",
                border: "1px solid var(--bordure)",
                borderRadius: "8px",
                padding: "8px 12px",
                cursor: connexionEnCours ? "not-allowed" : "pointer",
                fontSize: "13px",
              }}
            >
              {texte.fermer}
            </button>

            {authError && (
              <span
                role="alert"
                aria-live="assertive"
                style={{
                  color: "#f87171",
                  fontSize: "13px",
                  width: "100%",
                  textAlign: "right",
                }}
              >
                {authError}
              </span>
            )}
          </form>
        </section>
      )}

      {children}
    </>
  );
}

/* =========================================================
   PAGE D'ACCUEIL ET SOUMISSION D'UN TP
========================================================= */

function AccueilPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const { i18n } = useTranslation();

  const langue = obtenirLangue(i18n.resolvedLanguage || i18n.language);
  const texte = traductions[langue];

  const tpFromLink = searchParams.get("tp") || "";
  const { user, openGithubAuth } = useAuth();

  const [assignments, setAssignments] = useState<AssignmentOut[]>([]);
  const [repos, setRepos] = useState<GithubRepoItem[]>([]);
  const [statut, setStatut] = useState("");
  const [assignmentId, setAssignmentId] = useState(tpFromLink || "tp1");
  const [studentName, setStudentName] = useState("");
  const [repoUrl, setRepoUrl] = useState("");
  const [sourceMode, setSourceMode] = useState<"github" | "upload">("github");
  const [uploadFiles, setUploadFiles] = useState<File[]>([]);
  const [erreur, setErreur] = useState("");
  const [chargement, setChargement] = useState(false);

  // B62 / A79 : defilement fluide vers #soumission via React Router <Link to="/#soumission"> avec cleanup
  useEffect(() => {
    if (location.hash === "#soumission") {
      const timerId = window.setTimeout(() => {
        document.getElementById("soumission")?.scrollIntoView({ behavior: "smooth" });
      }, 50);
      return () => window.clearTimeout(timerId);
    }
  }, [location.hash]);

  useEffect(() => {
    let actif = true;

    listAssignments()
      .then((list) => {
        if (!actif) return;

        setAssignments(list);

        setAssignmentId((identifiantActuel) => {
          if (tpFromLink && list.some((tp) => tp.id === tpFromLink)) {
            return tpFromLink;
          }

          if (list.some((tp) => tp.id === identifiantActuel)) {
            return identifiantActuel;
          }

          return list.length > 0 ? list[0].id : identifiantActuel;
        });
      })
      .catch(() => {
        // Le TP peut être saisi manuellement si le serveur est indisponible.
      });

    return () => {
      actif = false;
    };
  }, [tpFromLink]);

  useEffect(() => {
    let actif = true;

    // B33 : reinitialise le nom d'etudiant et les depots des que le compte change ou se deconnecte
    setStudentName(user?.role === "student" ? user.full_name : "");

    if (user?.role === "student") {
      getGithubRepos()
        .then((listeRepos) => {
          if (actif) setRepos(listeRepos);
        })
        .catch(() => {
          if (actif) setRepos([]);
        });
    } else {
      setRepos([]);
    }

    return () => {
      actif = false;
    };
  }, [user?.id, user?.role, user?.full_name]);

  async function gererSoumission(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();

    if (chargement) return;

    setErreur("");
    setStatut("");

    const identifiantTP = assignmentId.trim();
    const nomEtudiant = studentName.trim();
    const adresseDepot = repoUrl.trim();

    if (!identifiantTP || !nomEtudiant) {
      setErreur(texte.champsObligatoires);
      return;
    }

    if (sourceMode === "github" && !adresseDepot) {
      setErreur(texte.champsObligatoires);
      return;
    }

    if (sourceMode === "upload" && uploadFiles.length === 0) {
      setErreur("Sélectionnez un dossier local ou une archive .zip à importer.");
      return;
    }

    setChargement(true);

    try {
      const resultat =
        sourceMode === "upload"
          ? await uploadSubmission({
              assignment_id: identifiantTP,
              student_name: nomEtudiant,
              files: uploadFiles,
            })
          : await createSubmission({
              assignment_id: identifiantTP,
              student_name: nomEtudiant,
              repo_url: adresseDepot,
            });

      setStatut(resultat.status);
      setLastSubmissionId(resultat.submission_id);

      navigate(`/suivi/${resultat.submission_id}`);
    } catch (err) {
      console.error("Erreur lors de la soumission du TP :", err);

      setErreur(
        err instanceof Error ? err.message : texte.erreurServeur,
      );
    } finally {
      setChargement(false);
    }
  }

  return (
    <div className="application">
      <main id="accueil" className="accueil">
        <p className="etiquette">{texte.apprentissage}</p>

        <h1>
          {texte.titreAccueil}
          <br />
          <span>{texte.sousTitreAccueil}</span>
        </h1>

        <p className="description">{texte.descriptionAccueil}</p>

        <a className="bouton-principal" href="#soumission">
          {texte.commencer}
        </a>

        <div className="informations">
          <div>
            <strong>01</strong>
            <h3>{texte.analyseCode}</h3>
            <p>{texte.descriptionAnalyse}</p>
          </div>

          <div>
            <strong>02</strong>
            <h3>{texte.questionsCiblees}</h3>
            <p>{texte.descriptionQuestions}</p>
          </div>

          <div>
            <strong>03</strong>
            <h3>{texte.rapportDetaille}</h3>
            <p>{texte.descriptionRapport}</p>
          </div>
        </div>

        <section
          id="soumission"
          className="zone-soumission"
          aria-labelledby="titre-soumission"
        >
          <h2 id="titre-soumission">{texte.soumettreTravail}</h2>

          <p>{texte.descriptionSoumission}</p>

          {!user ? (
            <div
              style={{
                padding: "24px",
                borderRadius: "14px",
                border: "1px solid var(--bordure)",
                background: "var(--fond-secondaire)",
                textAlign: "left",
                display: "flex",
                flexDirection: "column",
                gap: "12px",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                <Lock size={20} strokeWidth={1.8} style={{ color: "var(--bleu-clair)" }} />
                <strong>{texte.connexionRequiseSoumission}</strong>
              </div>
              <p style={{ margin: 0, color: "var(--texte-secondaire)", fontSize: "14px" }}>
                {texte.explicationConnexionSoumission}
              </p>
              <div>
                <button
                  type="button"
                  className="bouton-principal"
                  style={{ border: "none", cursor: "pointer" }}
                  onClick={() => {
                    void openGithubAuth();
                  }}
                >
                  {texte.connexionGithub}
                </button>
              </div>
            </div>
          ) : (
            <form className="formulaire" onSubmit={gererSoumission}>
            <label htmlFor="assignment">{texte.identifiantTP}</label>

            {assignments.length > 0 ? (
              <select
                id="assignment"
                value={assignmentId}
                onChange={(e) => setAssignmentId(e.target.value)}
                required
                disabled={chargement}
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
                    {tp.id} — {tp.title} [{(tp.language || "python").toUpperCase()}] ({tp.class_code})
                  </option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                id="assignment"
                placeholder={texte.exempleTP}
                value={assignmentId}
                onChange={(e) => setAssignmentId(e.target.value)}
                required
                disabled={chargement}
              />
            )}

            <label htmlFor="nom">{texte.nomEtudiant}</label>

            <input
              type="text"
              id="nom"
              name="student-name"
              placeholder={texte.exempleNom}
              value={studentName}
              onChange={(e) => setStudentName(e.target.value)}
              autoComplete="name"
              required
              disabled={chargement}
            />

            <div style={{ display: "flex", gap: "8px", marginTop: "6px" }}>
              <button
                type="button"
                onClick={() => setSourceMode("github")}
                style={{
                  flex: 1,
                  padding: "9px 12px",
                  borderRadius: "8px",
                  border: sourceMode === "github" ? "1.5px solid var(--bleu)" : "1px solid var(--bordure)",
                  background: sourceMode === "github" ? "rgba(38, 132, 255, 0.16)" : "var(--fond-secondaire)",
                  color: sourceMode === "github" ? "var(--bleu-clair)" : "var(--texte-secondaire)",
                  fontWeight: 600,
                  cursor: "pointer",
                }}
              >
                Dépôt GitHub
              </button>
              <button
                type="button"
                onClick={() => setSourceMode("upload")}
                style={{
                  flex: 1,
                  padding: "9px 12px",
                  borderRadius: "8px",
                  border: sourceMode === "upload" ? "1.5px solid var(--bleu)" : "1px solid var(--bordure)",
                  background: sourceMode === "upload" ? "rgba(38, 132, 255, 0.16)" : "var(--fond-secondaire)",
                  color: sourceMode === "upload" ? "var(--bleu-clair)" : "var(--texte-secondaire)",
                  fontWeight: 600,
                  cursor: "pointer",
                }}
              >
                Importer un dossier / .zip
              </button>
            </div>

            {sourceMode === "github" ? (
              <>
                <label htmlFor="repo">{texte.urlDepot}</label>

                <input
                  type="url"
                  id="repo"
                  name="repository-url"
                  placeholder="https://github.com/nom/projet"
                  value={repoUrl}
                  onChange={(e) => setRepoUrl(e.target.value)}
                  required
                  disabled={chargement}
                  aria-describedby="repo-aide"
                />

                <p
                  id="repo-aide"
                  style={{
                    color: "var(--texte-secondaire)",
                    fontSize: "13px",
                    marginTop: "-4px",
                  }}
                >
                  {texte.aideDepot}
                </p>

                {repos.length > 0 && (
                  <select
                    aria-label={texte.choisirDepot}
                    value=""
                    onChange={(e) => {
                      if (e.target.value) setRepoUrl(e.target.value);
                    }}
                    disabled={chargement}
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
                    <option value="">{texte.choisirDepot}</option>

                    {repos.map((repo) => (
                      <option key={repo.full_name} value={repo.html_url}>
                        {repo.full_name}
                        {repo.language ? ` (${repo.language})` : ""}
                      </option>
                    ))}
                  </select>
                )}
              </>
            ) : (
              <div
                style={{
                  padding: "14px",
                  borderRadius: "10px",
                  border: "1.5px dashed var(--bordure)",
                  background: "var(--fond-secondaire)",
                  display: "flex",
                  flexDirection: "column",
                  gap: "10px",
                }}
              >
                <label style={{ fontWeight: 600 }}>
                  Importer un dossier de projet ou une archive .zip
                </label>
                <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
                  <label
                    style={{
                      padding: "8px 12px",
                      borderRadius: "8px",
                      border: "1px solid var(--bleu)",
                      background: "rgba(38, 132, 255, 0.14)",
                      color: "var(--bleu-clair)",
                      fontSize: "13px",
                      fontWeight: 600,
                      cursor: "pointer",
                    }}
                  >
                    Choisir un dossier
                      <input
                        type="file"
                        multiple
                        style={{ display: "none" }}
                        webkitdirectory=""
                        onChange={(e) => {
                          setUploadFiles(
                            filterSafeUploadFiles(Array.from(e.target.files || []))
                          );
                          e.target.value = "";
                        }}
                        disabled={chargement}
                      />
                    </label>
                    <label
                      style={{
                        padding: "8px 12px",
                        borderRadius: "8px",
                        border: "1px solid var(--bordure)",
                        background: "var(--fond)",
                        color: "var(--texte)",
                        fontSize: "13px",
                        fontWeight: 600,
                        cursor: "pointer",
                      }}
                    >
                      Choisir un .zip
                      <input
                        type="file"
                        accept=".zip"
                        style={{ display: "none" }}
                        onChange={(e) => {
                          setUploadFiles(Array.from(e.target.files || []));
                          e.target.value = "";
                        }}
                        disabled={chargement}
                      />
                  </label>
                </div>
                <small style={{ color: "var(--texte-secondaire)" }}>
                  Anti-ZipSlip, anti-symlinks et anti-ZipBomb actifs (max 150 fichiers / 40 Mo).
                </small>
                {uploadFiles.length > 0 && (
                  <small style={{ color: "#4ade80", fontWeight: 600 }}>
                    {uploadFiles.length} fichier(s) prêt(s) à être envoyé(s).
                  </small>
                )}
              </div>
            )}

            <button
              type="submit"
              className="bouton-principal"
              disabled={chargement}
              aria-busy={chargement}
            >
              {chargement ? texte.envoiCours : texte.soumettreMonTP}
            </button>
          </form>
          )}

          {erreur && (
            <p
              role="alert"
              aria-live="assertive"
              className="message-erreur"
              style={{
                color: "#f87171",
                marginTop: "14px",
                fontWeight: 600,
              }}
            >
              {erreur}
            </p>
          )}

          {statut && (
            <div role="status" aria-live="polite">
              <SuiviAnalyse statut={statut} />
            </div>
          )}
        </section>
      </main>

      <footer>
        © {new Date().getFullYear()} CodeCheck — {texte.piedPage}
      </footer>
    </div>
  );
}

/* =========================================================
   PAGE INTROUVABLE
========================================================= */

function PageIntrouvable() {
  const { i18n } = useTranslation();
  const langue = obtenirLangue(i18n.resolvedLanguage || i18n.language);
  const texte = traductions[langue];

  return (
    <main className="accueil">
      <h1>{texte.pageIntrouvable}</h1>
      <p>{texte.descriptionPageIntrouvable}</p>

      <Link to="/" className="bouton-principal">
        {texte.retourAccueil}
      </Link>
    </main>
  );
}

/* =========================================================
   ROUTES DE L'APPLICATION
========================================================= */

function TuteurRouteWrapper() {
  const { submissionId = "" } = useParams<{ submissionId?: string }>();
  return <TuteurIAPage key={submissionId || "locked"} />;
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
          path="/tuteur/:submissionId"
          element={
            <Layout>
              <TuteurRouteWrapper />
            </Layout>
          }
        />

        <Route
          path="/outils-ia/tuteur"
          element={
            <Layout>
              <TuteurRouteWrapper />
            </Layout>
          }
        />

        <Route
          path="/audit-projet"
          element={
            <Layout>
              <AuditProjetPage />
            </Layout>
          }
        />

        <Route
          path="/applications"
          element={
            <Layout>
              <ApplicationsPage />
            </Layout>
          }
        />

        <Route
          path="*"
          element={
            <Layout>
              <PageIntrouvable />
            </Layout>
          }
        />
      </Routes>
    </AuthProvider>
  );
}

export default App;
