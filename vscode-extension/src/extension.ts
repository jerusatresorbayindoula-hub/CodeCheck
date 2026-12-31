import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import { CodeCheckApiClient } from "./apiClient";
import { DebriefViewProvider } from "./debriefViewProvider";
import { CodeCheckDiagnostics } from "./diagnostics";
import { TypingTracker } from "./typingTracker";

const SKIP_DIRS = new Set([
  ".git",
  "__pycache__",
  ".pytest_cache",
  "node_modules",
  ".venv",
  "venv",
  "dist",
  "build",
  "target",
  ".dart_tool",
  "vendor",
  ".next",
  ".idea",
  ".vscode",
]);

const ALLOWED_EXTS = new Set([
  ".py",
  ".js",
  ".mjs",
  ".cjs",
  ".ts",
  ".tsx",
  ".jsx",
  ".java",
  ".php",
  ".dart",
  ".rs",
  ".json",
  ".txt",
  ".md",
  ".yml",
  ".yaml",
  ".toml",
]);

const MAX_FILES = 40;
const MAX_FILE_BYTES = 200 * 1024;
const LAST_SUBMISSION_STATE_KEY = "codecheck.lastSubmissionId";

function collectWorkspaceSourceFiles(rootDir: string): Array<{ path: string; content: string }> {
  const results: Array<{ path: string; content: string }> = [];

  function walk(dir: string): void {
    if (results.length >= MAX_FILES) return;
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      if (results.length >= MAX_FILES) break;
      if (entry.isSymbolicLink()) continue;
      const fullPath = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        if (SKIP_DIRS.has(entry.name)) continue;
        walk(fullPath);
        continue;
      }
      if (!entry.isFile()) continue;
      const ext = path.extname(entry.name).toLowerCase();
      if (!ALLOWED_EXTS.has(ext)) continue;
      try {
        const stat = fs.statSync(fullPath);
        if (stat.size > MAX_FILE_BYTES) continue;
        const content = fs.readFileSync(fullPath, "utf8");
        if (content.includes("\u0000")) continue;
        const rel = path.relative(rootDir, fullPath).replace(/\\/g, "/");
        results.push({ path: rel, content });
      } catch {
        continue;
      }
    }
  }

  walk(rootDir);
  return results;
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

  const ensureLoggedIn = async (): Promise<boolean> => {
    const existing = await api.getToken();
    if (existing) {
      try {
        const user = await api.getMe();
        sidebar.updateState({ user, errorMessage: null });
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
        { label: "Connexion par Email & Mot de passe", id: "email" },
        { label: "Coller un jeton JWT existant (GitHub OAuth)", id: "jwt" },
      ],
      { placeHolder: "Comment souhaitez-vous vous connecter à CodeCheck ?" }
    );
    if (!mode) return;

    try {
      if (mode.id === "jwt") {
        const token = await vscode.window.showInputBox({
          prompt: "Collez votre jeton JWT CodeCheck",
          password: true,
          ignoreFocusOut: true,
        });
        if (!token) return;
        await api.setToken(token);
        const user = await api.getMe();
        sidebar.updateState({ user, errorMessage: null });
        vscode.window.showInformationMessage(`CodeCheck : connecté en tant que ${user.full_name}.`);
        return;
      }

      const email = await vscode.window.showInputBox({
        prompt: "Adresse e-mail CodeCheck",
        placeHolder: "etudiant@isi.sn",
        ignoreFocusOut: true,
      });
      if (!email) return;
      const password = await vscode.window.showInputBox({
        prompt: "Mot de passe",
        password: true,
        ignoreFocusOut: true,
      });
      if (!password) return;

      const res = await api.loginWithEmail(email, password);
      sidebar.updateState({ user: res.user, errorMessage: null });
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

    await vscode.workspace.saveAll(false);

    let session = tracker.getSession();
    let assignmentId = session?.assignment_id;
    if (!assignmentId) {
      const assignments = await api.listAssignments();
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

    const files = collectWorkspaceSourceFiles(folders[0].uri.fsPath);
    if (files.length === 0) {
      vscode.window.showWarningMessage("Aucun fichier source analysable trouvé dans le workspace.");
      return;
    }

    const signedProof = tracker.buildSignedProof(files);
    sidebar.updateState({ busyMessage: "Envoi de votre TP vers CodeCheck...", errorMessage: null });
    try {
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

      const action = await vscode.window.showInformationMessage(
        `${res.notice_fr} (${res.files_count} fichier(s) envoyé(s))`,
        "Ouvrir la salle web verrouillée"
      );
      if (action === "Ouvrir la salle web verrouillée") {
        await vscode.env.openExternal(vscode.Uri.parse(res.tracking_url));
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
        diagnostics.applyDiagnostics(debrief.diagnostics);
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
    const url = debrief?.web_exam_url || (subId ? `${api.getWebUrl()}/suivi/${subId}` : api.getWebUrl());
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

  context.subscriptions.push(
    tracker,
    diagnostics,
    statusBar,
    tracker.onDidChange((metrics) => {
      updateStatusBar();
      sidebar.updateState({ metrics });
    }),
    vscode.window.registerWebviewViewProvider(DebriefViewProvider.viewType, sidebar),
    vscode.commands.registerCommand("codecheck.login", handleLogin),
    vscode.commands.registerCommand("codecheck.logout", async () => {
      await api.clearToken();
      tracker.clearSession();
      diagnostics.clear();
      sidebar.updateState({ user: null, debrief: null, chatHistory: [], errorMessage: null });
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
