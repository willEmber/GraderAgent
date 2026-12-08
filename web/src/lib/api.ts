// 管理端 API 客户端。登录凭据换来的会话令牌只保存在 sessionStorage，关闭标签页即失效。

export type TestStatus = "PASS" | "FAIL" | "REVIEW" | "NOT_RUN" | "INFRA_ERROR";
export type SubmissionStatus =
  | "IMPORTED"
  | "NEEDS_REVIEW"
  | "READY_FOR_REVIEW"
  | "APPROVED"
  | "EXPORTED";
export type StageState =
  | "complete"
  | "retryable"
  | "error"
  | "cached"
  | "running"
  | "pending"
  | "skipped";

export interface CategoryPoints {
  max: number;
  points: number;
  resolved: boolean;
}

/** 取自提交的实验报告（学生自填）；key 用于登记个人调整分。 */
export interface Member {
  name: string;
  student_id: string;
  role: string;
  key: string;
}

/** 一份作业怎么称呼：有成员名单时是成员姓名，否则是上传的文件名。 */
export interface Identity {
  label: string;
  members: Member[];
  group_no: string;
  class_name: string;
}

export interface SubmissionRow extends Identity {
  id: string;
  status: SubmissionStatus;
  flags: string[];
  graded: boolean;
  proposed_total: number | null;
  resolved_points: number;
  unresolved_items: number;
  tests: Record<string, TestStatus>;
  test_counts: Partial<Record<TestStatus, number>>;
  categories: Record<string, CategoryPoints>;
  reviewer: string | null;
  imported_at: string;
  busy: boolean;
  active: boolean;
  owner_key: string | null;
}

export interface AuditEvent {
  id: string;
  target: string;
  action: string;
  actor: string;
  reason: string;
  time: string;
  label?: string | null;
  before?: unknown;
  after?: unknown;
}

export interface JobSubmission {
  id: string;
  label: string;
  state: "queued" | "running" | "done" | "error";
  started: string | null;
  ended: string | null;
  result: { status?: string; error?: string } | null;
  stages: { stage: string; state: StageState }[];
}

export interface Job {
  id: string;
  batch_id: string;
  state: "queued" | "running" | "done" | "error";
  created: string;
  started: string | null;
  ended: string | null;
  error: string | null;
  options: { only: string | null; force: boolean; from_stage: string | null; offline: boolean };
  submissions: JobSubmission[];
}

export interface Overview {
  counts: { assignments: number; batches: number; submissions: number };
  status_counts: Partial<Record<SubmissionStatus, number>>;
  flag_counts: Record<string, number>;
  test_status_counts: Partial<Record<TestStatus, number>>;
  average_total: number | null;
  average_count: number;
  provisional_count: number;
  resolved_count: number;
  totals: number[];
  category_rates: { id: string; title: string; rate: number; count: number }[];
  test_cases: { id: string; title: string }[];
  matrix: Pick<SubmissionRow, "id" | "label" | "status" | "tests">[];
  recent_audit: AuditEvent[];
  active_jobs: Job[];
  batch_id: string | null;
  batches: BatchSummary[];
  max_points: number | null;
}

export type Runner = "materials" | "c_stdio" | "legacy_c_project";

export interface TaskVersion {
  id: string;
  task_id: string;
  title: string;
  version: string;
  version_no: number;
  max_points: number;
  config_hash: string;
  runner: Runner;
}

export interface BatchSummary {
  id: string;
  assignment_id: string;
  name: string;
  version: TaskVersion;
  created_at: string;
  submission_count: number;
  active_count: number;
  import_errors: { input_index: number; error: string }[];
  status_counts: Partial<Record<SubmissionStatus, number>>;
  average_total: number | null;
  average_count: number;
  provisional_count: number;
  resolved_count: number;
  active_job: string | null;
}

export interface ExportFile {
  name: string;
  size: number;
  purpose?: "draft" | "official";
  export_id?: string;
}

export interface BatchDetail extends BatchSummary {
  submissions: SubmissionRow[];
  test_cases: { id: string; title: string; tier: string }[];
  categories: { id: string; title: string; max_score: number }[];
  draft: boolean;
  asset_provenance: string;
  exports: ExportFile[];
  stages: string[];
  document_formats: string[];
  submission_mode: "individual" | "group";
}

/** 作业管理页的数据：全部作业都在同一份列表里；还没上传过作业时 batch 为空。 */
export interface Homework {
  batch: BatchDetail | null;
  /** 是否已有可用的评分标准。 */
  ready: boolean;
  /** 仅上传接口返回：按上传顺序给出每个压缩包的结果。 */
  outcomes?: { outcome: "added" | "duplicate" | "rejected"; id?: string; unsafe?: boolean; reason?: string }[];
}

export interface GradeItem {
  id: string;
  title: string;
  max_score: number;
  score: number | null;
  suggested_score: number | null;
  teacher_score: number | null;
  resolved_points: number;
  teacher_reason: string | null;
  teacher_only: boolean;
  tests: { id: string; title: string; status: TestStatus }[];
  findings: { level: Finding["level"]; rationale: string }[];
}

export interface GradeRow extends Identity {
  id: string;
  provisional: boolean;
  ranking_score: number | null;
  status: SubmissionStatus;
  flags: string[];
  total: number | null;
  rank: number | null;
  resolved_points: number;
  unresolved_items: number;
  graded: boolean;
  categories: { id: string; points: number; resolved: boolean; items: GradeItem[] }[];
}

export interface GradeSheet {
  categories: { id: string; title: string; max_score: number }[];
  rows: GradeRow[];
  stats: { provisional: number; ranked: number; highest: number | null; lowest: number | null; average: number | null };
}

export interface Score {
  id: string;
  title: string;
  category: string;
  max_score: number;
  suggested_score: number | null;
  resolved_points: number;
  teacher_score: number | null;
  reason: string;
  evidence_refs: string[];
  review_status: "NEEDS_REVIEW" | "READY_FOR_REVIEW" | "APPROVED";
  criteria?: CriterionScore[];
  pending_max_points?: number | null;
}

export interface CriterionScore {
  id: string;
  max_points: number;
  resolved_points: number;
  pending_max_points: number;
  suggested_points: number | null;
  teacher_points: number | null;
  teacher_reason: string | null;
  needs_recheck: boolean;
  reason: string;
  cases: Record<string, number | null>;
}

export interface TestResult {
  id: string;
  title: string;
  status: TestStatus;
  attribution: "student" | "adapter" | "upstream" | "infra" | "undetermined";
  oracle: "deterministic" | "llm_grounded";
  reason: string;
  evidence_refs: string[];
  run_ids: string[];
  observed: Record<string, unknown>;
  tier: string;
}

export interface Citation {
  artifact: string;
  start_line: number;
  end_line: number;
  excerpt: string;
}

export interface Finding {
  criterion_id: string;
  level: string;
  rationale: string;
  citations: Citation[];
  checked_artifacts: string[];
  verified: boolean;
}

export interface Evidence {
  id: string;
  kind: string;
  path: string;
  strength: "direct" | "indirect" | "asserted";
  line_or_section?: string;
  content_excerpt?: string;
  test_id?: string;
  hash?: string;
}

export interface Criterion {
  id: string;
  title: string;
  description?: string | null;
  points: number;
  source: "tests" | "finding" | "teacher_only";
  cases: string[];
  roles: string[];
  levels?: TaskLevel[];
}

export interface Rubric {
  version: string;
  draft: boolean;
  levels: Record<string, number>;
  categories: {
    id: string;
    title: string;
    max_score: number;
    items: { id: string; title: string; max_score: number; criteria: Criterion[] }[];
  }[];
  optional_records: string[];
}

export interface SubmissionDetail extends Identity {
  submission_id: string;
  status: SubmissionStatus;
  archive_hash: string;
  config_hash: string | null;
  draft: boolean;
  scores: Score[];
  proposed_total: number | null;
  flags: string[];
  teacher_tests: TestResult[];
  student_claims: { artifact: string; strength: string; excerpt: string }[];
  findings: Finding[];
  optional_records: Record<string, string>;
  evidence: Evidence[];
  reviewer: string | null;
  personal_adjustments: {
    student_alias: string;
    teacher_adjustment: number;
    actor: string;
    reason: string;
  }[];
  assignment_id: string;
  batch_ids: string[];
  rubric: Rubric;
  test_counts: Partial<Record<TestStatus, number>>;
  manual_review_reasons: string[];
  import_error: string | null;
  pipeline_error: string | null;
  privacy: string | null;
  busy: boolean;
  runner: Runner;
  stages: string[];
  max_points: number | null;
  pending_max_points: number | null;
  result_revision: number | null;
  materials: MaterialRule[];
  build_entry: string | null;
}

export interface ArtifactMeta {
  alias: string;
  path: string;
  role: string;
  media_type: string;
  encoding: string | null;
  extraction_status: string;
  lines: number;
  sha256: string;
}

export interface ArtifactBody {
  alias: string;
  role: string;
  media_type: string;
  extraction_status: string;
  text: string | null;
}

export interface RunResult {
  id: string;
  phase?: string;
  argv: string[];
  exit_code: number | null;
  signal: number | null;
  timed_out: boolean;
  output_limited: boolean;
  interaction_error: boolean;
  infra_error: string | null;
  stdout: string;
  stderr: string;
  transcript: Record<string, unknown>[];
  duration: number;
  limits: Record<string, number>;
  backend: string;
  toolchain: string;
  seccomp: boolean;
}

export interface PlanAction {
  mode: "cli" | "menu";
  argv: string[];
  steps: { send: string; expect: string | null; timeout: number }[];
  requires: string[];
  citations: Citation[];
}

export interface AdapterPlan {
  targets: { id: string; sources: string[]; std: string; flags: string[]; libs: string[]; citations: Citation[] }[];
  capabilities: Record<string, PlanAction[]>;
  extractors: Record<string, { kind: string; pattern: string | null; group: number; path: string | null; column: string | null }>;
  model_artifact: string | null;
  unsupported: Record<string, string>;
  uncertainties: string[];
}

export interface StageRun {
  id: string;
  stage: string;
  attempt: number;
  started: string;
  ended: string;
  outcome: "complete" | "retryable" | "error";
  error_code?: string;
  flags: string[];
}

export interface AssignmentSummary {
  id: string;
  created_at: string;
  config_hash: string;
  version: string;
  title: string;
  asset_provenance: string;
  draft: boolean;
  rubric_version: string;
  suite_version: string;
  policy_version: string;
  batch_count: number;
}

export interface AssignmentDetail extends AssignmentSummary {
  task?: TaskConfig;
  rubric: Rubric;
  suite: {
    version: string;
    capabilities: string[];
    probability_abs: number;
    invalid_rows_policy: string;
    cases: { id: string; title: string; capability: string; asset: string | null; expected: string; tier: string }[];
  };
  policy: Record<string, unknown> & { limits: Record<string, number> };
  assets: Record<string, string>;
  spec_hash: string | null;
}

export interface TaskSummary {
  id: string;
  title: string;
  versions: TaskVersion[];
  has_draft: boolean;
}

export interface MaterialRule {
  role: string;
  title: string;
  required: boolean;
  formats: string[];
}

export interface TaskLevel {
  id: string;
  points: number;
  description: string;
}

export interface TaskCriterion {
  id: string;
  title: string;
  points: number;
  source: Criterion["source"];
  roles?: string[];
  description?: string | null;
  levels?: TaskLevel[];
  case_points?: Record<string, number>;
}

export interface TaskRubric {
  max_points: number;
  categories: {
    id: string;
    title: string;
    items: { id: string; title: string; criteria: TaskCriterion[] }[];
  }[];
}

export interface TaskCase {
  id: string;
  title?: string | null;
  stdin?: string | null;
  input_asset?: string | null;
  expected_stdout?: string | null;
  expected_asset?: string | null;
  tier?: "core" | "extended";
}

export interface TaskConfig {
  schema_version: 2;
  title: string;
  instructions: string;
  runner: Runner;
  submission: { mode: "individual" | "group"; materials: MaterialRule[] };
  rubric: TaskRubric;
  specification_asset?: string | null;
  tests?: {
    comparator?: "text_exact" | "integer_sequence";
    cases: TaskCase[];
  };
}

export interface TaskDraft {
  task_id: string;
  revision: number;
  payload: TaskConfig;
  assets: Record<string, string>;
}

export interface DraftValidation {
  valid: boolean;
  errors: { field_path: string; message: string }[];
}

export interface Preview {
  id: string;
  draft_revision: number;
  job: Job | null;
  result?: Pick<SubmissionDetail, "scores" | "findings" | "flags" | "teacher_tests" | "proposed_total">;
}

export interface Doctor {
  checks: Record<string, boolean | string | null>;
  workspace: string;
}

const TOKEN_KEY = "grader.token";
const ACTOR_KEY = "grader.actor";

export const session = {
  get token() {
    return sessionStorage.getItem(TOKEN_KEY) ?? "";
  },
  set token(value: string) {
    sessionStorage.setItem(TOKEN_KEY, value);
  },
  get actor() {
    return sessionStorage.getItem(ACTOR_KEY) ?? "";
  },
  set actor(value: string) {
    sessionStorage.setItem(ACTOR_KEY, value);
  },
  clear() {
    sessionStorage.removeItem(TOKEN_KEY);
  },
};

// 登录成功后，账号名同时作为写入操作记录的操作者。
export async function login(username: string, password: string) {
  const response = await fetch("/api/v1/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok)
    throw new ApiError(response.status, typeof body.detail === "string" ? body.detail : "登录失败");
  session.token = body.token;
  session.actor = body.username;
}

export async function logout() {
  await post("/logout").catch(() => {});
  session.clear();
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public details?: { errors?: DraftValidation["errors"]; affected_ids?: string[] },
  ) {
    super(message);
  }
}

export const UNAUTHORIZED = "grader:unauthorized";

export const CALM = "这一步暂时没有完成，请稍后再试一次。";

/** 把任意异常变成可以直接给教师看的一句话，不带代码、英文报错或堆栈。 */
export const calm = (error: unknown) =>
  error instanceof ApiError || (error instanceof Error && /[\u4e00-\u9fff]/.test(error.message)) ? (error as Error).message : typeof error === "string" ? error : CALM;

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const response = await fetch(`/api/v1${path}`, {
    ...init,
    headers: { ...init.headers, Authorization: `Bearer ${session.token}` },
  });
  if (response.status === 401) {
    window.dispatchEvent(new Event(UNAUTHORIZED));
    throw new ApiError(401, "登录已失效，请重新登录");
  }
  if (!response.ok) {
    // 只把写给教师看的中文提示原样带出；程序内部的报错文字一律换成平实的说法。
    let message = CALM;
    const body = await response.json().catch(() => null);
    if (typeof body?.detail === "string" && /[\u4e00-\u9fff]/.test(body.detail)) message = body.detail;
    throw new ApiError(response.status, message, body);
  }
  return response;
}

export async function get<T>(path: string): Promise<T> {
  return (await request(path)).json();
}

// 所有写操作都带上当前账号，后端据此写操作记录。
export async function post<T>(path: string, body: Record<string, unknown> = {}): Promise<T> {
  const response = await request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...body, actor: session.actor }),
  });
  return response.json();
}

export async function put<T>(path: string, body: Record<string, unknown>): Promise<T> {
  return (await request(path, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  })).json();
}

export async function upload<T>(path: string, form: FormData): Promise<T> {
  form.set("actor", session.actor);
  return (await request(path, { method: "POST", body: form })).json();
}

export async function download(path: string, name: string) {
  const blob = await (await request(path)).blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}
