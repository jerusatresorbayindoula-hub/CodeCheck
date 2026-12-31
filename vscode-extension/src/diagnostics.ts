import * as path from "path";
import * as vscode from "vscode";
import type { CompanionDiagnostic } from "./apiClient";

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

  public applyDiagnostics(items: CompanionDiagnostic[]): number {
    this.collection.clear();
    const folders = vscode.workspace.workspaceFolders;
    if (!folders || folders.length === 0 || items.length === 0) {
      return 0;
    }

    const rootPath = folders[0].uri.fsPath;
    const byFile = new Map<string, vscode.Diagnostic[]>();

    for (const item of items) {
      const normalizedRel = item.file.replace(/\\/g, "/").replace(/^\.\//, "");
      if (!normalizedRel || normalizedRel.includes("..")) continue;
      const fullPath = path.resolve(rootPath, normalizedRel);
      if (!fullPath.startsWith(path.resolve(rootPath))) continue;

      const lineIdx = Math.max(0, (item.line || 1) - 1);
      const range = new vscode.Range(lineIdx, 0, lineIdx, 200);
      const severity =
        item.severity === "warning"
          ? vscode.DiagnosticSeverity.Warning
          : vscode.DiagnosticSeverity.Error;

      const diag = new vscode.Diagnostic(range, `[${item.test}] ${item.message}`, severity);
      diag.source = item.source || "CodeCheck";

      const list = byFile.get(fullPath) || [];
      list.push(diag);
      byFile.set(fullPath, list);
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
