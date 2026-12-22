export type SubmissionStatus =
  | "queued"
  | "testing"
  | "analyzing"
  | "ready"
  | "failed";

export interface ClassSummary {
  id: string;
  code: string;
  name: string;
}

export interface UserPublic {
  id: string;
  role: "student" | "teacher";
  full_name: string;
  email?: string | null;
  github_login?: string | null;
  avatar_url?: string | null;
  classes: ClassSummary[];
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: string;
  user: UserPublic;
}

export interface GithubStatusResponse {
  configured: boolean;
  demo_auth_enabled: boolean;
  login_url: string;
}

export interface GithubRepoItem {
  name: string;
  full_name: string;
  html_url: string;
  language?: string | null;
}

export interface AssignmentOut {
  id: string;
  class_code: string;
  teacher_name: string;
  title: string;
  language: string;
  challenge_target_file: string;
  description?: string | null;
  instructions?: string | null;
  challenge_prompt?: string | null;
  dependencies?: string[];
  docker_image?: string;
  image_status?: "building" | "ready" | "failed" | string;
  image_build_log?: string | null;
}

export interface AssignmentCreate {
  id?: string;
  class_code: string;
  title: string;
  description: string;
  instructions: string;
  language: string;
  challenge_target_file?: string;
  challenge_prompt?: string;
  dependencies?: string[];
}

export interface SubmissionCreate {
  assignment_id: string;
  repo_url: string;
  student_name: string;
}

export interface SubmissionCreated {
  submission_id: string;
  status: SubmissionStatus;
}

export interface SubmissionStateResponse {
  submission_id: string;
  assignment_id: string;
  student_name: string;
  repo_url: string;
  status: SubmissionStatus;
  tests_passed: number;
  tests_total: number;
  answers_locked?: boolean;
  error?: string | null;
  created_at: string;
}

export interface SubmissionListItem {
  submission_id: string;
  assignment_id: string;
  class_code?: string | null;
  student_name: string;
  status: SubmissionStatus;
  tests_passed: number;
  tests_total: number;
  score_total?: number | null;
  flags: string[];
  teacher_validation?: string | null;
  has_code_snapshot?: boolean;
  error?: string | null;
  created_at: string;
}

export interface QuestionTarget {
  file: string;
  function: string;
  lineno: number;
}

export interface QuestionPublic {
  question_id: string;
  type: string;
  target: QuestionTarget;
  text: string;
  choices: string[];
  computed_by: string;
  code_snippet?: string;
  start_lineno?: number;
}

export interface AnswerItem {
  question_id: string;
  answer: string;
}

export interface AnswersSubmittedResponse {
  submission_id: string;
  answered: number;
  correct: number;
  total: number;
}

export interface ChallengeResponse {
  prompt: string;
  target_file: string;
  starter_code: string;
  time_limit_seconds?: number;
  remaining_seconds?: number;
  expired?: boolean;
}

export interface ChallengeResult {
  passed: boolean;
  tests_passed: number;
  tests_total: number;
}

export interface ReportScores {
  tests: number;
  questions: number;
  challenge: number;
  total: number;
}

export interface QuestionDetailReport {
  question_id: string;
  target: QuestionTarget;
  correct: boolean;
  expected: string;
  given: string;
  evidence?: string | null;
  computed_by: string;
}

export interface AgentTraceItem {
  agent: string;
  role: string;
  action: string;
  status: string;
  duration_ms: number;
  summary: string;
  uses_llm: boolean;
  timestamp?: string | null;
}

export interface ReportResponse {
  report_id: string;
  submission_id: string;
  student_name: string;
  status?: SubmissionStatus;
  error?: string | null;
  scores: ReportScores;
  details: QuestionDetailReport[];
  explanation: string;
  refactor_suggestions: string[];
  flags: string[];
  teacher_validation?: string | null;
  teacher_note?: string | null;
  agent_trace?: AgentTraceItem[];
}

export interface CodeFileItem {
  path: string;
  content: string;
  lines: number;
}

export interface SubmissionFilesResponse {
  submission_id: string;
  assignment_id: string;
  student_name: string;
  repo_url: string;
  status: SubmissionStatus;
  error?: string | null;
  target_file: string;
  files: CodeFileItem[];
  challenge_submitted_code?: string | null;
}

export type TeacherDecision = "approved" | "oral_review_needed" | "adjusted";

export interface TeacherValidationRequest {
  decision: TeacherDecision;
  teacher_note: string;
}

export interface TeacherValidationResponse {
  report_id: string;
  teacher_validation: TeacherDecision;
  teacher_note: string;
  validated_at: string;
}
