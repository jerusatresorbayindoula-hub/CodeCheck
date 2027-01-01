import type {
  AnswerItem,
  AnswersSubmittedResponse,
  AssignmentCreate,
  AssignmentOut,
  AuthTokenResponse,
  ChallengeResponse,
  ChallengeResult,
  ClassAnalyticsResponse,
  ExaminerStateResponse,
  GithubRepoItem,
  GithubStatusResponse,
  QuestionPublic,
  ReportResponse,
  SubmissionCreate,
  SubmissionCreated,
  SubmissionFilesResponse,
  SubmissionListItem,
  SubmissionStateResponse,
  TeacherValidationRequest,
  TeacherValidationResponse,
  TutorStatusResponse,
  UserPublic,
} from "../types/api";

const API_BASE =
  (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ||
  "/api";

const BACKEND_ROOT = API_BASE.replace(/\/api$/, "");
const TOKEN_STORAGE_KEY = "codecheck_auth_token";
const LAST_SUBMISSION_KEY = "codecheck_last_submission_id";
// --- Tuteur IA ---

export type TutorChatMessage = {
  role: "user" | "assistant";
  content: string;
};

export type TutorChatResponse = {
  answer: string;
  used_remote_llm?: boolean;
};

export type TutorLanguage = "fr" | "en" | "wo";

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export function getLastSubmissionId(): string | null {
  return localStorage.getItem(LAST_SUBMISSION_KEY);
}

export function setLastSubmissionId(submissionId: string): void {
  localStorage.setItem(LAST_SUBMISSION_KEY, submissionId);
}

export function getGithubLoginUrl(): string {
  return `${BACKEND_ROOT}/api/auth/github/login`;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  extraHeaders: Record<string, string> = {}
): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...extraHeaders,
  };

  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!response.ok) {
    let message = `Erreur serveur (${response.status}).`;
    try {
      const data = await response.json();
      if (typeof data?.detail === "string") {
        message = data.detail;
      } else if (Array.isArray(data?.detail) && data.detail[0]?.msg) {
        message = String(data.detail[0].msg);
      }
    } catch {
      // Garde le message generique si la reponse n'est pas en JSON
    }
    throw new ApiError(message, response.status);
  }

  return (await response.json()) as T;
}

// --- Authentification ---

export function getGithubStatus(): Promise<GithubStatusResponse> {
  return request<GithubStatusResponse>("/auth/github/status");
}

export function getMe(): Promise<UserPublic> {
  return request<UserPublic>("/auth/me");
}

export function loginTeacher(
  email: string,
  password: string
): Promise<AuthTokenResponse> {
  return request<AuthTokenResponse>("/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export function registerTeacher(payload: {
  full_name: string;
  email: string;
  password: string;
  invite_code: string;
  class_code?: string;
  class_name?: string;
}): Promise<AuthTokenResponse> {
  return request<AuthTokenResponse>("/auth/register", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function loginGithubDemo(
  github_login: string,
  full_name?: string
): Promise<AuthTokenResponse> {
  return request<AuthTokenResponse>("/auth/github/demo", {
    method: "POST",
    body: JSON.stringify({ github_login, full_name }),
  });
}

export function getGithubRepos(): Promise<GithubRepoItem[]> {
  return request<GithubRepoItem[]>("/auth/github/repos");
}

// --- TP (Assignments) ---

export function listAssignments(params?: {
  class_code?: string;
  mine_only?: boolean;
}): Promise<AssignmentOut[]> {
  const qs = new URLSearchParams();
  if (params?.class_code) qs.set("class_code", params.class_code);
  if (params?.mine_only) qs.set("mine_only", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<AssignmentOut[]>(`/assignments${suffix}`);
}

export function getAssignment(assignmentId: string): Promise<AssignmentOut> {
  return request<AssignmentOut>(`/assignments/${encodeURIComponent(assignmentId)}`);
}

export function createAssignment(
  payload: AssignmentCreate
): Promise<AssignmentOut> {
  return request<AssignmentOut>("/assignments", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// --- Soumissions & Pipeline ---

export function createSubmission(
  payload: SubmissionCreate
): Promise<SubmissionCreated> {
  return request<SubmissionCreated>("/submissions", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listSubmissions(params?: {
  assignment_id?: string;
  class_code?: string;
}): Promise<SubmissionListItem[]> {
  const qs = new URLSearchParams();
  if (params?.assignment_id) qs.set("assignment_id", params.assignment_id);
  if (params?.class_code) qs.set("class_code", params.class_code);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<SubmissionListItem[]>(`/submissions${suffix}`);
}

export function getSubmission(
  submissionId: string
): Promise<SubmissionStateResponse> {
  return request<SubmissionStateResponse>(
    `/submissions/${encodeURIComponent(submissionId)}`
  );
}

export function getSubmissionFiles(
  submissionId: string
): Promise<SubmissionFilesResponse> {
  return request<SubmissionFilesResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/files`
  );
}

export function getQuestions(submissionId: string): Promise<QuestionPublic[]> {
  return request<QuestionPublic[]>(
    `/submissions/${encodeURIComponent(submissionId)}/questions`
  );
}

export function submitAnswers(
  submissionId: string,
  answers: AnswerItem[]
): Promise<AnswersSubmittedResponse> {
  return request<AnswersSubmittedResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/answers`,
    {
      method: "POST",
      body: JSON.stringify({ answers }),
    }
  );
}

export function getChallenge(submissionId: string): Promise<ChallengeResponse> {
  return request<ChallengeResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/challenge`
  );
}

export function submitChallenge(
  submissionId: string,
  code: string
): Promise<ChallengeResult> {
  return request<ChallengeResult>(
    `/submissions/${encodeURIComponent(submissionId)}/challenge`,
    {
      method: "POST",
      body: JSON.stringify({ code }),
    }
  );
}

export function getReport(submissionId: string): Promise<ReportResponse> {
  return request<ReportResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/report`
  );
}

// --- Examinateur adaptatif (Etape 5) ---

export function startExaminer(
  submissionId: string
): Promise<ExaminerStateResponse> {
  return request<ExaminerStateResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/examiner/start`,
    { method: "POST" }
  );
}

export function getExaminerState(
  submissionId: string
): Promise<ExaminerStateResponse> {
  return request<ExaminerStateResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/examiner`
  );
}

export function submitExaminerAnswer(
  submissionId: string,
  answer: string,
  free_text_note = ""
): Promise<ExaminerStateResponse> {
  return request<ExaminerStateResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/examiner/answer`,
    {
      method: "POST",
      body: JSON.stringify({ answer, free_text_note }),
    }
  );
}

// --- Vue classe enseignant (Etape 7) ---

export function getClassAnalytics(
  assignmentId?: string
): Promise<ClassAnalyticsResponse> {
  const qs = assignmentId
    ? `?assignment_id=${encodeURIComponent(assignmentId)}`
    : "";
  return request<ClassAnalyticsResponse>(`/analytics/class${qs}`);
}

export function validateReport(
  reportId: string,
  payload: TeacherValidationRequest
): Promise<TeacherValidationResponse> {
  return request<TeacherValidationResponse>(
    `/reports/${encodeURIComponent(reportId)}/validate`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    }
  );
}
export function rebuildAssignmentImage(
  assignmentId: string
): Promise<AssignmentOut> {
  return request<AssignmentOut>(
    `/assignments/${encodeURIComponent(assignmentId)}/rebuild-image`,
    { method: "POST" }
  );
}

// --- Tuteur IA post-TP ---

export function getTutorStatus(
  submissionId: string
): Promise<TutorStatusResponse> {
  return request<TutorStatusResponse>(
    `/tutor/status/${encodeURIComponent(submissionId)}`
  );
}

export function sendTutorChat(
  submissionId: string,
  message: string,
  history: TutorChatMessage[],
  language: TutorLanguage = "fr"
): Promise<TutorChatResponse> {
  return request<TutorChatResponse>("/tutor/chat", {
    method: "POST",
    body: JSON.stringify({
      submission_id: submissionId,
      message,
      history,
      language,
    }),
  });
}

// --- Soutenance Orale Vocale (AI Viva Voce) & Mode Injection de Bug (Bug Hunt) ---

export interface OralQuestionItem {
  index: number;
  file: string;
  function: string;
  lineno: number;
  category: string;
  prompt: string;
  is_followup: boolean;
}

export interface OralTranscriptTurn {
  question_index: number;
  file: string;
  function: string;
  lineno: number;
  question: string;
  student_transcript: string;
  input_mode: "voice" | "text";
  duration_seconds: number;
  is_followup: boolean;
  triggered_followup?: string | null;
  answered_at: string;
}

export interface OralDefenseState {
  submission_id: string;
  status: "not_started" | "in_progress" | "completed";
  language?: string;
  current_index: number;
  total_questions: number;
  awaiting_followup: boolean;
  current_question: OralQuestionItem | null;
  transcript: OralTranscriptTurn[];
  summary_fr: string;
  needs_followup: boolean;
  last_feedback: string;
}

export interface BugHuntStartResponse {
  submission_id: string;
  target_file: string;
  prompt: string;
  buggy_code: string;
  broken_symptoms: string[];
  time_limit_seconds: number;
  remaining_seconds: number;
  expired: boolean;
  attempts_used: number;
  max_attempts: number;
}

export interface BugHuntSubmitResponse {
  fixed: boolean;
  tests_passed: number;
  tests_total: number;
  failed_details: string[];
  diff: string;
  verdict_fr: string;
  attempts_used: number;
  max_attempts: number;
}

export function startOralDefense(
  submissionId: string,
  language: "fr" | "en" | "wo" = "fr"
): Promise<OralDefenseState> {
  return request<OralDefenseState>(
    `/submissions/${encodeURIComponent(submissionId)}/oral/start`,
    {
      method: "POST",
      body: JSON.stringify({ language }),
    }
  );
}

export function getOralDefense(submissionId: string): Promise<OralDefenseState> {
  return request<OralDefenseState>(
    `/submissions/${encodeURIComponent(submissionId)}/oral`
  );
}

export function submitOralAnswer(
  submissionId: string,
  transcript: string,
  input_mode: "voice" | "text" = "voice",
  duration_seconds = 0
): Promise<OralDefenseState> {
  return request<OralDefenseState>(
    `/submissions/${encodeURIComponent(submissionId)}/oral/answer`,
    {
      method: "POST",
      body: JSON.stringify({ transcript, input_mode, duration_seconds }),
    }
  );
}

export function startBugHunt(
  submissionId: string
): Promise<BugHuntStartResponse> {
  return request<BugHuntStartResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/bug-hunt/start`,
    { method: "POST" }
  );
}

export function submitBugHunt(
  submissionId: string,
  code: string
): Promise<BugHuntSubmitResponse> {
  return request<BugHuntSubmitResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/bug-hunt/submit`,
    {
      method: "POST",
      body: JSON.stringify({ code }),
    }
  );
}

// --- Upload securise dossier / .zip pour soumission TP ---

async function requestMultipart<T>(path: string, formData: FormData): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };

  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers,
    body: formData,
  });

  if (!response.ok) {
    let message = `Erreur serveur (${response.status}).`;
    try {
      const data = await response.json();
      if (typeof data?.detail === "string") {
        message = data.detail;
      } else if (Array.isArray(data?.detail) && data.detail[0]?.msg) {
        message = String(data.detail[0].msg);
      }
    } catch {
      // ignore
    }
    throw new ApiError(message, response.status);
  }
  return (await response.json()) as T;
}

export function uploadSubmission(params: {
  assignment_id: string;
  student_name: string;
  files: File[];
}): Promise<SubmissionCreated> {
  const formData = new FormData();
  formData.append("assignment_id", params.assignment_id);
  formData.append("student_name", params.student_name);
  for (const file of params.files) {
    const relPath =
      (file as File & { webkitRelativePath?: string }).webkitRelativePath ||
      file.name;
    formData.append("files", file, file.name);
    formData.append("relative_paths", relPath);
  }
  return requestMultipart<SubmissionCreated>("/submissions/upload", formData);
}

// --- Mode Audit de Projet Autonome (cahier des charges + securite + correctif) ---

export interface AuditRequirementExecution {
  requirement_id: string;
  file: string;
  function: string;
  args: unknown[];
  description: string;
  expected: string;
  actual: string;
  passed: boolean;
  diagnosis_fr: string;
}

export interface AuditRequirementItem {
  id: string;
  text: string;
  status: "verifiee" | "en_echec" | "non_verifiee";
  reason_fr: string;
  tests_passed: number;
  tests_total: number;
  executions: AuditRequirementExecution[];
}

export interface SecurityFindingItem {
  id: string;
  rule_id: string;
  severity: "critique" | "haute" | "moyenne" | "faible";
  category: string;
  title: string;
  description_fr: string;
  file: string;
  line: number;
  snippet: string;
  remediation_fr: string;
}

export interface ProjectAuditResponse {
  audit_id: string;
  project_name: string;
  source_type: string;
  specs_text: string;
  overall_score: number;
  summary_fr: string;
  coverage_counts: {
    verifiee: number;
    en_echec: number;
    non_verifiee: number;
  };
  requirements: AuditRequirementItem[];
  tests_summary: {
    passed: number;
    total: number;
    executions: AuditRequirementExecution[];
  };
  anomalies_grouped: {
    group: string;
    file: string;
    function: string;
    count: number;
    root_cause_fr: string;
    requirements: string[];
  }[];
  security: {
    security_score: number;
    counts: Record<string, number>;
    total: number;
    findings: SecurityFindingItem[];
  };
  files: { path: string; content: string; lines?: number }[];
  created_at?: string | null;
}

export interface ProveFixResponse {
  target_file: string;
  proved: boolean;
  verdict_fr: string;
  diff: string;
  before: {
    overall_score: number;
    tests_passed: number;
    tests_total: number;
    security_issues: number;
    coverage_counts: { verifiee: number; en_echec: number; non_verifiee: number };
  };
  after: {
    overall_score: number;
    tests_passed: number;
    tests_total: number;
    security_issues: number;
    coverage_counts: { verifiee: number; en_echec: number; non_verifiee: number };
    requirements: AuditRequirementItem[];
    security: ProjectAuditResponse["security"];
  };
}

export function runProjectAudit(params: {
  project_name: string;
  specs_text: string;
  use_demo?: boolean;
  files?: File[];
  specs_file?: File | null;
}): Promise<ProjectAuditResponse> {
  const formData = new FormData();
  formData.append("project_name", params.project_name);
  formData.append("specs_text", params.specs_text);
  formData.append("use_demo", params.use_demo ? "true" : "false");
  for (const file of params.files || []) {
    const relPath =
      (file as File & { webkitRelativePath?: string }).webkitRelativePath ||
      file.name;
    formData.append("files", file, file.name);
    formData.append("relative_paths", relPath);
  }
  if (params.specs_file) {
    formData.append("specs_file", params.specs_file, params.specs_file.name);
  }
  return requestMultipart<ProjectAuditResponse>("/audit/run", formData);
}

export function listMyAudits(): Promise<
  {
    audit_id: string;
    project_name: string;
    source_type: string;
    overall_score: number;
    coverage_counts: Record<string, number>;
    security_total: number;
    created_at?: string | null;
  }[]
> {
  return request("/audit/mine");
}

export function getProjectAudit(auditId: string): Promise<ProjectAuditResponse> {
  return request<ProjectAuditResponse>(`/audit/${encodeURIComponent(auditId)}`);
}

export function proveAuditFix(
  auditId: string,
  target_file: string,
  proposed_code: string
): Promise<ProveFixResponse> {
  return request<ProveFixResponse>(
    `/audit/${encodeURIComponent(auditId)}/prove-fix`,
    {
      method: "POST",
      body: JSON.stringify({ target_file, proposed_code }),
    }
  );
}

// --- Routeur Multi-LLMs & Mode Hors-Ligne Ollama (#22) ---

export interface LLMProviderStatus {
  provider: string;
  model: string;
  is_cloud: boolean;
  status: string;
  avg_latency_ms: number | null;
  consecutive_failures: number;
}

export interface LLMHealthResponse {
  mode: "auto" | "offline" | "single";
  active_provider: string;
  ollama_reachable: boolean;
  ollama_models: string[];
  providers: LLMProviderStatus[];
}

export function getLlmHealth(): Promise<LLMHealthResponse> {
  return request<LLMHealthResponse>("/system/llm-health");
}

export function setLlmMode(
  mode: "auto" | "offline" | "single"
): Promise<{ mode: string; health: LLMHealthResponse }> {
  return request<{ mode: string; health: LLMHealthResponse }>(
    "/system/llm-mode",
    {
      method: "POST",
      body: JSON.stringify({ mode }),
    }
  );
}

// --- Correctifs prouves & Anomalies regroupees sur soumission TP (#12 & #24) ---

export interface AnomalyClusterItem {
  cluster_id: string;
  exception_type: string;
  cluster_title_fr: string;
  file_path: string;
  line_number: number | null;
  affected_tests: string[];
  count: number;
  sample_error: string;
  root_cause_fr: string;
  hint_fr: string;
}

export interface SubmissionFixProofItem {
  proof_id: string;
  author_role?: string;
  immutable_official_score?: number | null;
  before: { passed: number; total: number };
  after: { passed: number; total: number };
  is_proven_green: boolean;
  unified_diff: string;
  execution_ms: number;
  created_at?: string | null;
}

export interface SubmissionFixProofsResponse {
  submission_id: string;
  can_prove_fix: boolean;
  reason: string;
  immutable_official_score: number | null;
  anomalies_grouped: AnomalyClusterItem[];
  editable_files: Record<string, string>;
  fix_proofs: SubmissionFixProofItem[];
}

export function getSubmissionFixProofs(
  submissionId: string
): Promise<SubmissionFixProofsResponse> {
  return request<SubmissionFixProofsResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/fix-proofs`
  );
}

export function proveSubmissionFix(
  submissionId: string,
  patched_files: Record<string, string>
): Promise<SubmissionFixProofItem> {
  return request<SubmissionFixProofItem>(
    `/submissions/${encodeURIComponent(submissionId)}/prove-fix`,
    {
      method: "POST",
      body: JSON.stringify({ patched_files }),
    }
  );
}

// --- Spec 01 (#18) : Signaux neutres de correlation Mode Audit -> TP (enseignant) ---

export interface AuditSignalItem {
  audit_id?: string;
  ast_similarity_pct?: number;
  signature_similarity_pct?: number;
  spec_similarity_pct?: number;
  same_account?: boolean;
  signal_fr?: string;
  [key: string]: unknown;
}

export interface SubmissionAuditSignalsResponse {
  submission_id: string;
  assignment_id: string;
  allow_self_audit: boolean;
  count: number;
  signals: AuditSignalItem[];
}

export function getSubmissionAuditSignals(
  submissionId: string
): Promise<SubmissionAuditSignalsResponse> {
  return request<SubmissionAuditSignalsResponse>(
    `/submissions/${encodeURIComponent(submissionId)}/audit-signals`
  );
}

// --- Export CSV Enseignant (GET /api/analytics/class/export.csv) ---

export async function downloadClassAnalyticsCsv(
  assignmentId?: string
): Promise<string> {
  const qs = assignmentId
    ? `?assignment_id=${encodeURIComponent(assignmentId)}`
    : "";
  const token = getStoredToken();
  const headers: Record<string, string> = {};
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE}/analytics/class/export.csv${qs}`, {
    method: "GET",
    headers,
  });
  if (!res.ok) {
    let detail = `Erreur export CSV (${res.status})`;
    try {
      const data = (await res.json()) as { detail?: string };
      if (data?.detail) detail = data.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }

  const cd = res.headers.get("Content-Disposition") || "";
  const match = cd.match(/filename="?([^";]+)"?/i);
  const filename = match?.[1] || "codecheck-export.csv";

  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  // B61 : differe la revocation de l'ObjectURL pour ne pas couper les telechargements Safari/Firefox
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  return filename;
}

// --- Desktop Salle d'Examen & Telemetrie comportementale discrete (PDF #2 & #20) ---

export interface ExamTelemetryEventPayload {
  event_type:
    | "window_blur"
    | "alt_tab"
    | "fullscreen_exit"
    | "visibility_hidden"
    | "large_paste"
    | "focus_restored"
    | "exam_started"
    | "exam_ended";
  source?: "desktop_pywebview" | "web_browser";
  phase?: "questions" | "challenge" | "general";
  duration_ms?: number;
  pasted_chars?: number;
  detail?: string;
}

export function sendExamTelemetryEvents(
  submissionId: string,
  events: ExamTelemetryEventPayload[]
): Promise<{ recorded: number; status: string }> {
  return request<{ recorded: number; status: string }>(
    `/desktop/submissions/${encodeURIComponent(submissionId)}/exam-events`,
    {
      method: "POST",
      body: JSON.stringify({ events }),
    }
  );
}

// --- Questions QLC Nouvelle Generation (Mutation, Chasse au bug, Iterations — PDF #8) ---

export function generateNextGenQuestions(
  submissionId: string
): Promise<QuestionPublic[]> {
  return request<QuestionPublic[]>(
    `/submissions/${encodeURIComponent(submissionId)}/questions/nextgen`,
    {
      method: "POST",
    }
  );
}
