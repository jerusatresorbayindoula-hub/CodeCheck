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

export interface TestCaseSpec {
  name?: string;
  function: string;
  args: unknown[];
  expected: unknown;
  is_exception?: boolean;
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
  public_test_cases?: TestCaseSpec[];
  hidden_test_cases_count?: number;
  dependencies?: string[];
  docker_image?: string;
  image_status?: "building" | "ready" | "failed" | string;
  image_build_log?: string | null;
  allow_self_audit?: boolean;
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
  public_test_cases?: TestCaseSpec[];
  hidden_test_cases?: TestCaseSpec[];
  dependencies?: string[];
  allow_self_audit?: boolean;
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
  challenge_started_at?: string | null;
  bug_hunt_active?: boolean;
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

export interface SupportedLanguageInfo {
  id: string;
  label: string;
  extensions: string[];
  default_target_file: string;
  docker_image: string;
  dockerfile: string;
  monaco_language: string;
  package_manager: string | null;
  supports_dynamic_deps: boolean;
  example_exception: string;
  suggested_dependencies: string[];
}

export interface ChallengeResponse {
  prompt: string;
  target_file: string;
  language?: string;
  starter_code: string;
  time_limit_seconds?: number;
  remaining_seconds?: number;
  expired?: boolean;
  attempts_used?: number;
  max_attempts?: number;
  bug_hunt_active?: boolean;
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

export interface ExaminerPendingQuestion {
  id: string;
  proof_key: string;
  function: string;
  file: string;
  lineno: number;
  question: string;
  choices: string[];
  free_text: boolean;
  reason: string;
  code_snippet: string;
  start_lineno: number;
  served_at?: string | null;
  time_limit_seconds?: number;
  remaining_seconds?: number;
}

export interface ExaminerHistoryItem {
  id: string;
  function: string;
  file: string;
  lineno: number;
  question: string;
  given: string;
  free_text: boolean;
  free_text_note: string;
  is_correct?: boolean | null;
  expected: string;
  evidence?: string | null;
  reason: string;
  elapsed_seconds?: number | null;
  is_late?: boolean | null;
}

export interface ExaminerStateResponse {
  submission_id: string;
  status: "in_progress" | "concluded";
  step_count: number;
  max_steps: number;
  min_questions: number;
  questions_answered: number;
  intention_question?: string | null;
  intention_answered?: boolean;
  pending_question?: ExaminerPendingQuestion | null;
  history: ExaminerHistoryItem[];
  bilan: string;
}

export interface OralSheetPoint {
  file: string;
  function: string;
  lineno: number;
  evidence: string;
  issue: string;
  suggested_question: string;
}

export interface FreeTextAnswerItem {
  function: string;
  lineno: number;
  question: string;
  answer: string;
  note: string;
  evidence?: string | null;
}

export interface OralSheetOut {
  duration_minutes: number;
  summary: string;
  points: OralSheetPoint[];
  free_text_answers: FreeTextAnswerItem[];
}

export interface ClassMissedCase {
  function: string;
  case: string;
  missed_count: number;
}

export interface ClassAnalyticsResponse {
  total_submissions: number;
  completed_evaluations: number;
  average_score?: number | null;
  oral_review_recommended_count: number;
  most_missed_cases: ClassMissedCase[];
}

export interface ReportResponse {
  report_id: string;
  submission_id: string;
  student_name: string;
  status?: SubmissionStatus;
  evaluation_complete?: boolean;
  error?: string | null;
  scores: ReportScores;
  details: QuestionDetailReport[];
  explanation: string;
  refactor_suggestions: string[];
  flags: string[];
  teacher_validation?: string | null;
  teacher_note?: string | null;
  agent_trace?: AgentTraceItem[];
  oral_sheet?: OralSheetOut | null;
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

export interface TutorStatusResponse {
  allowed: boolean;
  reason: string;
  submission_id: string;
  assignment_id: string;
  assignment_title: string;
  score_total?: number | null;
  evaluation_complete: boolean;
}
