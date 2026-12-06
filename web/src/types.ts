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
  goal: string;
  primary_metric?: string;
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
