let csrfToken = "";

export function setCsrf(token: string) {
  csrfToken = token;
}

export class ApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

export async function api<T = any>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (csrfToken) headers.set("X-CSRF-Token", csrfToken);
  const res = await fetch(path, { credentials: "same-origin", ...options, headers });
  if (res.status === 401) {
    window.dispatchEvent(new CustomEvent("arl:unauthorized"));
  }
  const text = await res.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const detail = typeof data === "object" && data?.detail ? data.detail : `HTTP ${res.status}`;
    throw new ApiError(res.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return data as T;
}

export function post<T = any>(path: string, body?: any): Promise<T> {
  return api<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
}

export function patch<T = any>(path: string, body: any): Promise<T> {
  return api<T>(path, { method: "PATCH", body: JSON.stringify(body) });
}

export function del<T = any>(path: string): Promise<T> {
  return api<T>(path, { method: "DELETE" });
}

export const fmt = {
  score(v: number | null | undefined, digits = 4) {
    return v === null || v === undefined || Number.isNaN(v) ? "—" : Number(v).toFixed(digits);
  },
  pct(v: number | null | undefined, digits = 1) {
    return v === null || v === undefined ? "—" : `${Number(v).toFixed(digits)}%`;
  },
  num(v: number | null | undefined) {
    if (v === null || v === undefined) return "—";
    return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 }).format(v);
  },
  time(iso?: string | null) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  },
  ago(iso?: string | null) {
    if (!iso) return "—";
    const ms = Date.now() - new Date(iso).getTime();
    if (Number.isNaN(ms)) return "—";
    const s = Math.max(0, Math.floor(ms / 1000));
    if (s < 60) return "刚刚";
    if (s < 3600) return `${Math.floor(s / 60)} 分钟前`;
    if (s < 86400) return `${Math.floor(s / 3600)} 小时前`;
    return `${Math.floor(s / 86400)} 天前`;
  },
  duration(v?: number | null) {
    if (v === null || v === undefined) return "—";
    if (v < 1) return `${Math.round(v * 1000)}ms`;
    return `${Number(v).toFixed(1)}s`;
  },
};

export const stateTone = (state: string): "ok" | "warn" | "bad" | "info" | "muted" => {
  if (["RUNNING", "COMPLETED", "RESUME", "RESUMING", "RECORDING"].includes(state)) return "ok";
  if (["PAUSED", "PAUSING", "WAITING_FOR_AGENT", "READY", "DRAFT", "FINALIZING", "REVIEW_REQUIRED", "BLOCKED"].includes(state)) return "warn";
  if (["FAILED", "ERROR", "CANCELLED"].includes(state)) return "bad";
  if (["SCOPING", "DESIGNING", "PREPARING", "VALIDATING", "BASELINING", "PLANNING", "IMPLEMENTING", "EXECUTING", "EVALUATING", "VERIFYING", "DECIDING", "RECONCILING"].includes(state)) return "info";
  return "muted";
};

export const decisionTone = (decision: string | null): "ok" | "warn" | "bad" | "info" | "muted" => {
  if (decision === "accept" || decision === "accept_provisional") return "ok";
  if (decision === "investigate" || decision === "retry") return "warn";
  if (decision === "reject") return "bad";
  return "muted";
};
