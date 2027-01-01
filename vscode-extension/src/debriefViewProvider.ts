import * as crypto from "crypto";
import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import type { CodeCheckApiClient, CompanionDebriefResponse, UserProfile } from "./apiClient";
import type { TypingLiveMetrics } from "./typingTracker";

const FIND_FILES_EXCLUDE = "**/{node_modules,.git,__pycache__,.venv,venv,env,dist,build,target,.dart_tool,vendor}/**";

interface TutorChatEntry {
  role: "user" | "assistant";
  content: string;
}

export interface SidebarViewState {
  user: UserProfile | null;
  metrics: TypingLiveMetrics;
  lastSubmissionId: string | null;
  debrief: CompanionDebriefResponse | null;
  chatHistory: TutorChatEntry[];
  busyMessage: string | null;
  errorMessage: string | null;
  tutorPending?: boolean;
}

export class DebriefViewProvider implements vscode.WebviewViewProvider {
  public static readonly viewType = "codecheck.debriefView";
  private view?: vscode.WebviewView;
  private state: SidebarViewState;
  private tutorPending = false;

  constructor(
    private readonly api: CodeCheckApiClient,
    private readonly actions: {
      onLogin: () => Promise<void>;
      onStartSession: () => Promise<void>;
      onSubmitTp: () => Promise<void>;
      onRefreshDebrief: () => Promise<void>;
      onOpenWebExam: () => Promise<void>;
    },
    initialMetrics: TypingLiveMetrics
  ) {
    this.state = {
      user: null,
      metrics: initialMetrics,
      lastSubmissionId: null,
      debrief: null,
      chatHistory: [],
      busyMessage: null,
      errorMessage: null,
      tutorPending: false,
    };
  }

  public updateState(partial: Partial<SidebarViewState>): void {
    this.state = { ...this.state, ...partial };
    this.postState();
  }

  public updateMetrics(metrics: TypingLiveMetrics): void {
    const prevActive = this.state.metrics.active;
    const prevAssignment = this.state.metrics.assignmentId;
    this.state = { ...this.state, metrics };
    if (!this.view) return;
    if (prevActive !== metrics.active || prevAssignment !== metrics.assignmentId) {
      this.postState();
    } else {
      void this.view.webview.postMessage({ type: "metrics", payload: metrics });
    }
  }

  public getState(): SidebarViewState {
    return this.state;
  }

  public resolveWebviewView(webviewView: vscode.WebviewView): void {
    this.view = webviewView;
    webviewView.webview.options = { enableScripts: true };
    webviewView.webview.html = this.renderHtml(webviewView.webview);

    webviewView.webview.onDidReceiveMessage(async (msg: { type: string; file?: string; line?: number; message?: string }) => {
      try {
        if (msg.type === "ready") {
          this.postState();
        } else if (msg.type === "login") {
          await this.actions.onLogin();
        } else if (msg.type === "startSession") {
          await this.actions.onStartSession();
        } else if (msg.type === "submitTp") {
          await this.actions.onSubmitTp();
        } else if (msg.type === "refreshDebrief") {
          await this.actions.onRefreshDebrief();
        } else if (msg.type === "openWebExam") {
          await this.actions.onOpenWebExam();
        } else if (msg.type === "revealFile" && msg.file) {
          await this.revealFileAtLine(msg.file, msg.line || 1);
        } else if (msg.type === "askTutor" && msg.message && this.state.lastSubmissionId) {
          await this.handleAskTutor(msg.message);
        }
      } catch (err) {
        const text = err instanceof Error ? err.message : String(err);
        this.updateState({ errorMessage: text, busyMessage: null });
      }
    });
  }

  private async revealFileAtLine(relPath: string, line: number): Promise<void> {
    const folders = vscode.workspace.workspaceFolders;
    if (!folders || folders.length === 0) return;
    const cleaned = relPath.replace(/\\/g, "/").replace(/^(\.\/)+/, "");
    if (!cleaned) return;
    const root = path.resolve(folders[0].uri.fsPath);
    let targetPath = path.resolve(root, cleaned);
    const rel = path.relative(root, targetPath);
    if (!rel || rel.startsWith("..") || path.isAbsolute(rel)) return;

    if (!fs.existsSync(targetPath)) {
      const baseName = path.basename(cleaned);
      if (!baseName || /[*?[\]{}]/.test(baseName)) return;
      const matches = await vscode.workspace.findFiles(`**/${baseName}`, FIND_FILES_EXCLUDE, 1);
      if (matches.length === 0) return;
      const candidate = path.resolve(matches[0].fsPath);
      const candidateRel = path.relative(root, candidate);
      if (!candidateRel || candidateRel.startsWith("..") || path.isAbsolute(candidateRel)) return;
      targetPath = candidate;
    }

    const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(targetPath));
    const editor = await vscode.window.showTextDocument(doc);
    const lineIdx = Math.max(0, line - 1);
    const pos = new vscode.Position(lineIdx, 0);
    editor.selection = new vscode.Selection(pos, pos);
    editor.revealRange(new vscode.Range(pos, pos), vscode.TextEditorRevealType.InCenter);
  }

  private async handleAskTutor(question: string): Promise<void> {
    const trimmed = question.trim();
    const subId = this.state.lastSubmissionId;
    if (!subId || !trimmed || this.tutorPending) return;

    this.tutorPending = true;
    const prevHistory = this.state.chatHistory;
    const historyToSend = prevHistory.slice(-8);
    const nextHistory: TutorChatEntry[] = [...prevHistory, { role: "user", content: trimmed }];
    this.updateState({
      chatHistory: nextHistory,
      busyMessage: "Le Tuteur IA réfléchit...",
      errorMessage: null,
      tutorPending: true,
    });
    try {
      const res = await this.api.askTutor(subId, trimmed, historyToSend);
      const answer = typeof res.answer === "string" && res.answer.trim() ? res.answer : "Réponse vide du Tuteur IA.";
      this.updateState({
        chatHistory: [...nextHistory, { role: "assistant", content: answer }],
        busyMessage: null,
        tutorPending: false,
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      this.updateState({
        chatHistory: prevHistory,
        errorMessage: msg,
        busyMessage: null,
        tutorPending: false,
      });
    } finally {
      this.tutorPending = false;
    }
  }

  private postState(): void {
    if (this.view) {
      void this.view.webview.postMessage({ type: "state", payload: this.state });
    }
  }

  private renderHtml(webview: vscode.Webview): string {
    const nonce = crypto.randomBytes(16).toString("hex");
    return `<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8" />
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${webview.cspSource} 'unsafe-inline'; script-src 'nonce-${nonce}';" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <style>
    body { font-family: var(--vscode-font-family); color: var(--vscode-foreground); background: var(--vscode-sideBar-background); padding: 12px; margin: 0; font-size: 12.5px; }
    .card { border: 1px solid var(--vscode-panel-border); border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; background: var(--vscode-editor-background); }
    .title { font-weight: 700; font-size: 13px; margin: 0 0 6px; display: flex; justify-content: space-between; align-items: center; }
    .muted { color: var(--vscode-descriptionForeground); font-size: 11.5px; }
    .badge { padding: 2px 7px; border-radius: 999px; font-size: 10.5px; font-weight: 600; background: var(--vscode-badge-background); color: var(--vscode-badge-foreground); }
    .badge-ok { background: #14532d; color: #86efac; }
    .badge-warn { background: #78350f; color: #fde68a; }
    .btn { width: 100%; padding: 7px 10px; margin-top: 6px; border: none; border-radius: 6px; cursor: pointer; font-weight: 600; font-size: 12px; background: var(--vscode-button-background); color: var(--vscode-button-foreground); }
    .btn:hover { background: var(--vscode-button-hoverBackground); }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .btn-sec { background: var(--vscode-button-secondaryBackground); color: var(--vscode-button-secondaryForeground); }
    .grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 6px; margin-top: 6px; }
    .kpi { padding: 6px 8px; border-radius: 6px; background: var(--vscode-sideBar-background); border: 1px solid var(--vscode-panel-border); }
    .kpi strong { display: block; font-size: 14px; }
    .diag { padding: 6px 8px; border-left: 3px solid #f87171; background: rgba(239,68,68,0.1); border-radius: 4px; margin-top: 6px; cursor: pointer; }
    .diag:hover { background: rgba(239,68,68,0.18); }
    .chat-box { max-height: 220px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; margin: 8px 0; }
    .msg { padding: 6px 8px; border-radius: 6px; white-space: pre-wrap; line-height: 1.4; }
    .msg-user { background: var(--vscode-button-background); color: var(--vscode-button-foreground); align-self: flex-end; }
    .msg-ai { background: var(--vscode-sideBar-background); border: 1px solid var(--vscode-panel-border); }
    textarea { width: 100%; box-sizing: border-box; resize: vertical; min-height: 50px; padding: 6px; border-radius: 6px; border: 1px solid var(--vscode-input-border); background: var(--vscode-input-background); color: var(--vscode-input-foreground); font-family: inherit; font-size: 12px; }
    .err { color: #f87171; font-size: 11.5px; margin-bottom: 8px; }
  </style>
</head>
<body>
  <div id="root">Chargement de CodeCheck Companion...</div>
  <script nonce="${nonce}">
    const vscode = acquireVsCodeApi();
    let lastState = null;
    let lastChatCount = 0;
    function esc(s) { return String(s || "").replace(/[&<>"]/g, c => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;" }[c])); }
    function updateMetricsDom(m) {
      if (lastState) lastState.metrics = m;
      const k1 = document.getElementById("kpi-keystrokes");
      const k2 = document.getElementById("kpi-paste");
      const k3 = document.getElementById("kpi-active");
      const k4 = document.getElementById("kpi-files");
      if (k1 && k2 && k3 && k4) {
        k1.textContent = String(m.keystrokes);
        k2.textContent = String(m.pasteRatioPercent) + "%";
        k3.textContent = String(Math.round(m.activeSeconds)) + "s";
        k4.textContent = String(m.filesEdited);
        return true;
      }
      return false;
    }
    function render(st) {
      lastState = st;
      const root = document.getElementById("root");
      const prevInput = document.getElementById("tutorInput");
      const savedDraft = prevInput ? prevInput.value : "";
      const hadInputFocus = Boolean(prevInput && document.activeElement === prevInput);
      const savedSelStart = prevInput ? prevInput.selectionStart : null;
      const savedSelEnd = prevInput ? prevInput.selectionEnd : null;
      const prevChatBox = root.querySelector(".chat-box");
      const savedScrollTop = prevChatBox ? prevChatBox.scrollTop : null;
      const wasAtBottom = prevChatBox
        ? (prevChatBox.scrollHeight - prevChatBox.clientHeight - prevChatBox.scrollTop) < 24
        : true;

      let html = "";
      if (st.errorMessage) html += '<div class="err">⚠️ ' + esc(st.errorMessage) + '</div>';
      if (st.busyMessage) html += '<div class="card muted">⏳ ' + esc(st.busyMessage) + '</div>';

      // 1. Connexion & Compte
      html += '<div class="card"><div class="title"><span>CodeCheck Companion</span><span class="badge">' + (st.user ? esc(st.user.role) : 'Hors ligne') + '</span></div>';
      if (st.user) {
        html += '<div class="muted">Connecté : <strong>' + esc(st.user.full_name) + '</strong></div>';
      } else {
        html += '<div class="muted">Connectez-vous pour enregistrer votre preuve de rédaction et soumettre en 1 clic.</div>';
        html += '<button class="btn" data-act="login">Se connecter à CodeCheck</button>';
      }
      html += '</div>';

      // 2. Preuve de Travail Authentique (dynamique de frappe)
      const m = st.metrics;
      html += '<div class="card"><div class="title"><span>Preuve de Travail Authentique</span><span class="badge ' + (m.active ? 'badge-ok' : '') + '">' + (m.active ? 'Suivi actif' : 'En veille') + '</span></div>';
      if (m.active) {
        html += '<div class="muted">TP : <strong>' + esc(m.assignmentTitle || m.assignmentId) + '</strong></div>';
        html += '<div class="grid">';
        html += '<div class="kpi"><span class="muted">Frappes</span><strong id="kpi-keystrokes">' + m.keystrokes + '</strong></div>';
        html += '<div class="kpi"><span class="muted">Ratio collage</span><strong id="kpi-paste">' + m.pasteRatioPercent + '%</strong></div>';
        html += '<div class="kpi"><span class="muted">Temps actif</span><strong id="kpi-active">' + Math.round(m.activeSeconds) + 's</strong></div>';
        html += '<div class="kpi"><span class="muted">Fichiers édités</span><strong id="kpi-files">' + m.filesEdited + '</strong></div>';
        html += '</div>';
      } else {
        html += '<div class="muted">Démarrez une session avant de coder pour signer votre progression (protège les étudiants honnêtes).</div>';
      }
      html += '<button class="btn btn-sec" data-act="startSession">' + (m.active ? 'Changer de TP / Réinitialiser' : 'Démarrer le suivi (Preuve de frappe)') + '</button>';
      html += '<button class="btn" data-act="submitTp">🚀 Soumettre mon TP (1 clic)</button>';
      html += '</div>';

      // 3. Debriefing post-TP & Diagnostics locaux
      if (st.lastSubmissionId) {
        const d = st.debrief;
        html += '<div class="card"><div class="title"><span>Débriefing & Diagnostics</span><span class="badge ' + (d && !d.locked ? 'badge-ok' : 'badge-warn') + '">' + (d && !d.locked ? 'Débloqué' : 'Salle web requise') + '</span></div>';
        html += '<button class="btn btn-sec" data-act="openWebExam">🔒 Ouvrir la salle web verrouillée (sans Copilot)</button>';
        html += '<button class="btn btn-sec" data-act="refreshDebrief">🔄 Actualiser le débriefing</button>';

        if (d && d.locked) {
          html += '<p class="muted" style="margin-top:8px;">' + esc(d.message_fr) + '</p>';
        } else if (d && d.scores) {
          html += '<div class="grid">';
          html += '<div class="kpi"><span class="muted">Note finale</span><strong>' + d.scores.total + '/100</strong></div>';
          html += '<div class="kpi"><span class="muted">Tests / QCM / Défi</span><strong>' + d.scores.tests + '/' + d.scores.questions + '/' + d.scores.challenge + '</strong></div>';
          html += '</div>';
          if (d.typing_proof && d.typing_proof.summary_fr) {
            html += '<p class="muted" style="margin-top:8px;">🛡️ ' + esc(d.typing_proof.summary_fr) + '</p>';
          }
          if (d.explanation) {
            html += '<p style="margin-top:8px; line-height:1.4;">' + esc(d.explanation) + '</p>';
          }
          if (d.diagnostics && d.diagnostics.length > 0) {
            html += '<div style="margin-top:8px;"><strong>Erreurs surlignées (' + d.diagnostics.length + ') :</strong>';
            d.diagnostics.forEach((diag) => {
              html += '<div class="diag" data-file="' + esc(diag.file) + '" data-line="' + diag.line + '"><strong>' + esc(diag.file) + ':' + diag.line + '</strong><br/><span class="muted">' + esc(diag.message) + '</span></div>';
            });
            html += '</div>';
          }
        }
        html += '</div>';

        // 4. Tuteur IA Post-TP dans VS Code
        if (d && d.tutor_allowed) {
          html += '<div class="card"><div class="title"><span>Tuteur IA Post-TP</span><span class="badge badge-ok">Actif</span></div>';
          html += '<div class="chat-box">';
          if (!st.chatHistory.length) {
            html += '<div class="muted">Posez une question pour comprendre vos erreurs ou explorer une autre approche.</div>';
          }
          st.chatHistory.forEach(entry => {
            html += '<div class="msg ' + (entry.role === 'user' ? 'msg-user' : 'msg-ai') + '">' + esc(entry.content) + '</div>';
          });
          html += '</div>';
          html += '<textarea id="tutorInput" placeholder="Ex. : Pourquoi mon test sur liste vide échoue ?"></textarea>';
          html += '<button class="btn" id="sendTutor"' + (st.tutorPending ? ' disabled' : '') + '>' + (st.tutorPending ? 'Envoi en cours...' : 'Envoyer au Tuteur IA') + '</button>';
          html += '</div>';
        }
      }

      root.innerHTML = html;
      root.querySelectorAll("[data-act]").forEach(btn => {
        btn.addEventListener("click", () => vscode.postMessage({ type: btn.getAttribute("data-act") }));
      });
      root.querySelectorAll("[data-file]").forEach(el => {
        el.addEventListener("click", () => vscode.postMessage({
          type: "revealFile",
          file: el.getAttribute("data-file"),
          line: Number(el.getAttribute("data-line") || "1")
        }));
      });
      const newInput = document.getElementById("tutorInput");
      if (newInput && savedDraft) {
        newInput.value = savedDraft;
        if (hadInputFocus) {
          newInput.focus();
          if (savedSelStart !== null && savedSelEnd !== null) {
            try { newInput.setSelectionRange(savedSelStart, savedSelEnd); } catch (_) {}
          }
        }
      }
      const newChatBox = root.querySelector(".chat-box");
      if (newChatBox) {
        if (st.chatHistory.length > lastChatCount || wasAtBottom) {
          newChatBox.scrollTop = newChatBox.scrollHeight;
        } else if (savedScrollTop !== null) {
          newChatBox.scrollTop = savedScrollTop;
        }
      }
      lastChatCount = st.chatHistory.length;

      const sendBtn = document.getElementById("sendTutor");
      if (sendBtn) {
        sendBtn.addEventListener("click", () => {
          if (st.tutorPending) return;
          const inp = document.getElementById("tutorInput");
          if (inp && inp.value.trim()) {
            const q = inp.value.trim();
            inp.value = "";
            sendBtn.setAttribute("disabled", "true");
            vscode.postMessage({ type: "askTutor", message: q });
          }
        });
      }
    }

    window.addEventListener("message", ev => {
      if (!ev.data) return;
      if (ev.data.type === "metrics") {
        if (!updateMetricsDom(ev.data.payload) && lastState) {
          render({ ...lastState, metrics: ev.data.payload });
        }
      } else if (ev.data.type === "state") {
        render(ev.data.payload);
      }
    });
    vscode.postMessage({ type: "ready" });
  </script>
</body>
</html>`;
  }
}
