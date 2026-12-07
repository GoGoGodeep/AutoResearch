export type Role = "admin" | "viewer";

export interface User {
  id: string;
  username: string;
  role: Role;
}

export interface AuthState {
  authenticated: boolean;
  needs_setup?: boolean;
  user?: User;
  csrf?: string;
  worker_online?: boolean;
}

export interface ProjectCounts {
  hypotheses: number;
  experiments: number;
  accepted: number;
  findings: number;
  open_tasks: number;
}

export interface ProjectSummary {
  id: string;
  name: string;
  description: string;
  state: string;
  phase: string;
  research_type?: string;
  creation_mode?: string;
  protocol_frozen?: boolean;
  protocol_version?: number;
  preflight_passed?: boolean;
  archived?: boolean;
goal: string;
    primary_metric?: string;
    direction?: string;
  best_score: number | null;
  verified_score: number | null;
  baseline_score: number | null;
  counts: ProjectCounts;
  holdout_verified: boolean;
  created_at: string;
  updated_at: string;
  last_event_at: string;
  error?: string | null;
  control?: string;
}

export interface BudgetStatus {
  limits: {
    max_experiments: number;
    max_agent_tasks: number;
    max_runtime_hours: number;
    max_tokens: number | null;
    max_additional_paid_cost: number;
  };
  experiments_used: number;
  experiments_reserved: number;
  agent_tasks_used: number;
  agent_tasks_reserved: number;
  runtime_hours_used: number;
  tokens_input: number;
  tokens_output: number;
  cost_usd: number;
  tokens_observed: boolean;
}

export interface ProjectDetail extends Omit<ProjectSummary, "goal"> {
  goal: Record<string, any>;
  config: Record<string, any>;
  budget: Record<string, any>;
  routing: Record<string, any>;
  baseline: Record<string, any>;
  final: Record<string, any>;
  protocol: ResearchProtocol;
  resources: ResourcePlan;
  preflight: PreflightReport;
  builder: Record<string, any>;
  preflight_gate?: { ok: boolean; reason: string };
  protocol_frozen_at?: string | null;
  protocol_hash?: string | null;
  protocol_version?: number;
  branch: any;
  budget_status: BudgetStatus;
  worker_online: boolean;
  summary: ProjectSummary;
  report_available?: boolean;
  started_at?: string | null;
  stopped_at?: string | null;
}

export interface Experiment {
  id: string;
  project_id: string;
  name: string;
  hypothesis_id?: string;
  hypothesis_title?: string;
  status: string;
  run_id?: string;
  run_state?: string;
  commit_ref?: string;
  baseline_score: number | null;
  candidate_score: number | null;
  improvement: number | null;
  statistical_confidence: number | null;
  evaluation_valid: number | null;
  constraints_satisfied: number | null;
  decision: string | null;
  reason: string | null;
  created_at: string;
  run_duration_s?: number;
  control?: any;
  treatment?: any;
  metrics?: any;
  variables?: any;
  seeds?: number[];
}

export interface Hypothesis {
  id: string;
  project_id: string;
  title: string;
  question: string;
  motivation: string;
  hypothesis: string;
  method: string;
  expected_improvement: number;
  risk: string;
  falsification_criteria: string;
  status: string;
  origin: string;
  created_at: string;
  evidence?: any[];
}

export interface Finding {
  id: string;
  project_id: string;
  project_name?: string;
  title: string;
  statement: string;
  kind: string;
  confidence: number;
  status: string;
  created_at: string;
  evidence_refs?: string[];
  experiment_id?: string;
}

export interface Task {
  id: string;
  project_id: string;
  role: string;
  state: string;
  objective: string;
  assigned_worker_id: string;
  attempts: number;
  created_at: string;
  updated_at: string;
  envelope?: any;
  result?: any;
}

export interface Harness {
  provider: string;
  display_name: string;
  mode: string;
  state: string;
  version: string | null;
  install_path: string | null;
  process_running: number;
  capabilities: any;
  task_counts: Record<string, number>;
  last_event: any;
  bridge_online: boolean;
  external_trigger_verified: boolean;
}

export interface EventRow {
  seq: number;
  event_id: string;
  ts: string;
  project_id: string | null;
  task_id: string | null;
  type: string;
  severity: string;
  payload: any;
}

export interface ResourceSample {
  ts: string;
  cpu_pct: number;
  ram_pct: number;
  ram_used_mb: number;
  gpu_util: number | null;
  gpu_mem_used_mb: number | null;
  gpu_mem_total_mb: number | null;
  gpu_temp_c?: number | null;
  gpu_power_w?: number | null;
  disk_free_gb: number;
  available?: any;
}

export interface Overview {
  projects: { total: number; states: Record<string, number>; active: ProjectSummary | null };
  summaries: ProjectSummary[];
  experiments: { total: number; accepted: number };
  tasks: { by_state: Record<string, number>; open: number };
  usage: { input_tokens: number; output_tokens: number; calls: number; observed: boolean };
  approvals_pending: number;
  findings: Finding[];
  harness: Harness[];
  resources: {
    cpu_pct: number;
    ram_pct: number;
    ram_used_mb: number;
    ram_total_mb: number;
    disk_free_gb: number;
    gpu: any;
  };
  series: {
    experiments: any[];
    best: any[];
    resources: ResourceSample[];
  };
  generated_at: string;
}

/* ---------- Research Project Builder V2 ---------- */

export interface ResearchDefinition {
  name: string;
  background: string;
  question: string;
  objectives: string[];
  references: { title?: string; url?: string; kind?: string; verified?: boolean }[];
  deliverables: string[];
  workspace: string;
  tags: string[];
  [key: string]: any;
}

export interface MetricSpec {
  name: string;
  description: string;
  unit: string;
  range: [number, number] | number[];
  direction: "maximize" | "minimize";
  role: "primary" | "secondary";
  weight: number;
  minimum_improvement: number;
  improvement_type: "absolute" | "relative";
  hard_constraint: boolean;
  statistical_method: string;
  constraint?: { op: string; value: number } | null;
  [key: string]: any;
}

export interface EvaluatorSpec {
  kind: string;
  profile: string;
  command: string;
  evaluate_py: string;
  allow_command_execution: boolean;
  protected: boolean;
  judge?: Record<string, any>;
  notes?: string;
  [key: string]: any;
}

export interface EvaluationSpec {
  evaluator: EvaluatorSpec;
  mode: "single" | "weighted" | "pareto";
  metrics: MetricSpec[];
  validation: { method: string; rounds: number; confidence: number; seeds: number[] };
  holdout: { enabled: boolean; once: boolean; split: string; custodian: string };
  constraints: { name?: string; metric: string; op: string; value: number }[];
  [key: string]: any;
}

export interface ResearchProtocol {
  schema_version: string;
  research_type: string;
  definition: ResearchDefinition;
  research: {
    hypotheses: { statement: string; rationale?: string; falsification?: string }[];
    routes: { name: string; description?: string; risk?: string }[];
    dataset: {
      name: string; kind: string; path: string; sha256: string; license: string;
      split: Record<string, number>; notes: string; [key: string]: any;
    };
    baseline: {
      name: string; kind: string; ref: string; command: string; self_test_command?: string;
      allow_command_execution?: boolean; description: string; expected: Record<string, any>;
      [key: string]: any;
    };
    evaluation: EvaluationSpec;
    optimization: { primary_metric: string; direction: string; minimum_improvement: number; improvement_type: string };
    strategy: { name: string; exploration_ratio: number; max_candidates: number; notes: string; [key: string]: any };
    risks: { risk: string; impact?: string; mitigation?: string }[];
    assumptions: string[];
    uncertainties: string[];
    permissions: Record<string, boolean>;
    [key: string]: any;
  };
  provenance: Record<string, any>;
  [key: string]: any;
}

export interface ResourcePlan {
  harnesses: { provider: string; enabled: boolean; max_concurrency: number }[];
  routing_strategy: string;
  execution_profile: string;
  max_concurrency: number;
  token_budget: number | null;
  task_budget: number;
  experiment_budget: number;
  preparation_budget: { planner_runs: number; experiments: number; wall_time_minutes: number };
  wall_time_hours: number;
  cpu_budget_cores: number;
  gpu_budget_mib: number;
  memory_budget_gb: number;
  per_experiment_timeout_s: number;
  max_retries: number;
  no_progress_threshold: number;
  paid_cost_budget_usd: number;
  stop_conditions: string[];
  [key: string]: any;
}

export interface ValidationIssue {
  path: string;
  code?: string;
  message: string;
  severity: "error" | "warning" | string;
}

export interface ValidationResult {
  valid: boolean;
  errors: ValidationIssue[];
  warnings: ValidationIssue[];
  summary?: Record<string, any>;
}

export interface PreflightCheck {
  id: string;
  label: string;
  status: "pass" | "warn" | "fail" | "skip" | string;
  detail: string;
  evidence?: Record<string, any>;
}

export interface PreflightReport {
  schema?: string;
  generated_at?: string;
  protocol_hash?: string;
  passed?: boolean;
  checks?: PreflightCheck[];
  summary?: { pass: number; warn: number; fail: number; skip: number };
  blocking?: { id: string; detail: string }[];
  risks?: { kind?: string; risk?: string; impact?: string; mitigation?: string }[];
  resource_estimate?: Record<string, any>;
  [key: string]: any;
}

export interface PlannerRun {
  id: string;
  provider: string | null;
  mode: "harness" | "deterministic" | string;
  state: string;
  task_id: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  request: Record<string, any>;
  plan: Record<string, any>;
  validation: { valid?: boolean; issues?: ValidationIssue[] };
}

export interface DocumentRow {
  doc_type: string;
  title: string;
  version: number;
  sha256: string;
  source: string;
  state: string;
  updated_at: string;
  structured: boolean;
  content: string;
}

export interface BuilderProject {
  id: string;
  name: string;
  description: string;
  state: string;
  phase: string;
  research_type: string;
  creation_mode: string;
  protocol_frozen_at: string | null;
  protocol_hash: string | null;
  protocol_version: number;
  workspace_ref: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface BuilderData {
  project: BuilderProject;
  protocol: ResearchProtocol;
  resources: ResourcePlan;
  validation: ValidationResult;
  builder: Record<string, any>;
  planner_runs: PlannerRun[];
  documents: { documents: DocumentRow[]; canonical: string[]; structured: string[] };
  preflight: PreflightReport;
  lifecycle: Record<string, any>;
  capabilities: {
    harnesses: {
      provider: string; display_name: string; state: string; version: string | null;
      process_running: boolean; verified_transports: string[];
      capabilities: Record<string, any>;
    }[];
    gpu: Record<string, any>;
    max_gpu_budget_mib: number;
    cpu_count: number;
    evaluators: { kind: string; label: string; description: string; external: boolean; availability: string }[];
  };
  gate: { ok: boolean; reason: string };
}

export interface ResearchTemplate {
  key: string;
  label: string;
  short: string;
  description: string;
  execution_profile: string;
  default_evaluator: string;
  requires_baseline: boolean;
  requires_primary_metric: boolean;
  allows_open_ended: boolean;
  recommended_harness: string;
}

/* ---------- Intelligent Research Spec Import V3 ---------- */

export interface ImportStep {
  key: string;
  label: string;
  state: "pending" | "running" | "done" | "blocked" | "failed" | "skipped" | string;
  detail: string;
}

export interface ImportProgress {
  percent: number;
  steps: ImportStep[];
  updated_at: string;
}

export interface ImportProvenance {
  field_path: string;
  label: string;
  group: string;
  extracted_value: unknown;
  display_value: string;
  source_file: string | null;
  source_section: string | null;
  source_line_range: [number, number] | null;
  source_text: string | null;
  extraction_method: string;
  source_type: "EXPLICIT" | "DERIVED" | "INFERRED" | "DEFAULT" | "MISSING" | "CONFLICT" | string;
  confidence_level: string;
  review_required: boolean;
  validation_status: string;
  notes: string;
  priority?: number;
  editable?: boolean;
}

export interface ImportIssue {
  path: string;
  code?: string;
  message: string;
  severity: string;
  suggestion?: string;
  source?: string;
}

export interface ImportConflict {
  path: string;
  label: string;
  values: { value: unknown; source_type: string; source_file?: string | null; source_section?: string | null; source_line_range?: number[] | null; priority: number }[];
  winner: unknown;
  winner_source: string;
  protected: boolean;
  scientific?: boolean;
  requires_review: boolean;
  resolution: string;
}

export interface PreparationTask {
  id: string;
  kind: string;
  title: string;
  detail: string;
  status: string;
  source_field: string;
  acceptance: string;
  evidence?: string;
}

export interface ReviewItem {
  kind: string;
  severity: string;
  path: string;
  label: string;
  message: string;
  evidence?: string;
}

export interface ImportReview {
  schema?: string;
  generated_at?: string;
  research_overview: {
    name: string; research_type: string; research_type_label: string; question: string;
    background: string; objectives: string[]; scope?: string; deliverables: string[]; workspace?: string;
  };
  evaluation_overview: {
    primary_metric: string; primary_metric_description?: string; range?: number[]; unit?: string;
    direction: string; minimum_improvement: number; improvement_type: string; target_improvement?: number;
    mode: string; weights: Record<string, number>; secondary_metrics: { name: string; weight: number; range?: number[] }[];
    formula: { kind: string; text: string; line_range?: number[] | null; note?: string; items?: { text: string; line_range: number[] }[] };
    hard_constraints: { name?: string; metric: string; op: string; value: number }[];
    evaluator: Record<string, any>;
  };
  resource_overview: {
    harnesses: { provider: string; enabled: boolean; max_concurrency: number }[];
    all_harnesses: { provider: string; enabled: boolean; max_concurrency: number }[];
    gpu: { budget_mib: number; concurrency: number; execution_profile: string };
    cpu_cores: number; memory_gb: number; token_budget: number | null; task_budget: number;
    experiment_budget: number; wall_time_hours: number; preparation_budget: Record<string, number>;
    max_research_branches: number; per_experiment_timeout_s: number; no_progress_threshold: number;
    stop_conditions: string[];
  };
  preparation_plan: PreparationTask[];
  review_required: ReviewItem[];
  security: { safe: boolean; findings: { kind: string; severity: string; message: string; evidence: string; line_range?: number[] | null }[]; high: number; medium: number; summary: string; policy: string };
  feasibility: { status: string; reasons: string[] };
  stats: Record<string, number>;
  headings: { title: string; level: number; line_range: number[] }[];
  consistency?: { path: string; value: unknown; source_type: string; reason: string; dropped: boolean }[];
  mode?: string;
}

export interface ImportJob {
  id: string;
  project_id: string;
  state: string;
  stage: string;
  version: number;
  progress: ImportProgress;
  files: { filename: string; bytes: number }[];
  parsed: {
    research_type?: string;
    definition?: ResearchDefinition;
    protocol?: ResearchProtocol;
    resources?: ResourcePlan;
    warnings?: string[];
    stats?: Record<string, number>;
    sha256?: string;
  };
  provenance: ImportProvenance[];
  conflicts: ImportConflict[];
  missing: {
    missing?: { path: string; label: string; classification: string; reason: string; suggestion?: string }[];
    preparation_tasks?: PreparationTask[];
    review_items?: ReviewItem[];
    suggestions?: { path: string; value: unknown; reason: string; source_type: string }[];
    counts?: Record<string, number>;
  };
  validation: ValidationResult & { preparation?: ImportIssue[]; issues?: ImportIssue[]; summary?: Record<string, any> };
  review: ImportReview;
  semantic: { status: string; provider?: string; reason?: string; task_id?: string; blocked_code?: string; candidates?: unknown[]; issues?: ImportIssue[] };
  decisions: Record<string, { action: string; value?: unknown; at?: string }>;
  diff: {
    changes?: { path: string; label: string; old: unknown; new: unknown; kind: string; locked?: boolean }[];
    counts?: Record<string, number>;
    locked?: { path: string; label: string; kind: string }[];
  };
  security: ImportReview["security"];
  error?: string | null;
  created_at: string;
  updated_at: string;
  confirmed_at?: string | null;
  source?: { main: string; allow_external_transfer: boolean; provider: string | null; mode?: "deterministic" | "agent_first" | string; documents: { filename: string; content: string }[] };
}

/* ---------- Quickstart (P0) ---------- */

export interface QuickstartBlocker {
  id: string;
  path?: string | null;
  detail: string;
}

export interface QuickstartSummary {
  name?: string | null;
  primary_metric?: string | null;
  direction?: string | null;
  minimum_improvement?: number | null;
  dataset?: { name?: string | null; kind?: string | null; size?: number | null; split?: Record<string, number> | null };
  baseline?: { name?: string | null; kind?: string | null };
  evaluator?: { kind?: string | null; command?: string | null };
  metrics?: number;
  experiment_budget?: number | null;
  wall_time_hours?: number | null;
  preparation_budget?: Record<string, number> | null;
  harnesses?: string[];
}

export interface QuickstartResult {
  project_id: string;
  job_id?: string | null;
  project_state: string;
  job_state?: string | null;
  started: boolean;
  waiting_for_agent: boolean;
  mode: string;
  readiness: {
    ready: boolean;
    blocking: QuickstartBlocker[];
    confirm_required: number;
    warnings: number;
    preparation: number;
    semantic_status?: string | null;
    task_id?: string | null;
    preflight_passed?: boolean | null;
  };
  summary?: QuickstartSummary | null;
  error?: string | null;
}
