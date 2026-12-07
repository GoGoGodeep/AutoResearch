import type { BuilderData, PreflightReport, PlannerRun, ResearchProtocol, ResourcePlan, ValidationResult } from "../../types";

export interface StepProps {
  data: BuilderData;
  protocol: ResearchProtocol;
  resources: ResourcePlan;
  setProtocol: (p: ResearchProtocol) => void;
  setResources: (r: ResourcePlan) => void;
  saving: boolean;
}

export function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

export function lines(value: string): string[] {
  return value
    .split("\n")
    .map((x) => x.trim())
    .filter(Boolean);
}

export function asText(values: string[] | null | undefined): string {
  return (values || []).join("\n");
}

export function num(value: unknown, fallback = 0): number {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

export function errText(error: unknown): string {
  if (!error) return "";
  if (error instanceof Error) return error.message;
  return String(error);
}

export interface ApiIssue {
  path: string;
  message: string;
  severity?: string;
  code?: string;
}

export function issueFrom(error: unknown): ApiIssue[] {
  const anyError = error as any;
  const detail = anyError?.detail ?? anyError?.response?.detail;
  if (detail && typeof detail === "object") {
    if (Array.isArray(detail.errors)) return detail.errors as ApiIssue[];
    if (detail.message) return [{ path: "request", message: String(detail.message), severity: "error" }];
  }
  if (Array.isArray((anyError as any)?.errors)) return (anyError as any).errors as ApiIssue[];
  return [];
}

export function clientValidation(protocol: ResearchProtocol, resources: ResourcePlan): ValidationResult {
  const errors: ApiIssue[] = [];
  const warnings: ApiIssue[] = [];
  const d = protocol.definition;
  if (!d.question || d.question.trim().length < 6) {
    errors.push({ path: "definition.question", message: "请填写至少 6 个字的研究问题", severity: "error" });
  }
  if (!d.objectives || !d.objectives.some((x) => x.trim())) {
    errors.push({ path: "definition.objectives", message: "至少需要一个研究目标", severity: "error" });
  }
  const r = protocol.research;
  if (!r.dataset.name?.trim()) errors.push({ path: "research.dataset.name", message: "请填写数据集名称", severity: "error" });
  const metrics = r.evaluation.metrics || [];
  if (!metrics.length) errors.push({ path: "research.evaluation.metrics", message: "至少需要一个评估指标", severity: "error" });
  const names = new Set<string>();
  metrics.forEach((m, i) => {
    if (!/^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(m.name || "")) {
      errors.push({ path: `research.evaluation.metrics[${i}].name`, message: "指标名不合法", severity: "error" });
    }
    if (names.has(m.name)) errors.push({ path: `research.evaluation.metrics[${i}].name`, message: `指标 ${m.name} 重复`, severity: "error" });
    names.add(m.name);
    if (!m.description?.trim()) warnings.push({ path: `research.evaluation.metrics[${i}].description`, message: "建议填写指标说明", severity: "warning" });
    if (num(m.minimum_improvement) < 0) errors.push({ path: `research.evaluation.metrics[${i}].minimum_improvement`, message: "最小改进不能为负", severity: "error" });
    if (m.hard_constraint && (!m.constraint || !m.constraint.op)) {
      errors.push({ path: `research.evaluation.metrics[${i}].constraint`, message: "硬约束需要运算符与阈值", severity: "error" });
    }
  });
  const primaryCount = metrics.filter((m) => m.role === "primary").length;
  if (metrics.length && primaryCount !== 1) errors.push({ path: "research.evaluation.metrics", message: "必须恰好有一个主指标", severity: "error" });
  if (r.evaluation.mode === "pareto" && metrics.length < 2) errors.push({ path: "research.evaluation.mode", message: "Pareto 至少需要两个指标", severity: "error" });
  if (!r.hypotheses?.some((h) => h.statement?.trim())) errors.push({ path: "research.hypotheses", message: "至少需要一个研究假设", severity: "error" });
  if (!r.routes?.some((x) => x.name?.trim())) errors.push({ path: "research.routes", message: "至少需要一条研究路线", severity: "error" });
  if (resources.experiment_budget < 1) errors.push({ path: "resources.experiment_budget", message: "实验预算至少为 1", severity: "error" });
  if (resources.gpu_budget_mib > 0 && resources.max_concurrency !== 1) {
    errors.push({ path: "resources.max_concurrency", message: "单 GPU 环境必须串行", severity: "error" });
  }
  if (resources.experiment_budget > 200) errors.push({ path: "resources.experiment_budget", message: "实验预算上限为 200", severity: "error" });
  if (!resources.stop_conditions?.length) errors.push({ path: "resources.stop_conditions", message: "至少需要一个停止条件", severity: "error" });
  return {
    valid: !errors.length,
    errors: errors.map((x) => ({ ...x, severity: x.severity || "error" })),
    warnings: warnings.map((x) => ({ ...x, severity: x.severity || "warning" })),
  };
}

export type { BuilderData, PreflightReport, PlannerRun, ResearchProtocol, ResourcePlan, ValidationResult };