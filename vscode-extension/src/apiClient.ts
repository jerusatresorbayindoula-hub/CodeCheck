import * as vscode from "vscode";
import type { CompanionSessionInfo, SignedTypingProof } from "./typingTracker";

const SECRET_TOKEN_KEY = "codecheck.jwtToken";

export interface AssignmentSummary {
  id: string;
  title: string;
  class_code: string;
  language: string;
  challenge_target_file: string;
}

export interface CompanionDiagnostic {
  file: string;
  line: number;
  severity: "error" | "warning";
  test: string;
  message: string;
  source: string;
}

export interface CompanionDebriefResponse {
  submission_id: string;
  assignment_id: string;
  assignment_title: string;
  language: string;
  status: string;
  evaluation_complete: boolean;
  locked: boolean;
  tutor_allowed: boolean;
  web_exam_url: string;
  tracking_url: string;
  typing_proof?: {
    signature_valid: boolean;
    verdict_code: string;
    summary_fr: string;
    keystrokes?: number;
    paste_ratio?: number;
  } | null;
  scores: {
    tests: number;
    questions: number;
    challenge: number;
    total: number;
  } | null;
  explanation: string;
  refactor_suggestions: string[];
  diagnostics: CompanionDiagnostic[];
  message_fr: string;
}

export interface CompanionSubmitResponse {
  submission_id: string;
  status: string;
  files_count: number;
  tracking_url: string;
  web_exam_url: string;
  challenge_url: string;
  typing_proof?: {
    signature_valid: boolean;
    verdict_code: string;
    summary_fr: string;
  } | null;
  notice_fr: string;
}

export interface UserProfile {
  id: string;
  role: string;
  full_name: string;
  email?: string | null;
  github_login?: string | null;
}

export interface GithubAuthStatus {
  configured: boolean;
  demo_auth_enabled: boolean;
  login_url: string;
}

export class CodeCheckApiClient {
  constructor(private readonly secrets: vscode.SecretStorage) {}

  public getApiUrl(): string {
    const cfg = vscode.workspace.getConfiguration("codecheck");
    return (cfg.get<string>("apiUrl") || "http://localhost:8000").replace(/\/+$/, "");
  }

  public getWebUrl(): string {
    const cfg = vscode.workspace.getConfiguration("codecheck");
    return (cfg.get<string>("webUrl") || "http://localhost:5173").replace(/\/+$/, "");
  }

  public async getToken(): Promise<string | undefined> {
    return this.secrets.get(SECRET_TOKEN_KEY);
  }

  public async setToken(token: string): Promise<void> {
    await this.secrets.store(SECRET_TOKEN_KEY, token.trim());
  }

  public async clearToken(): Promise<void> {
    await this.secrets.delete(SECRET_TOKEN_KEY);
  }

  private async request<T>(path: string, init: RequestInit = {}, requireAuth = true): Promise<T> {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
      ...((init.headers as Record<string, string>) || {}),
    };
    if (requireAuth) {
      const token = await this.getToken();
      if (!token) {
        throw new Error("Non connecté. Lancez d'abord « CodeCheck: Se connecter ».");
      }
      headers["Authorization"] = `Bearer ${token}`;
    }

    const res = await fetch(`${this.getApiUrl()}${path}`, { ...init, headers });
    const text = await res.text();
    let data: unknown = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { detail: text };
    }
    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      if (typeof data === "object" && data !== null && "detail" in data) {
        const rawDetail = (data as { detail: unknown }).detail;
        if (typeof rawDetail === "string") {
          detail = rawDetail;
        } else if (Array.isArray(rawDetail)) {
          const messages = rawDetail
            .map((item) => {
              if (typeof item === "string") return item;
              if (typeof item === "object" && item !== null && "msg" in item) {
                const loc =
                  "loc" in item && Array.isArray((item as { loc?: unknown }).loc)
                    ? `${(item as { loc: unknown[] }).loc.join(".")}: `
                    : "";
                return `${loc}${String((item as { msg: unknown }).msg)}`;
              }
              return JSON.stringify(item);
            })
            .filter(Boolean);
          detail = messages.length > 0 ? messages.join("; ") : `HTTP ${res.status}`;
        } else if (rawDetail !== null && rawDetail !== undefined) {
          detail = JSON.stringify(rawDetail);
        }
      }
      throw new Error(detail);
    }
    return data as T;
  }

  public async getGithubAuthStatus(): Promise<GithubAuthStatus> {
    return this.request<GithubAuthStatus>("/api/auth/github/status", {}, false);
  }

  public async loginGithubDemo(
    githubLogin: string,
    fullName?: string
  ): Promise<{ access_token: string; user: UserProfile }> {
    const body: { github_login: string; full_name?: string } = {
      github_login: githubLogin.trim(),
    };
    if (fullName && fullName.trim()) {
      body.full_name = fullName.trim();
    }
    const res = await this.request<{ access_token: string; user: UserProfile }>(
      "/api/auth/github/demo",
      {
        method: "POST",
        body: JSON.stringify(body),
      },
      false
    );
    await this.setToken(res.access_token);
    return res;
  }

  public async loginWithEmail(email: string, password: string): Promise<{ access_token: string; user: UserProfile }> {
    const res = await this.request<{ access_token: string; user: UserProfile }>(
      "/api/auth/login",
      {
        method: "POST",
        body: JSON.stringify({ email, password }),
      },
      false
    );
    await this.setToken(res.access_token);
    return res;
  }

  public async getMe(): Promise<UserProfile> {
    return this.request<UserProfile>("/api/auth/me");
  }

  public async listAssignments(): Promise<AssignmentSummary[]> {
    return this.request<AssignmentSummary[]>("/api/assignments", {}, false);
  }

  public async startSession(assignmentId: string): Promise<CompanionSessionInfo> {
    return this.request<CompanionSessionInfo>("/api/companion/session", {
      method: "POST",
      body: JSON.stringify({ assignment_id: assignmentId }),
    });
  }

  public async submitTp(payload: {
    assignment_id: string;
    student_name?: string;
    files: Array<{ path: string; content: string }>;
    typing_proof: SignedTypingProof | null;
  }): Promise<CompanionSubmitResponse> {
    return this.request<CompanionSubmitResponse>("/api/companion/submit", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  }

  public async getDebrief(submissionId: string): Promise<CompanionDebriefResponse> {
    return this.request<CompanionDebriefResponse>(`/api/companion/submissions/${encodeURIComponent(submissionId)}/debrief`);
  }

  public async askTutor(
    submissionId: string,
    message: string,
    history: Array<{ role: "user" | "assistant"; content: string }>
  ): Promise<{ answer: string; used_remote_llm: boolean }> {
    return this.request<{ answer: string; used_remote_llm: boolean }>("/api/tutor/chat", {
      method: "POST",
      body: JSON.stringify({
        submission_id: submissionId,
        message,
        history,
        language: "fr",
      }),
    });
  }
}
