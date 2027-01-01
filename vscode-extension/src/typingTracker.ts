import * as crypto from "crypto";
import * as vscode from "vscode";

export interface CompanionSessionInfo {
  session_id: string;
  assignment_id: string;
  assignment_title: string;
  language: string;
  issued_at: number;
  expires_at: number;
  proof_key: string;
}

export interface SignedTypingProof {
  session_id: string;
  issued_at: number;
  content_sha256: string;
  signature: string;
  keystrokes: number;
  typed_chars: number;
  pasted_chars: number;
  paste_events: number;
  large_paste_events: number;
  deletions: number;
  active_seconds: number;
  files_edited: number;
}

export interface TypingLiveMetrics {
  active: boolean;
  assignmentId: string | null;
  assignmentTitle: string | null;
  keystrokes: number;
  typedChars: number;
  pastedChars: number;
  pasteEvents: number;
  largePasteEvents: number;
  deletions: number;
  activeSeconds: number;
  filesEdited: number;
  pasteRatioPercent: number;
}

const TRACKED_EXTENSIONS = new Set([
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
]);

/**
 * Enregistre la dynamique de redaction (frappe progressive vs gros collage > 80 car.)
 * et signe l'empreinte des fichiers soumis en HMAC-SHA256 avec la cle de session serveur.
 */
export class TypingTracker implements vscode.Disposable {
  private session: CompanionSessionInfo | null = null;
  private paused = false;
  private keystrokes = 0;
  private typedChars = 0;
  private pastedChars = 0;
  private pasteEvents = 0;
  private largePasteEvents = 0;
  private deletions = 0;
  private activeSeconds = 0;
  private lastEditTs = 0;
  private editedFiles = new Set<string>();
  private readonly disposables: vscode.Disposable[] = [];
  private readonly onDidChangeEmitter = new vscode.EventEmitter<TypingLiveMetrics>();
  public readonly onDidChange = this.onDidChangeEmitter.event;

  constructor(private readonly getLargePasteThreshold: () => number) {
    this.disposables.push(
      vscode.workspace.onDidChangeTextDocument((event) => this.handleDocumentChange(event)),
      this.onDidChangeEmitter
    );
  }

  public pause(): void {
    this.paused = true;
  }

  public resume(): void {
    this.paused = false;
  }

  public isSessionExpired(): boolean {
    if (!this.session) return false;
    return Boolean(this.session.expires_at && Date.now() / 1000 >= this.session.expires_at);
  }

  public startSession(session: CompanionSessionInfo): void {
    this.session = session;
    this.paused = false;
    this.keystrokes = 0;
    this.typedChars = 0;
    this.pastedChars = 0;
    this.pasteEvents = 0;
    this.largePasteEvents = 0;
    this.deletions = 0;
    this.activeSeconds = 0;
    this.lastEditTs = 0;
    this.editedFiles.clear();
    this.onDidChangeEmitter.fire(this.getLiveMetrics());
  }

  public clearSession(): void {
    this.session = null;
    this.paused = false;
    this.keystrokes = 0;
    this.typedChars = 0;
    this.pastedChars = 0;
    this.pasteEvents = 0;
    this.largePasteEvents = 0;
    this.deletions = 0;
    this.activeSeconds = 0;
    this.lastEditTs = 0;
    this.editedFiles.clear();
    this.onDidChangeEmitter.fire(this.getLiveMetrics());
  }

  public getSession(): CompanionSessionInfo | null {
    if (this.isSessionExpired()) {
      this.clearSession();
      return null;
    }
    return this.session;
  }

  public getLiveMetrics(): TypingLiveMetrics {
    const active = this.session !== null && !this.isSessionExpired();
    const total = this.typedChars + this.pastedChars;
    const pasteRatioPercent = total > 0 ? Math.round((this.pastedChars / total) * 100) : 0;
    return {
      active,
      assignmentId: active ? (this.session?.assignment_id ?? null) : null,
      assignmentTitle: active ? (this.session?.assignment_title ?? null) : null,
      keystrokes: this.keystrokes,
      typedChars: this.typedChars,
      pastedChars: this.pastedChars,
      pasteEvents: this.pasteEvents,
      largePasteEvents: this.largePasteEvents,
      deletions: this.deletions,
      activeSeconds: this.activeSeconds,
      filesEdited: this.editedFiles.size,
      pasteRatioPercent,
    };
  }

  private handleDocumentChange(event: vscode.TextDocumentChangeEvent): void {
    if (!this.session || this.paused) return;
    if (this.isSessionExpired()) {
      this.clearSession();
      return;
    }
    if (event.document.uri.scheme !== "file") return;
    if (event.contentChanges.length === 0) return;

    // Ignore Undo / Redo pour ne pas fausser les compteurs de collage (A42)
    if (
      event.reason === vscode.TextDocumentChangeReason.Undo ||
      event.reason === vscode.TextDocumentChangeReason.Redo
    ) {
      return;
    }

    // Ne suit que les fichiers appartenant au workspace ouvert (A42)
    const wsFolder = vscode.workspace.getWorkspaceFolder(event.document.uri);
    if (!wsFolder) return;

    const fsPath = event.document.uri.fsPath.toLowerCase();
    const dotIdx = fsPath.lastIndexOf(".");
    const ext = dotIdx >= 0 ? fsPath.slice(dotIdx) : "";
    if (!TRACKED_EXTENSIONS.has(ext)) return;

    const now = Date.now();
    if (this.lastEditTs > 0) {
      const deltaSec = (now - this.lastEditTs) / 1000;
      if (deltaSec > 0 && deltaSec <= 60) {
        this.activeSeconds += deltaSec;
      }
    } else {
      this.activeSeconds += 1;
    }
    this.lastEditTs = now;
    this.editedFiles.add(event.document.uri.fsPath);

    const largeThreshold = Math.max(20, this.getLargePasteThreshold());
    for (const change of event.contentChanges) {
      const inserted = change.text.length;
      const removed = change.rangeLength;
      if (removed > 0) {
        this.deletions += removed;
      }
      if (inserted === 0) continue;

      // Insertion courte (1..12 car., ex. frappe clavier ou auto-indent) vs copier-coller
      if (inserted <= 12) {
        this.keystrokes += 1;
        this.typedChars += inserted;
      } else {
        this.pasteEvents += 1;
        this.pastedChars += inserted;
        if (inserted >= largeThreshold) {
          this.largePasteEvents += 1;
        }
      }
    }

    this.onDidChangeEmitter.fire(this.getLiveMetrics());
  }

  /**
   * Calcule le SHA-256 canonique exactement compatible avec `compute_files_content_sha256` du backend Python.
   */
  public static computeContentSha256(files: Array<{ path: string; content: string }>): string {
    const hash = crypto.createHash("sha256");
    const normalized = files
      .map((f) => ({
        path: f.path.replace(/\\/g, "/").replace(/^(\.\/)+/, ""),
        content: f.content.replace(/\r\n/g, "\n"),
      }))
      .sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));

    for (const item of normalized) {
      hash.update(Buffer.from(item.path, "utf8"));
      hash.update(Buffer.from([0]));
      hash.update(Buffer.from(item.content, "utf8"));
      hash.update(Buffer.from([0]));
    }
    return hash.digest("hex");
  }

  public buildSignedProof(files: Array<{ path: string; content: string }>): SignedTypingProof | null {
    if (!this.session || this.isSessionExpired()) {
      if (this.isSessionExpired()) {
        this.clearSession();
      }
      return null;
    }
    const contentSha256 = TypingTracker.computeContentSha256(files);
    const elapsedMax = Math.max(0, Math.floor(Date.now() / 1000 - this.session.issued_at));
    const activeSecInt = Math.min(elapsedMax + 1, Math.max(0, Math.round(this.activeSeconds)));
    const filesEditedCount = this.editedFiles.size;
    const canonical = [
      "v1",
      this.session.session_id,
      this.session.assignment_id,
      String(this.session.issued_at),
      contentSha256,
      String(this.keystrokes),
      String(this.typedChars),
      String(this.pastedChars),
      String(this.pasteEvents),
      String(this.largePasteEvents),
      String(this.deletions),
      String(activeSecInt),
      String(filesEditedCount),
    ].join("|");

    const signature = crypto
      .createHmac("sha256", this.session.proof_key)
      .update(canonical, "utf8")
      .digest("hex");

    return {
      session_id: this.session.session_id,
      issued_at: this.session.issued_at,
      content_sha256: contentSha256,
      signature,
      keystrokes: this.keystrokes,
      typed_chars: this.typedChars,
      pasted_chars: this.pastedChars,
      paste_events: this.pasteEvents,
      large_paste_events: this.largePasteEvents,
      deletions: this.deletions,
      active_seconds: activeSecInt,
      files_edited: filesEditedCount,
    };
  }

  public dispose(): void {
    for (const d of this.disposables) {
      d.dispose();
    }
  }
}
