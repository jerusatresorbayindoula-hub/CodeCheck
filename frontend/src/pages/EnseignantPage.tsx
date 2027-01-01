
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import {
  Activity,
  AlertTriangle,
  Check,
  CheckCircle2,
  Clock,
  Code2,
  Download,
  FileBarChart2,
  FileText,
  FolderOpen,
  GraduationCap,
  Loader2,
  LogOut,
  Package,
  Plus,
  RefreshCw,
  Share2,
} from "lucide-react";

import {
  downloadClassAnalyticsCsv,
  getClassAnalytics,
  listAssignments,
  listSubmissions,
  rebuildAssignmentImage,
} from "../api/client";
import CodeInspectorModal from "../components/CodeInspectorModal";
import LLMStatusBadge from "../components/LLMStatusBadge";
import SkillsHeatmapPanel from "../components/SkillsHeatmapPanel";
import { useAuth } from "../context/AuthContext";
import type {
  AssignmentOut,
  ClassAnalyticsResponse,
  SubmissionListItem,
} from "../types/api";
import "./EnseignantPage.css";

type Langue = "fr" | "en" | "wo";

const traductions = {
  fr: {
    titre: "Espace enseignant",
    etiquette: "CODECHECK · ESPACE PÉDAGOGIQUE",
    introduction:
      "Consultez les travaux soumis dans vos classes, inspectez le code cloné des étudiants, même en cas d'échec d'exécution, et validez les décisions finales.",
    connexion: "Connexion enseignant",
    inscription: "Créer un compte enseignant",
    accesClasses:
      "Chaque enseignant accède uniquement aux TP et soumissions de ses propres classes.",
    creerCompte: "Créer un compte →",
    dejaInscrit: "← Déjà inscrit ? Connexion",
    nom: "Nom complet",
    exempleNom: "Ex. : Prof. Ndiaye",
    codeInvitation: "Code d'invitation enseignant",
    invitationPlaceholder: "Code fourni par l'établissement",
    codeClasse: "Code de classe (ex. L3GL-ISI)",
    classePlaceholder: "Ex. : M1GL-ISI",
    email: "Email",
    motDePasse: "Mot de passe",
    connexionEnCours: "Connexion...",
    seConnecter: "Se connecter à l'espace enseignant",
    creerMonCompte: "Créer mon compte enseignant",
    bienvenue: "Bienvenue",
    classesGerees: "Classes gérées",
    messageBienvenue:
      "Retrouvez ici les soumissions et rapports de vos étudiants.",
    deconnexion: "Déconnexion",
    travaux: "Travaux soumis",
    dansClasses: "Dans vos classes",
    analyses: "Analyses en cours",
    fileSandbox: "En file ou sandbox",
    rapports: "Rapports disponibles",
    validation: "Prêts pour validation",
    dernieresSoumissions: "Dernières soumissions",
    descriptionSoumissions:
      "Filtrez par TP, ouvrez un rapport ou inspectez directement le code cloné de chaque étudiant.",
    tousTps: "Tous mes TP",
    actualisation: "Actualisation...",
    rendu: "rendu(s)",
    lienCopie: "Lien étudiant copié",
    partager: "Partager le lien",
    imageDocker: "Image Docker du TP :",
    buildEnCours: "Build en cours...",
    imagePrete: "Image prête",
    echecBuild: "Échec du build",
    vueClasse: "Vue de classe — Cas les plus souvent ratés",
    moyenne: "Moyenne",
    orauxConseilles: "oral(aux) conseillé(s)",
    echec: "échec(s)",
    etudiant: "Étudiant",
    tpClasse: "TP / Classe",
    date: "Date",
    tests: "Tests",
    score: "Score",
    statutSignal: "Statut / Signal",
    actions: "Actions",
    aucuneSoumission: "Aucune soumission à afficher",
    travauxApparaitront:
      "Les travaux soumis par vos étudiants apparaîtront ici automatiquement.",
    echecExecution: "Échec d'exécution",
    ecartComprehension: "Écart de compréhension",
    inspecter: "Inspecter le code",
    inspecterTitre: "Inspecter manuellement le code cloné",
    rapport: "Rapport",
    accesRapide: "Accès rapide",
    creerTp: "Créer un TP",
    creerTpDescription:
      "Préparez un nouvel exercice et ses dépendances Docker.",
    suivreAnalyse: "Suivre une analyse",
    suivreDescription: "Consultez la dernière analyse en cours.",
    dernierRapport: "Dernier rapport",
    rapportDescription: "Ouvrez le dernier rapport consulté.",
    retour: "← Retour à l'accueil",
    erreurSoumissions: "Impossible de charger les soumissions.",
    erreurAuthentification: "Échec de l'authentification.",
    statutQueued: "En attente",
    statutTesting: "Tests en cours",
    statutAnalyzing: "Analyse en cours",
    statutReady: "Terminé",
    statutFailed: "Échec",
    statutUnknown: "Statut inconnu",
  },
  en: {
    titre: "Teacher dashboard",
    etiquette: "CODECHECK · TEACHER DASHBOARD",
    introduction:
      "Review assignments submitted by your classes, inspect students' cloned code even when execution fails, and validate final decisions.",
    connexion: "Teacher login",
    inscription: "Create a teacher account",
    accesClasses:
      "Each teacher can only access assignments and submissions from their own classes.",
    creerCompte: "Create an account →",
    dejaInscrit: "← Already registered? Log in",
    nom: "Full name",
    exempleNom: "E.g. Professor Ndiaye",
    codeInvitation: "Teacher invitation code",
    invitationPlaceholder: "Code provided by your institution",
    codeClasse: "Class code (e.g. L3GL-ISI)",
    classePlaceholder: "E.g. M1GL-ISI",
    email: "Email",
    motDePasse: "Password",
    connexionEnCours: "Signing in...",
    seConnecter: "Sign in to the teacher dashboard",
    creerMonCompte: "Create my teacher account",
    bienvenue: "Welcome",
    classesGerees: "Managed classes",
    messageBienvenue:
      "Find your students' submissions and reports here.",
    deconnexion: "Log out",
    travaux: "Submissions",
    dansClasses: "Across your classes",
    analyses: "Analyses in progress",
    fileSandbox: "Queued or running in sandbox",
    rapports: "Available reports",
    validation: "Ready for review",
    dernieresSoumissions: "Latest submissions",
    descriptionSoumissions:
      "Filter by assignment, open a report, or inspect each student's cloned code.",
    tousTps: "All my assignments",
    actualisation: "Refreshing...",
    rendu: "submission(s)",
    lienCopie: "Student link copied",
    partager: "Share link",
    imageDocker: "Assignment Docker image:",
    buildEnCours: "Building image...",
    imagePrete: "Image ready",
    echecBuild: "Build failed",
    vueClasse: "Class overview — Most frequently missed cases",
    moyenne: "Average",
    orauxConseilles: "recommended oral review(s)",
    echec: "failure(s)",
    etudiant: "Student",
    tpClasse: "Assignment / Class",
    date: "Date",
    tests: "Tests",
    score: "Score",
    statutSignal: "Status / Flag",
    actions: "Actions",
    aucuneSoumission: "No submissions to display",
    travauxApparaitront:
      "Your students' submissions will automatically appear here.",
    echecExecution: "Execution failed",
    ecartComprehension: "Understanding gap",
    inspecter: "Inspect code",
    inspecterTitre: "Manually inspect cloned code",
    rapport: "Report",
    accesRapide: "Quick access",
    creerTp: "Create an assignment",
    creerTpDescription:
      "Prepare a new exercise and its Docker dependencies.",
    suivreAnalyse: "Track an analysis",
    suivreDescription: "Check the latest analysis in progress.",
    dernierRapport: "Latest report",
    rapportDescription: "Open the most recently viewed report.",
    retour: "← Back to home",
    erreurSoumissions: "Unable to load submissions.",
    erreurAuthentification: "Authentication failed.",
    statutQueued: "Queued",
    statutTesting: "Testing",
    statutAnalyzing: "Analyzing",
    statutReady: "Completed",
    statutFailed: "Failed",
    statutUnknown: "Unknown status",
  },
  wo: {
    titre: "Espace jàngalekat",
    etiquette: "CODECHECK · ESPACE JÀNGALEKAT",
    introduction:
      "Seetal liggéey yi ñu yónnee ci seen klase yi, xool kodu jàngalekat yi, te dëggal dogal yi.",
    connexion: "Duggal jàngalekat",
    inscription: "Sos konto jàngalekat",
    accesClasses:
      "Jàngalekat bu nekk mën na seet liggéey yi ak yónnee yi ci ay klaseem rekk.",
    creerCompte: "Sos konto →",
    dejaInscrit: "← Am nga konto ba noppi? Duggal",
    nom: "Tur ak sant",
    exempleNom: "Misaal: Prof. Ndiaye",
    codeInvitation: "Kod bu ñu la woo",
    invitationPlaceholder: "Kod bu ekool bi la jox",
    codeClasse: "Kod bu klase bi",
    classePlaceholder: "Misaal: M1GL-ISI",
    email: "Email",
    motDePasse: "Baatu jàll",
    connexionEnCours: "Mi ngi duggal...",
    seConnecter: "Duggal ci espace jàngalekat",
    creerMonCompte: "Sos sama konto jàngalekat",
    bienvenue: "Dalal ak jàmm",
    classesGerees: "Klase yi nga saytu",
    messageBienvenue:
      "Seetal fii yónnee yi ak rapooru say jàngalekat.",
    deconnexion: "Génn",
    travaux: "Liggéey yi ñu yónnee",
    dansClasses: "Ci say klase",
    analyses: "Seetlu yi ci dox",
    fileSandbox: "Ci xaar walla sandbox",
    rapports: "Rapoor yi am",
    validation: "Ñu ngi xaar dëggal",
    dernieresSoumissions: "Yónnee yi mujj",
    descriptionSoumissions:
      "Tànn TP, ubbi rapoor, walla seetal kodu jàngalekat bi.",
    tousTps: "Samay TP yépp",
    actualisation: "Mi ngi yeesal...",
    rendu: "yónnee",
    lienCopie: "Lien bi ñu kopiye",
    partager: "Séddoo lien bi",
    imageDocker: "Image Docker bu TP bi:",
    buildEnCours: "Mi ngi defar image bi...",
    imagePrete: "Image bi pare na",
    echecBuild: "Defar image bi antuwul",
    vueClasse: "Xool klase — Li ñu gën a juum",
    moyenne: "Diggante",
    orauxConseilles: "waxtaan yu ñu digle",
    echec: "juum",
    etudiant: "Jàngalekat",
    tpClasse: "TP / Klase",
    date: "Bés",
    tests: "Teste yi",
    score: "Njariñ",
    statutSignal: "Nekkin / Màndarga",
    actions: "Jëf yi",
    aucuneSoumission: "Amul yónnee bu ñu wara wone",
    travauxApparaitront:
      "Yónnee yu say jàngalekat dinañu feeñ fii.",
    echecExecution: "Doxal bi antuwul",
    ecartComprehension: "Am na jafe-jafe ci xam-xam bi",
    inspecter: "Xool kod bi",
    inspecterTitre: "Seetal kod bi ci lu ñu defar",
    rapport: "Rapoor",
    accesRapide: "Yoon yu gaaw",
    creerTp: "Sos ab TP",
    creerTpDescription:
      "Waajal ab njàngat bu bees ak Docker.",
    suivreAnalyse: "Toppatoo seetlu",
    suivreDescription: "Seetal seetlu bi ci dox.",
    dernierRapport: "Rapoor bu mujj",
    rapportDescription: "Ubbi rapoor bi nga seetoon mujj.",
    retour: "← Dellu ci dal bi",
    erreurSoumissions: "Mënul a yeb yónnee yi.",
    erreurAuthentification: "Duggal bi antuwul.",
    statutQueued: "Mi ngi xaar",
    statutTesting: "Teste yi ci dox",
    statutAnalyzing: "Seetlu bi ci dox",
    statutReady: "Jeex na",
    statutFailed: "Antuwul",
    statutUnknown: "Nekkin bu ñu xamul",
  },
} as const;

function formatDate(iso: string, langue: Langue): string {
  try {
    const locale =
      langue === "en" ? "en-GB" : langue === "wo" ? "fr-FR" : "fr-FR";

    return new Date(iso).toLocaleString(locale, {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

function EnseignantPage() {
  const { i18n } = useTranslation();

  const langue: Langue =
    i18n.resolvedLanguage === "en" || i18n.resolvedLanguage === "wo"
      ? i18n.resolvedLanguage
      : "fr";

  const t = traductions[langue];

  const { user, signInTeacher, signUpTeacher, logout } = useAuth();
  const isTeacher = user?.role === "teacher";

  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [classCode, setClassCode] = useState("");
  const [authError, setAuthError] = useState("");
  const [authLoading, setAuthLoading] = useState(false);

  const [assignments, setAssignments] = useState<AssignmentOut[]>([]);
  const [selectedTp, setSelectedTp] = useState("");
  const [copiedTpLink, setCopiedTpLink] = useState("");
  const [exportingCsv, setExportingCsv] = useState(false);
  const [submissions, setSubmissions] = useState<SubmissionListItem[]>([]);
  const [classAnalytics, setClassAnalytics] =
    useState<ClassAnalyticsResponse | null>(null);
  const [loadingData, setLoadingData] = useState(false);
  const [dataError, setDataError] = useState("");
  const [inspectSubmissionId, setInspectSubmissionId] = useState<string | null>(
    null
  );
  const [rebuildingImage, setRebuildingImage] = useState(false);
  const copyTimerRef = useRef<number | undefined>(undefined);
  const erreurSoumissionsRef = useRef<string>(t.erreurSoumissions);
  erreurSoumissionsRef.current = t.erreurSoumissions;

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== undefined) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  function copyStudentLink(tpId: string) {
    const url = `${window.location.origin}/?tp=${encodeURIComponent(tpId)}#soumission`;

    navigator.clipboard?.writeText(url).catch(() => {});
    setCopiedTpLink(url);
    if (copyTimerRef.current !== undefined) {
      window.clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = window.setTimeout(() => setCopiedTpLink(""), 4000);
  }

  async function handleRebuildImage(tpId: string) {
    if (rebuildingImage) return;
    setRebuildingImage(true);
    setDataError("");
    try {
      const updated = await rebuildAssignmentImage(tpId);
      setAssignments((prev) =>
        prev.map((tp) => (tp.id === updated.id ? updated : tp))
      );
    } catch (err) {
      setDataError(
        err instanceof Error
          ? err.message
          : "Impossible de relancer la construction de l'image Docker."
      );
    } finally {
      setRebuildingImage(false);
    }
  }

  async function handleExportCsv() {
    setExportingCsv(true);
    setDataError("");
    try {
      await downloadClassAnalyticsCsv(selectedTp || undefined);
    } catch (err) {
      setDataError(
        err instanceof Error ? err.message : "Impossible d'exporter le CSV."
      );
    } finally {
      setExportingCsv(false);
    }
  }

  // B33 : nettoie les donnees et filtres en cas de deconnexion ou changement de compte prof
  useEffect(() => {
    setSelectedTp("");
    setAssignments([]);
    setSubmissions([]);
    setClassAnalytics(null);
    setInspectSubmissionId(null);
    setDataError("");
  }, [user?.id, isTeacher]);

  useEffect(() => {
    if (!isTeacher) return;

    let cancelled = false;
    setLoadingData(true);
    setDataError("");

    Promise.all([
      listAssignments({ mine_only: true }),
      listSubmissions(selectedTp ? { assignment_id: selectedTp } : undefined),
      getClassAnalytics(selectedTp || undefined).catch(() => null),
    ])
      .then(([tps, subs, analytics]) => {
        if (cancelled) return;
        setAssignments(tps);
        setSubmissions(subs);
        setClassAnalytics(analytics);
      })
      .catch((err) => {
        if (cancelled) return;
        setDataError(
          err instanceof Error ? err.message : erreurSoumissionsRef.current
        );
      })
      .finally(() => {
        if (!cancelled) setLoadingData(false);
      });

    return () => {
      cancelled = true;
    };
  }, [isTeacher, user?.id, selectedTp]);

  async function handleAuthSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setAuthError("");
    setAuthLoading(true);

    try {
      if (mode === "login") {
        await signInTeacher(email.trim(), password);
      } else {
        await signUpTeacher({
          full_name: fullName.trim(),
          email: email.trim(),
          password,
          invite_code: inviteCode.trim(),
          class_code: classCode.trim() || undefined,
        });
      }
    } catch (err) {
      setAuthError(
        err instanceof Error ? err.message : t.erreurAuthentification
      );
    } finally {
      setAuthLoading(false);
    }
  }

  const totalCount = submissions.length;

  const runningCount = submissions.filter(
    (s) =>
      s.status === "queued" ||
      s.status === "testing" ||
      s.status === "analyzing"
  ).length;

  const readyCount = submissions.filter((s) => s.status === "ready").length;

  const activeAssignment =
    assignments.find((a) => a.id === selectedTp) || null;

  function traduireValidation(val: string | null | undefined): string {
    if (val === "approved") {
      return langue === "en" ? "Approved" : langue === "wo" ? "Nangu na" : "Validé";
    }
    if (val === "oral_review_needed") {
      return langue === "en" ? "Oral review" : langue === "wo" ? "Waxtaan" : "Oral demandé";
    }
    if (val === "adjusted") {
      return langue === "en" ? "Adjusted" : langue === "wo" ? "Soppi na" : "Note ajustée";
    }
    return val || "";
  }

  function traduireStatut(statut: string): string {
    const statuts: Record<string, string> = {
      queued: t.statutQueued,
      testing: t.statutTesting,
      analyzing: t.statutAnalyzing,
      ready: t.statutReady,
      failed: t.statutFailed,
    };

    return statuts[statut] || t.statutUnknown;
  }

  return (
    <main className="enseignant-page">
      <div className="enseignant-conteneur">
        <p className="enseignant-etiquette">{t.etiquette}</p>

        <h1>{t.titre}</h1>

        <p className="enseignant-introduction">{t.introduction}</p>

        {user?.role === "student" ? (
          <section className="enseignant-soumissions">
            <div style={{ display: "flex", flexDirection: "column", gap: "12px", maxWidth: "560px" }}>
              <h2 style={{ margin: 0, color: "#fca5a5" }}>Accès réservé aux enseignants</h2>
              <p style={{ margin: 0, color: "var(--texte-secondaire)", lineHeight: 1.6 }}>
                Vous êtes actuellement connecté avec un compte étudiant GitHub (
                <strong>@{user.github_login || user.full_name}</strong>). L'espace
                enseignant est automatiquement bloqué pour les comptes étudiants.
              </p>
              <div style={{ display: "flex", gap: "10px", flexWrap: "wrap", marginTop: "6px" }}>
                <Link to="/" className="enseignant-bouton-principal">
                  Retour à l'accueil étudiant
                </Link>
              </div>
            </div>
          </section>
        ) : !isTeacher ? (
          <section className="enseignant-soumissions">
            <div className="enseignant-section-entete">
              <div>
                <h2>{mode === "login" ? t.connexion : t.inscription}</h2>
                <p>{t.accesClasses}</p>
              </div>

              <button
                type="button"
                className="enseignant-badge"
                style={{ border: "none", cursor: "pointer" }}
                onClick={() => {
                  setMode(mode === "login" ? "register" : "login");
                  setAuthError("");
                }}
              >
                {mode === "login" ? t.creerCompte : t.dejaInscrit}
              </button>
            </div>

            <form
              onSubmit={handleAuthSubmit}
              style={{
                display: "flex",
                flexDirection: "column",
                gap: "12px",
                maxWidth: "480px",
              }}
            >
              {mode === "register" && (
                <>
                  <label style={{ fontWeight: 600, fontSize: "14px" }}>
                    {t.nom}
                  </label>
                  <input
                    type="text"
                    placeholder={t.exempleNom}
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    required
                    style={{
                      padding: "11px",
                      border: "1px solid var(--bordure)",
                      borderRadius: "8px",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                    }}
                  />

                  <label style={{ fontWeight: 600, fontSize: "14px" }}>
                    {t.codeInvitation}
                  </label>
                  <input
                    type="password"
                    placeholder={t.invitationPlaceholder}
                    value={inviteCode}
                    onChange={(e) => setInviteCode(e.target.value)}
                    required
                    style={{
                      padding: "11px",
                      border: "1px solid var(--bordure)",
                      borderRadius: "8px",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                    }}
                  />

                  <label style={{ fontWeight: 600, fontSize: "14px" }}>
                    {t.codeClasse}
                  </label>
                  <input
                    type="text"
                    placeholder={t.classePlaceholder}
                    value={classCode}
                    onChange={(e) => setClassCode(e.target.value)}
                    style={{
                      padding: "11px",
                      border: "1px solid var(--bordure)",
                      borderRadius: "8px",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                    }}
                  />
                </>
              )}

              <label style={{ fontWeight: 600, fontSize: "14px" }}>
                {t.email}
              </label>
              <input
                type="email"
                placeholder="prof@isi.sn"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                style={{
                  padding: "11px",
                  border: "1px solid var(--bordure)",
                  borderRadius: "8px",
                  background: "var(--fond-secondaire)",
                  color: "var(--texte)",
                }}
              />

              <label style={{ fontWeight: 600, fontSize: "14px" }}>
                {t.motDePasse}
              </label>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                style={{
                  padding: "11px",
                  border: "1px solid var(--bordure)",
                  borderRadius: "8px",
                  background: "var(--fond-secondaire)",
                  color: "var(--texte)",
                }}
              />

              {authError && (
                <p style={{ color: "#f87171", fontSize: "14px", margin: 0 }}>
                  {authError}
                </p>
              )}

              <button
                type="submit"
                className="bouton-principal"
                disabled={authLoading}
              >
                {authLoading
                  ? t.connexionEnCours
                  : mode === "login"
                    ? t.seConnecter
                    : t.creerMonCompte}
              </button>
            </form>
          </section>
        ) : (
          <>
            <section className="enseignant-bienvenue">
              <div>
                <h2>
                  {t.bienvenue}, {user.full_name}
                </h2>
                <p>
                  {user.classes.length > 0
                    ? `${t.classesGerees} : ${user.classes.map((c) => c.code).join(", ")}.`
                    : t.messageBienvenue}
                </p>
              </div>

              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "12px",
                }}
              >
                <LLMStatusBadge />

                <span className="enseignant-illustration">
                  <GraduationCap size={30} strokeWidth={1.7} />
                </span>

                <button
                  type="button"
                  onClick={logout}
                  style={{
                    padding: "8px 12px",
                    borderRadius: "8px",
                    border: "1px solid var(--bordure)",
                    background: "var(--fond-secondaire)",
                    color: "var(--texte)",
                    cursor: "pointer",
                    fontSize: "13px",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: "6px",
                  }}
                >
                  <LogOut size={14} />
                  {t.deconnexion}
                </button>
              </div>
            </section>

            <section className="enseignant-statistiques">
              <article className="enseignant-statistique">
                <span className="enseignant-stat-icone">
                  <FileText size={22} strokeWidth={1.8} />
                </span>
                <p className="enseignant-stat-label">{t.travaux}</p>
                <h2>{totalCount}</h2>
                <span>{t.dansClasses}</span>
              </article>

              <article className="enseignant-statistique">
                <span className="enseignant-stat-icone">
                  <Clock size={22} strokeWidth={1.8} />
                </span>
                <p className="enseignant-stat-label">{t.analyses}</p>
                <h2>{runningCount}</h2>
                <span>{t.fileSandbox}</span>
              </article>

              <article className="enseignant-statistique">
                <span className="enseignant-stat-icone">
                  <CheckCircle2 size={22} strokeWidth={1.8} />
                </span>
                <p className="enseignant-stat-label">{t.rapports}</p>
                <h2>{readyCount}</h2>
                <span>{t.validation}</span>
              </article>
            </section>

            <section className="enseignant-soumissions">
              <div className="enseignant-section-entete">
                <div>
                  <h2>{t.dernieresSoumissions}</h2>
                  <p>{t.descriptionSoumissions}</p>
                </div>

                <div
                  style={{
                    display: "flex",
                    gap: "10px",
                    alignItems: "center",
                    flexWrap: "wrap",
                  }}
                >
                  <select
                    aria-label={t.tpClasse}
                    value={selectedTp}
                    onChange={(e) => setSelectedTp(e.target.value)}
                    style={{
                      padding: "8px 12px",
                      border: "1px solid var(--bordure)",
                      borderRadius: "8px",
                      fontSize: "13px",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                    }}
                  >
                    <option value="">
                      {t.tousTps} ({assignments.length})
                    </option>
                    {assignments.map((tp) => (
                      <option key={tp.id} value={tp.id}>
                        {tp.id} [{(tp.language || "python").toUpperCase()}] ({tp.class_code})
                      </option>
                    ))}
                  </select>

                  {(selectedTp || assignments[0]?.id) && (
                    <button
                      type="button"
                      onClick={() =>
                        copyStudentLink(selectedTp || assignments[0].id)
                      }
                      style={{
                        padding: "8px 12px",
                        borderRadius: "8px",
                        border: "1px solid var(--bleu)",
                        background: "rgba(38, 132, 255, 0.14)",
                        color: "var(--bleu-clair)",
                        fontSize: "13px",
                        fontWeight: 600,
                        cursor: "pointer",
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "6px",
                      }}
                    >
                      {copiedTpLink ? (
                        <>
                          <Check size={14} /> {t.lienCopie}
                        </>
                      ) : (
                        <>
                          <Share2 size={14} /> {t.partager} (
                          {selectedTp || assignments[0].id})
                        </>
                      )}
                    </button>
                  )}

                  <button
                    type="button"
                    onClick={handleExportCsv}
                    disabled={exportingCsv}
                    style={{
                      padding: "8px 12px",
                      borderRadius: "8px",
                      border: "1px solid var(--bordure)",
                      background: "var(--fond-secondaire)",
                      color: "var(--texte)",
                      fontSize: "13px",
                      fontWeight: 600,
                      cursor: exportingCsv ? "wait" : "pointer",
                      display: "inline-flex",
                      alignItems: "center",
                      gap: "6px",
                    }}
                  >
                    <Download size={14} />
                    {exportingCsv
                      ? langue === "en"
                        ? "Exporting..."
                        : "Export..."
                      : langue === "en"
                        ? "Export CSV"
                        : langue === "wo"
                          ? "Yebbi CSV"
                          : "Exporter CSV"}
                  </button>

                  <span className="enseignant-badge">
                    {loadingData
                      ? t.actualisation
                      : `${totalCount} ${t.rendu}`}
                  </span>
                </div>
              </div>

              {activeAssignment && (
                <div
                  style={{
                    marginBottom: "14px",
                    padding: "10px 14px",
                    borderRadius: "10px",
                    border: "1px solid var(--bordure)",
                    background: "var(--fond-secondaire)",
                    fontSize: "13px",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "10px",
                    flexWrap: "wrap",
                  }}
                >
                  <span
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: "8px",
                      flexWrap: "wrap",
                    }}
                  >
                    <Package
                      size={15}
                      style={{ color: "var(--bleu-clair)" }}
                    />
                    <span
                      style={{
                        fontSize: "11px",
                        fontWeight: 700,
                        padding: "2px 7px",
                        borderRadius: "6px",
                        background: "rgba(38, 132, 255, 0.16)",
                        color: "var(--bleu-clair)",
                        border: "1px solid rgba(38, 132, 255, 0.35)",
                      }}
                    >
                      {(activeAssignment.language || "python").toUpperCase()}
                    </span>
                    <strong>{t.imageDocker}</strong>{" "}
                    <code>{activeAssignment.docker_image || "codecheck-runner:latest"}</code>
                    {activeAssignment.dependencies &&
                      activeAssignment.dependencies.length > 0 && (
                        <span>({activeAssignment.dependencies.join(", ")})</span>
                      )}
                  </span>

                  <div
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: "10px",
                      flexWrap: "wrap",
                    }}
                  >
                    <span
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "5px",
                        fontWeight: 600,
                        color:
                          activeAssignment.image_status === "ready"
                            ? "#4ade80"
                            : activeAssignment.image_status === "failed"
                              ? "#f87171"
                              : "var(--bleu-clair)",
                      }}
                    >
                      {activeAssignment.image_status === "building" && (
                        <>
                          <Loader2 size={14} /> {t.buildEnCours}
                        </>
                      )}
                      {activeAssignment.image_status === "ready" && (
                        <>
                          <CheckCircle2 size={14} /> {t.imagePrete}
                        </>
                      )}
                      {activeAssignment.image_status === "failed" && (
                        <>
                          <AlertTriangle size={14} /> {t.echecBuild}
                        </>
                      )}
                    </span>

                    {activeAssignment.image_status === "failed" && (
                      <button
                        type="button"
                        onClick={() => {
                          void handleRebuildImage(activeAssignment.id);
                        }}
                        disabled={rebuildingImage}
                        style={{
                          padding: "5px 10px",
                          borderRadius: "7px",
                          border: "1px solid rgba(239, 68, 68, 0.5)",
                          background: "rgba(239, 68, 68, 0.14)",
                          color: "#fca5a5",
                          fontSize: "12px",
                          fontWeight: 600,
                          cursor: rebuildingImage ? "wait" : "pointer",
                          display: "inline-flex",
                          alignItems: "center",
                          gap: "5px",
                        }}
                      >
                        <RefreshCw size={13} />
                        {rebuildingImage
                          ? langue === "en"
                            ? "Rebuilding..."
                            : "Reconstruction..."
                          : langue === "en"
                            ? "Rebuild image"
                            : "Reconstruire l'image"}
                      </button>
                    )}
                  </div>
                </div>
              )}

              {classAnalytics &&
                classAnalytics.most_missed_cases.length > 0 && (
                  <div
                    style={{
                      marginBottom: "16px",
                      padding: "14px 16px",
                      borderRadius: "10px",
                      border: "1px solid var(--bordure)",
                      background: "var(--fond-secondaire)",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        flexWrap: "wrap",
                        gap: "8px",
                        marginBottom: "8px",
                      }}
                    >
                      <strong style={{ fontSize: "14px" }}>
                        {t.vueClasse}
                      </strong>

                      <span
                        style={{
                          fontSize: "12px",
                          color: "var(--texte-secondaire)",
                        }}
                      >
                        {classAnalytics.average_score !== null &&
                        classAnalytics.average_score !== undefined
                          ? `${t.moyenne} : ${classAnalytics.average_score}/100 · `
                          : ""}
                        {classAnalytics.oral_review_recommended_count}{" "}
                        {t.orauxConseilles}
                      </span>
                    </div>

                    <div
                      style={{
                        display: "flex",
                        flexWrap: "wrap",
                        gap: "8px",
                      }}
                    >
                      {classAnalytics.most_missed_cases.map((item, idx) => (
                        <span
                          key={idx}
                          style={{
                            fontSize: "12px",
                            padding: "5px 10px",
                            borderRadius: "8px",
                            border: "1px solid var(--bordure)",
                            background: "var(--fond)",
                            color: "var(--texte)",
                          }}
                        >
                          <code>{item.case}</code> —{" "}
                          <strong style={{ color: "#f87171" }}>
                            {item.missed_count} {t.echec}
                          </strong>
                        </span>
                      ))}
                    </div>
                  </div>
                )}

              <SkillsHeatmapPanel assignmentId={selectedTp || undefined} langue={langue} />

              {dataError && (
                <p style={{ color: "#f87171", fontSize: "14px" }}>
                  {dataError}
                </p>
              )}

              <div className="enseignant-table-conteneur">
                <table className="enseignant-table">
                  <thead>
                    <tr>
                      <th>{t.etudiant}</th>
                      <th>{t.tpClasse}</th>
                      <th>{t.date}</th>
                      <th>{t.tests}</th>
                      <th>{t.score}</th>
                      <th>{t.statutSignal}</th>
                      <th>{t.actions}</th>
                    </tr>
                  </thead>

                  <tbody>
                    {submissions.length === 0 ? (
                      <tr>
                        <td
                          colSpan={7}
                          className="enseignant-table-vide"
                        >
                          <span>
                            <FolderOpen size={28} strokeWidth={1.6} />
                          </span>
                          <strong>{t.aucuneSoumission}</strong>
                          <p>{t.travauxApparaitront}</p>
                        </td>
                      </tr>
                    ) : (
                      submissions.map((sub) => (
                        <tr
                          key={sub.submission_id}
                          style={{
                            borderBottom: "1px solid var(--bordure)",
                          }}
                        >
                          <td
                            style={{ padding: "14px", fontWeight: 600 }}
                          >
                            {sub.student_name}
                          </td>

                          <td style={{ padding: "14px" }}>
                            {sub.assignment_id}
                            {(() => {
                              const tpLang = assignments.find(
                                (a) => a.id === sub.assignment_id
                              )?.language;
                              return tpLang ? (
                                <span
                                  style={{
                                    marginLeft: "6px",
                                    fontSize: "11px",
                                    fontWeight: 700,
                                    padding: "1px 6px",
                                    borderRadius: "5px",
                                    background: "rgba(38, 132, 255, 0.14)",
                                    color: "var(--bleu-clair)",
                                    border: "1px solid rgba(38, 132, 255, 0.3)",
                                  }}
                                >
                                  {tpLang.toUpperCase()}
                                </span>
                              ) : null;
                            })()}
                            {sub.class_code ? ` (${sub.class_code})` : ""}
                          </td>

                          <td
                            style={{
                              padding: "14px",
                              fontSize: "13px",
                              color: "var(--texte-secondaire)",
                            }}
                          >
                            {formatDate(sub.created_at, langue)}
                          </td>

                          <td style={{ padding: "14px" }}>
                            {sub.tests_passed} / {sub.tests_total}
                          </td>

                          <td
                            style={{
                              padding: "14px",
                              fontWeight: 700,
                              color: "var(--bleu-clair)",
                            }}
                          >
                            {sub.score_total !== null &&
                            sub.score_total !== undefined
                              ? `${sub.score_total} / 100`
                              : "--"}
                          </td>

                          <td style={{ padding: "14px" }}>
                            <div
                              style={{
                                display: "flex",
                                flexWrap: "wrap",
                                gap: "6px",
                                alignItems: "center",
                              }}
                            >
                              <span
                                className="enseignant-badge"
                                style={
                                  sub.status === "failed" ||
                                  sub.flags.includes(
                                    "tests_ok_but_low_understanding"
                                  )
                                    ? {
                                        background: "rgba(239, 68, 68, 0.16)",
                                        color: "#f87171",
                                      }
                                    : sub.status === "ready"
                                      ? {
                                          background:
                                            "rgba(34, 197, 94, 0.16)",
                                          color: "#4ade80",
                                        }
                                      : undefined
                                }
                              >
                                {sub.status === "failed"
                                  ? t.echecExecution
                                  : sub.flags.includes(
                                        "tests_ok_but_low_understanding"
                                      )
                                    ? t.ecartComprehension
                                    : sub.teacher_validation
                                      ? traduireValidation(sub.teacher_validation)
                                      : traduireStatut(sub.status)}
                              </span>
                              {sub.flags.includes("audit_correlation_signal") && (
                                <span
                                  className="enseignant-badge"
                                  title={
                                    langue === "en"
                                      ? "Autonomous Audit Mode correlation signal (review orally)"
                                      : "Signal contextuel Mode Audit préalable (à contextualiser à l'oral)"
                                  }
                                  style={{
                                    background: "rgba(251, 146, 60, 0.18)",
                                    color: "#fb923c",
                                    border: "1px solid rgba(251, 146, 60, 0.45)",
                                    display: "inline-flex",
                                    alignItems: "center",
                                    gap: "4px",
                                  }}
                                >
                                  <AlertTriangle size={12} />
                                  {langue === "en"
                                    ? "Audit signal"
                                    : langue === "wo"
                                      ? "Màndarga Audit"
                                      : "Signal Audit"}
                                </span>
                              )}
                            </div>
                          </td>

                          <td style={{ padding: "14px" }}>
                            <div
                              style={{
                                display: "flex",
                                alignItems: "center",
                                gap: "10px",
                                flexWrap: "wrap",
                              }}
                            >
                              <button
                                type="button"
                                onClick={() =>
                                  setInspectSubmissionId(sub.submission_id)
                                }
                                style={{
                                  padding: "6px 10px",
                                  borderRadius: "7px",
                                  border: "1px solid var(--bordure)",
                                  background: "var(--fond-secondaire)",
                                  color: "var(--texte)",
                                  fontSize: "12px",
                                  fontWeight: 600,
                                  cursor: "pointer",
                                  display: "inline-flex",
                                  alignItems: "center",
                                  gap: "5px",
                                }}
                                title={t.inspecterTitre}
                              >
                                <Code2 size={14} />
                                {t.inspecter}
                              </button>

                              <Link
                                to={`/rapport/${sub.submission_id}`}
                                style={{
                                  color: "var(--bleu-clair)",
                                  fontWeight: 600,
                                  fontSize: "13px",
                                  textDecoration: "none",
                                }}
                              >
                                {t.rapport} →
                              </Link>
                            </div>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="enseignant-actions">
              <h2>{t.accesRapide}</h2>

              <div className="enseignant-actions-grille">
                <Link to="/creer-tp" className="enseignant-action">
                  <span className="enseignant-action-icone">
                    <Plus size={20} strokeWidth={2} />
                  </span>
                  <div>
                    <h3>{t.creerTp}</h3>
                    <p>{t.creerTpDescription}</p>
                  </div>
                  <span className="enseignant-fleche">→</span>
                </Link>

                <Link to="/suivi" className="enseignant-action">
                  <span className="enseignant-action-icone">
                    <Activity size={20} strokeWidth={1.8} />
                  </span>
                  <div>
                    <h3>{t.suivreAnalyse}</h3>
                    <p>{t.suivreDescription}</p>
                  </div>
                  <span className="enseignant-fleche">→</span>
                </Link>

                <Link to="/rapport" className="enseignant-action">
                  <span className="enseignant-action-icone">
                    <FileBarChart2 size={20} strokeWidth={1.8} />
                  </span>
                  <div>
                    <h3>{t.dernierRapport}</h3>
                    <p>{t.rapportDescription}</p>
                  </div>
                  <span className="enseignant-fleche">→</span>
                </Link>
              </div>
            </section>
          </>
        )}

        <div className="enseignant-retour">
          <Link to="/">{t.retour}</Link>
        </div>
      </div>

      {isTeacher && (
        <CodeInspectorModal
          submissionId={inspectSubmissionId}
          onClose={() => setInspectSubmissionId(null)}
        />
      )}
    </main>
  );
}

export default EnseignantPage;
