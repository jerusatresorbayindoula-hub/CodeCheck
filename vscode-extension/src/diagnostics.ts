import * as fs from "fs";
import * as path from "path";
import * as vscode from "vscode";
import type { CompanionDiagnostic } from "./apiClient";

const FIND_FILES_EXCLUDE = "**/{node_modules,.git,__pycache__,.venv,venv,env,dist,build,target,.dart_tool,vendor}/**";

function isWithinRoot(rootResolved: string, candidatePath: string): boolean {
  const rel = path.relative(rootResolved, candidatePath);
  return Boolean(rel) && !rel.startsWith("..") && !path.isAbsolute(rel);
}

/**
 * Surligne les erreurs de tests CodeCheck directement sur les vrais fichiers locaux de l'etudiant.
 */
export class CodeCheckDiagnostics implements vscode.Disposable {
  private readonly collection: vscode.DiagnosticCollection;

  constructor() {
    this.collection = vscode.languages.createDiagnosticCollection("codecheck");
  }

  public clear(): void {
    this.collection.clear();
  }

  public async applyDiagnostics(items: CompanionDiagnostic[]): Promise<number> {
    this.collection.clear();
    const folders = vscode.workspace.workspaceFolders;
    if (!folders || folders.length === 0 || items.length === 0) {
      return 0;
    }

    const rootResolved = path.resolve(folders[0].uri.fsPath);
    const byFile = new Map<string, vscode.Diagnostic[]>();
    const basenameCache = new Map<string, string | null>();

    for (const item of items) {
      const normalizedRel = item.file.replace(/\\/g, "/").replace(/^(\.\/)+/, "");
      if (!normalizedRel) continue;
      let targetPath = path.resolve(rootResolved, normalizedRel);
      if (!isWithinRoot(rootResolved, targetPath)) continue;

      if (!fs.existsSync(targetPath)) {
        const baseName = path.basename(normalizedRel);
        if (!baseName || /[*?[\]{}]/.test(baseName)) continue;
        if (!basenameCache.has(baseName)) {
          const matches = await vscode.workspace.findFiles(`**/${baseName}`, FIND_FILES_EXCLUDE, 1);
          if (matches.length > 0) {
            const candidate = path.resolve(matches[0].fsPath);
            basenameCache.set(baseName, isWithinRoot(rootResolved, candidate) ? candidate : null);
          } else {
            basenameCache.set(baseName, null);
          }
        }
        const resolvedSub = basenameCache.get(baseName);
        if (!resolvedSub) continue;
        targetPath = resolvedSub;
      }

      const lineIdx = Math.max(0, (item.line || 1) - 1);
      const range = new vscode.Range(lineIdx, 0, lineIdx, 200);
      const severity =
        item.severity === "warning"
          ? vscode.DiagnosticSeverity.Warning
          : vscode.DiagnosticSeverity.Error;

      const diag = new vscode.Diagnostic(range, `[${item.test}] ${item.message}`, severity);
      diag.source = item.source || "CodeCheck";

      const list = byFile.get(targetPath) || [];
      list.push(diag);
      byFile.set(targetPath, list);
    }

    let applied = 0;
    for (const [fullPath, diags] of byFile.entries()) {
      this.collection.set(vscode.Uri.file(fullPath), diags);
      applied += diags.length;
    }
    return applied;
  }

  public dispose(): void {
    this.collection.dispose();
  }
}
