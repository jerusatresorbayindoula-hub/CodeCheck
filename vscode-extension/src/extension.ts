import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import { CodeCheckApiClient, type UserProfile } from "./apiClient";
import { DebriefViewProvider } from "./debriefViewProvider";
import { CodeCheckDiagnostics } from "./diagnostics";
import { TypingTracker } from "./typingTracker";

// Alignement exact avec `backend/app/sandbox/upload_handler.py` (A09 / A82)
const SKIP_DIRS = new Set([
  ".git",
  "__pycache__",
  ".pytest_cache",
  "node_modules",
  ".venv",
  "venv",
  "env",
  "dist",
  "build",
  "target",
  ".dart_tool",
  "vendor",
  ".next",
  ".idea",
  ".vscode",
  "__MACOSX",
]);

const SKIP_FILES = new Set([
  "package-lock.json",
  "yarn.lock",
  "pnpm-lock.yaml",
  "poetry.lock",
  "cargo.lock",
  "composer.lock",
  "pubspec.lock",
  ".ds_store",
  "thumbs.db",
]);

const CODE_EXTS = new Set([
  ".py",
  ".js",
  ".mjs",
  ".cjs",
  ".jsx",
  ".ts",
  ".tsx",
  ".java",
  ".php",
  ".dart",
  ".rs",
]);

const ALLOWED_EXTS = new Set([
  ...CODE_EXTS,
  ".json",
  ".txt",
  ".md",
  ".yml",
  ".yaml",
  ".toml",
]);

const SAFE_SEGMENT_RE = /^[A-Za-z0-9._-]+$/;
const MAX_FILES = 150;
const MAX_FILE_BYTES = 1024 * 1024;
const MAX_TOTAL_BYTES = 40 * 1024 * 1024;
const LAST_SUBMISSION_STATE_KEY = "codecheck.lastSubmissionId";

interface CollectedWorkspaceFiles {
  files: Array<{ path: string; content: string }>;
  skippedInvalidNames: string[];
}

function collectWorkspaceSourceFiles(rootDir: string): CollectedWorkspaceFiles {
  const candidates: Array<{ rel: string; fullPath: string; isCode: boolean }> = [];
  const skippedInvalidNames: string[] = [];

  function walk(dir: string): void {
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    for (const entry of entries) {
      if (entry.isSymbolicLink()) continue;
      const fullPath = path.join(dir, entry.name);
      const rel = path.relative(rootDir, fullPath).replace(/\\/g, "/");
      const validSegment = entry.name !== "." && entry.name !== ".." && SAFE_SEGMENT_RE.test(entry.name);

      if (entry.isDirectory()) {
        if (SKIP_DIRS.has(entry.name)) continue;
        if (!validSegment) {
          skippedInvalidNames.push(`${rel}/`);
          continue;
        }
        walk(fullPath);
        continue;
      }
      if (!entry.isFile()) continue;
      if (SKIP_FILES.has(entry.name.toLowerCase())) continue;
      const ext = path.extname(entry.name).toLowerCase();
      if (!ALLOWED_EXTS.has(ext)) continue;
      if (!validSegment) {
        skippedInvalidNames.push(rel);
        continue;
      }
      candidates.push({ rel, fullPath, isCode: CODE_EXTS.has(ext) });
    }
  }

  walk(rootDir);

  // Priorise les fichiers de code source avant la doc/config, puis tri lexicographique deterministe (A82)
  candidates.sort((a, b) => {
    if (a.isCode !== b.isCode) return a.isCode ? -1 : 1;
    return a.rel < b.rel ? -1 : a.rel > b.rel ? 1 : 0;
  });

  const files: Array<{ path: string; content: string }> = [];
  let totalBytes = 0;
  for (const item of candidates) {
    if (files.length >= MAX_FILES) break;
    try {
      const stat = fs.statSync(item.fullPath);
      if (stat.size > MAX_FILE_BYTES) continue;
      const raw = fs.readFileSync(item.fullPath);
      if (raw.length > MAX_FILE_BYTES || raw.subarray(0, 1024).includes(0)) continue;
      if (totalBytes + raw.length > MAX_TOTAL_BYTES) continue;
      const content = raw.toString("utf8");
      totalBytes += Buffer.byteLength(content, "utf8");
      files.push({ path: item.rel, content });
    } catch {
      continue;
    }
  }

  return { files, skippedInvalidNames };
}

export async function activate(context: vscode.ExtensionContext): Promise<void> {
  const api = new CodeCheckApiClient(context.secrets);
  const diagnostics = new CodeCheckDiagnostics();
  const tracker = new TypingTracker(() =>
    vscode.workspace.getConfiguration("codecheck").get<number>("largePasteThreshold") || 80
  );

  const statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 100);
  statusBar.command = "codecheck.submitTp";
  statusBar.text = "$(shield) CodeCheck";
  statusBar.tooltip = "CodeCheck Companion — Cliquez pour soumettre votre TP";
  statusBar.show();

  const updateStatusBar = () => {
    const m = tracker.getLiveMetrics();
    if (m.active) {
      statusBar.text = `$(shield) CodeCheck · ${m.keystrokes} frappes (${m.pasteRatioPercent}% collage)`;
    } else {
      statusBar.text = "$(shield) CodeCheck : Démarrer / Soumettre";
    }
  };

  let sidebar: DebriefViewProvider;

  const applyAuthenticatedUser = async (nextUser: UserProfile): Promise<void> => {
    const prevUser = sidebar.getState().user;
    if (prevUser && prevUser.id !== nextUser.id) {
      // A64 : changement de compte sans logout -> reinitialise session, diagnostics et soumission
      tracker.clearSession();
      diagnostics.clear();
      await context.workspaceState.update(LAST_SUBMISSION_STATE_KEY, undefined);
      sidebar.updateState({
        user: nextUser,
        lastSubmissionId: null,
        debrief: null,
        chatHistory: [],
        errorMessage: null,
        metrics: tracker.getLiveMetrics(),
      });
      updateStatusBar();
    } else {
      sidebar.updateState({ user: nextUser, errorMessage: null });
    }
  };

  const authenticateWithJwtInput = async (promptText: string): Promise<boolean> => {
    const token = await vscode.window.showInputBox({
      prompt: promptText,
      password: true,
      ignoreFocusOut: true,
    });
    if (!token) return false;
    await api.setToken(token);
    try {
      const user = await api.getMe();
      await applyAuthenticatedUser(user);
      vscode.window.showInformationMessage(`CodeCheck : connecté en tant que ${user.full_name}.`);
      return true;
    } catch (err) {
      // A41 : ne jamais laisser un JWT invalide persiste dans SecretStorage
      await api.clearToken();
      throw err;
    }
  };

  const ensureLoggedIn = async (): Promise<boolean> => {
    const existing = await api.getToken();
    if (existing) {
      try {
        const user = await api.getMe();
        await applyAuthenticatedUser(user);
        return true;
      } catch {
        await api.clearToken();
      }
    }
    await handleLogin();
    return Boolean(await api.getToken());
  };

  const handleLogin = async (): Promise<void> => {
    const mode = await vscode.window.showQuickPick(
      [
        {
          label: "Connexion Étudiant GitHub (Démo / OAuth)",
          description: "Recommandé pour les étudiants",
          id: "github",
        },
        {
          label: "Connexion Enseignant (Email / Mot de passe)",
          description: "Réservé aux comptes enseignants",
          id: "email",
        },
        {
          label: "Coller un jeton JWT",
          description: "Jeton copié depuis la salle web CodeCheck",
          id: "jwt",
        },
      ],
      { placeHolder: "Comment souhaitez-vous vous connecter à CodeCheck ?" }
    );
    if (!mode) return;

    try {
      if (mode.id === "github") {
        const ghStatus = await api.getGithubAuthStatus();
        if (ghStatus.demo_auth_enabled) {
          const githubLogin = await vscode.window.showInputBox({
            prompt: "Identifiant GitHub (compte github.com existant — mode démo étudiant)",
            placeHolder: "votre-pseudo-github",
            ignoreFocusOut: true,
          });
          if (!githubLogin) return;
          const fullName = await vscode.window.showInputBox({
            prompt: "Nom complet (optionnel, appuyez sur Entrée pour utiliser votre nom GitHub)",
            placeHolder: "Ex. : Fatou Ndiaye",
            ignoreFocusOut: true,
          });
          if (fullName === undefined) return;
          const res = await api.loginGithubDemo(githubLogin, fullName);
          await applyAuthenticatedUser(res.user);
          vscode.window.showInformationMessage(`CodeCheck : connecté en tant que ${res.user.full_name} (@${res.user.github_login || githubLogin}).`);
          return;
        }

        const loginPath = ghStatus.login_url || "/api/auth/github/login";
        const loginUrl = loginPath.startsWith("http") ? loginPath : `${api.getApiUrl()}${loginPath}`;
        await vscode.env.openExternal(vscode.Uri.parse(loginUrl));
        await authenticateWithJwtInput(
          "Connectez-vous via GitHub dans le navigateur puis collez votre jeton JWT CodeCheck ici"
        );
        return;
      }

      if (mode.id === "jwt") {
        await authenticateWithJwtInput("Collez votre jeton JWT CodeCheck");
        return;
      }

      const email = await vscode.window.showInputBox({
        prompt: "Adresse e-mail Enseignant CodeCheck",
        placeHolder: "prof@isi.sn",
        ignoreFocusOut: true,
      });
      if (!email) return;
      const password = await vscode.window.showInputBox({
        prompt: "Mot de passe Enseignant",
        password: true,
        ignoreFocusOut: true,
      });
      if (!password) return;

      const res = await api.loginWithEmail(email, password);
      await applyAuthenticatedUser(res.user);
      vscode.window.showInformationMessage(`CodeCheck : connecté en tant que ${res.user.full_name}.`);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      sidebar.updateState({ errorMessage: msg });
      vscode.window.showErrorMessage(`Connexion CodeCheck échouée : ${msg}`);
    }
  };

  const handleStartSession = async (): Promise<void> => {
    if (!(await ensureLoggedIn())) return;
    try {
      const assignments = await api.listAssignments();
      if (assignments.length === 0) {
        vscode.window.showWarningMessage("Aucun TP disponible sur le serveur CodeCheck.");
        return;
      }
      const picked = await vscode.window.showQuickPick(
        assignments.map((a) => ({
          label: `${a.title} [${a.language.toUpperCase()}]`,
          description: `${a.class_code} · ${a.id}`,
          assignment: a,
        })),
        { placeHolder: "Choisissez le TP pour démarrer la Preuve de Travail Authentique" }
      );
      if (!picked) return;

      const session = await api.startSession(picked.assignment.id);
      tracker.startSession(session);
      updateStatusBar();
      sidebar.updateState({ metrics: tracker.getLiveMetrics(), errorMessage: null });
      vscode.window.showInformationMessage(
        `Preuve de Travail Authentique démarrée pour « ${session.assignment_title} ». Codez normalement puis soumettez en 1 clic !`
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      sidebar.updateState({ errorMessage: msg });
      vscode.window.showErrorMessage(`CodeCheck : ${msg}`);
    }
  };

  const handleSubmitTp = async (): Promise<void> => {
    if (!(await ensureLoggedIn())) return;
    const folders = vscode.workspace.workspaceFolders;
    if (!folders || folders.length === 0) {
      vscode.window.showWarningMessage("Ouvrez d'abord le dossier de votre TP dans VS Code.");
      return;
    }

    // A42 : suspend le suivi pendant saveAll (evite que Format-on-Save soit compte en gros collage)
    tracker.pause();
    try {
      await vscode.workspace.saveAll(false);
    } finally {
      tracker.resume();
    }

    try {
      const session = tracker.getSession();
      let assignmentId = session?.assignment_id;
      if (!assignmentId) {
        const assignments = await api.listAssignments();
        if (assignments.length === 0) {
          vscode.window.showWarningMessage("Aucun TP disponible sur le serveur CodeCheck.");
          return;
        }
        const picked = await vscode.window.showQuickPick(
          assignments.map((a) => ({
            label: `${a.title} [${a.language.toUpperCase()}]`,
            description: `${a.class_code} · ${a.id}`,
            assignment: a,
          })),
          { placeHolder: "Choisissez le TP à soumettre" }
        );
        if (!picked) return;
        assignmentId = picked.assignment.id;
      }

      const { files, skippedInvalidNames } = collectWorkspaceSourceFiles(folders[0].uri.fsPath);
      if (skippedInvalidNames.length > 0) {
        const preview = skippedInvalidNames.slice(0, 3).join(", ");
        const suffix = skippedInvalidNames.length > 3 ? ` (+${skippedInvalidNames.length - 3})` : "";
        vscode.window.showWarningMessage(
          `CodeCheck : fichier(s)/dossier(s) ignoré(s) car le nom contient des espaces ou accents (${preview}${suffix}).`
        );
      }
      if (files.length === 0) {
        vscode.window.showWarningMessage("Aucun fichier source analysable trouvé dans le workspace.");
        return;
      }

      const signedProof = tracker.buildSignedProof(files);
      sidebar.updateState({ busyMessage: "Envoi de votre TP vers CodeCheck...", errorMessage: null });
      const res = await api.submitTp({
        assignment_id: assignmentId,
        files,
        typing_proof: signedProof,
      });
      await context.workspaceState.update(LAST_SUBMISSION_STATE_KEY, res.submission_id);
      sidebar.updateState({
        lastSubmissionId: res.submission_id,
        chatHistory: [],
        busyMessage: null,
        errorMessage: null,
      });
      await handleRefreshDebrief();

      const trackingUrl = `${api.getWebUrl()}/suivi/${encodeURIComponent(res.submission_id)}`;
      const action = await vscode.window.showInformationMessage(
        `${res.notice_fr} (${res.files_count} fichier(s) envoyé(s))`,
        "Ouvrir la salle web verrouillée"
      );
      if (action === "Ouvrir la salle web verrouillée") {
        await vscode.env.openExternal(vscode.Uri.parse(trackingUrl));
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      sidebar.updateState({ busyMessage: null, errorMessage: msg });
      vscode.window.showErrorMessage(`Échec de soumission CodeCheck : ${msg}`);
    }
  };

  const handleRefreshDebrief = async (): Promise<void> => {
    const subId = sidebar.getState().lastSubmissionId || context.workspaceState.get<string>(LAST_SUBMISSION_STATE_KEY);
    if (!subId) {
      vscode.window.showInformationMessage("Aucune soumission CodeCheck enregistrée dans ce workspace.");
      return;
    }
    if (!(await ensureLoggedIn())) return;

    sidebar.updateState({ busyMessage: "Actualisation du débriefing...", errorMessage: null });
    try {
      const debrief = await api.getDebrief(subId);
      if (!debrief.locked && debrief.diagnostics.length > 0) {
        await diagnostics.applyDiagnostics(debrief.diagnostics);
      } else {
        diagnostics.clear();
      }
      sidebar.updateState({ lastSubmissionId: subId, debrief, busyMessage: null, errorMessage: null });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      sidebar.updateState({ busyMessage: null, errorMessage: msg });
    }
  };

  const handleOpenWebExam = async (): Promise<void> => {
    const debrief = sidebar.getState().debrief;
    const subId = sidebar.getState().lastSubmissionId;
    const webBase = api.getWebUrl();
    let url = webBase;
    if (subId) {
      const safeSubId = encodeURIComponent(subId);
      if (debrief && !debrief.locked && debrief.evaluation_complete) {
        url = `${webBase}/rapport/${safeSubId}`;
      } else if (debrief && debrief.status === "ready") {
        url = `${webBase}/questions/${safeSubId}`;
      } else {
        // A71 : tant que la soumission n'est pas prete, ouvrir /suivi/{id} (evite HTTP 409)
        url = `${webBase}/suivi/${safeSubId}`;
      }
    }
    await vscode.env.openExternal(vscode.Uri.parse(url));
  };

  sidebar = new DebriefViewProvider(
    api,
    {
      onLogin: handleLogin,
      onStartSession: handleStartSession,
      onSubmitTp: handleSubmitTp,
      onRefreshDebrief: handleRefreshDebrief,
      onOpenWebExam: handleOpenWebExam,
    },
    tracker.getLiveMetrics()
  );

  // Restaure le dernier ID de soumission et l'utilisateur si deja connecte
  const savedSubId = context.workspaceState.get<string>(LAST_SUBMISSION_STATE_KEY) || null;
  if (savedSubId) {
    sidebar.updateState({ lastSubmissionId: savedSubId });
  }
  const existingToken = await api.getToken();
  if (existingToken) {
    api
      .getMe()
      .then((user) => sidebar.updateState({ user }))
      .catch(() => {});
  }

  // A40 : debounce 500ms des mises a jour KPI vers la WebView (sans reconstruire le DOM)
  let metricsDebounceTimer: ReturnType<typeof setTimeout> | undefined;
  const metricsTimerDisposable: vscode.Disposable = {
    dispose: () => {
      if (metricsDebounceTimer !== undefined) {
        clearTimeout(metricsDebounceTimer);
        metricsDebounceTimer = undefined;
      }
    },
  };

  context.subscriptions.push(
    tracker,
    diagnostics,
    statusBar,
    metricsTimerDisposable,
    tracker.onDidChange(() => {
      updateStatusBar();
      if (metricsDebounceTimer !== undefined) {
        clearTimeout(metricsDebounceTimer);
      }
      metricsDebounceTimer = setTimeout(() => {
        metricsDebounceTimer = undefined;
        sidebar.updateMetrics(tracker.getLiveMetrics());
      }, 500);
    }),
    vscode.window.registerWebviewViewProvider(DebriefViewProvider.viewType, sidebar),
    vscode.commands.registerCommand("codecheck.login", handleLogin),
    vscode.commands.registerCommand("codecheck.logout", async () => {
      await api.clearToken();
      await context.workspaceState.update(LAST_SUBMISSION_STATE_KEY, undefined);
      tracker.clearSession();
      diagnostics.clear();
      sidebar.updateState({
        user: null,
        lastSubmissionId: null,
        debrief: null,
        chatHistory: [],
        busyMessage: null,
        errorMessage: null,
        metrics: tracker.getLiveMetrics(),
      });
      updateStatusBar();
      vscode.window.showInformationMessage("CodeCheck : déconnecté.");
    }),
    vscode.commands.registerCommand("codecheck.startSession", handleStartSession),
    vscode.commands.registerCommand("codecheck.submitTp", handleSubmitTp),
    vscode.commands.registerCommand("codecheck.refreshDebrief", handleRefreshDebrief),
    vscode.commands.registerCommand("codecheck.openWebExam", handleOpenWebExam)
  );
}

export function deactivate(): void {
  // Nettoyage gere par context.subscriptions
}
