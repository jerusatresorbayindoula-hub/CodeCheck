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
  "http://localhost:8000/api";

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
  return request<SubmissionStateResponse>(`/submissions/${submissionId}`);
}

export function getSubmissionFiles(
  submissionId: string
): Promise<SubmissionFilesResponse> {
  return request<SubmissionFilesResponse>(`/submissions/${submissionId}/files`);
}

export function getQuestions(submissionId: string): Promise<QuestionPublic[]> {
  return request<QuestionPublic[]>(`/submissions/${submissionId}/questions`);
}

export function submitAnswers(
  submissionId: string,
  answers: AnswerItem[]
): Promise<AnswersSubmittedResponse> {
  return request<AnswersSubmittedResponse>(
    `/submissions/${submissionId}/answers`,
    {
      method: "POST",
      body: JSON.stringify({ answers }),
    }
  );
}

export function getChallenge(submissionId: string): Promise<ChallengeResponse> {
  return request<ChallengeResponse>(`/submissions/${submissionId}/challenge`);
}

export function submitChallenge(
  submissionId: string,
  code: string
): Promise<ChallengeResult> {
  return request<ChallengeResult>(`/submissions/${submissionId}/challenge`, {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export function getReport(submissionId: string): Promise<ReportResponse> {
  return request<ReportResponse>(`/submissions/${submissionId}/report`);
}

// --- Examinateur adaptatif (Etape 5) ---

export function startExaminer(
  submissionId: string
): Promise<ExaminerStateResponse> {
  return request<ExaminerStateResponse>(
    `/submissions/${submissionId}/examiner/start`,
    { method: "POST" }
  );
}

export function getExaminerState(
  submissionId: string
): Promise<ExaminerStateResponse> {
  return request<ExaminerStateResponse>(
    `/submissions/${submissionId}/examiner`
  );
}

export function submitExaminerAnswer(
  submissionId: string,
  answer: string,
  free_text_note = ""
): Promise<ExaminerStateResponse> {
  return request<ExaminerStateResponse>(
    `/submissions/${submissionId}/examiner/answer`,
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
    `/reports/${reportId}/validate`,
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
