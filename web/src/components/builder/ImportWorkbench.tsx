import React, { useEffect, useMemo, useRef, useState } from "react";
import { api, patch, post } from "../../api";
import type { BuilderData, ImportJob, ImportProvenance, ImportReview, ReviewItem } from "../../types";
import { Button, ErrorBox, Pill, ProgressBar, Spinner, Tabs, useToast } from "../ui";
import { Icon } from "../Icon";
import { errText } from "./shared";

const RUNNING = new Set(["UPLOADED", "PARSING", "EXTRACTING", "SEMANTIC_ANALYZING", "MERGING", "VALIDATING"]);
const REVIEWABLE = new Set(["REVIEW_REQUIRED", "PARTIAL_SUCCESS"]);
const STATE_LABEL: Record<string, string> = {
  UPLOADED: "已上传",
  PARSING: "解析结构",
  EXTRACTING: "提取字段",
  SEMANTIC_ANALYZING: "语义解析",
  MERGING: "合并配置",
  VALIDATING: "校验中",
  REVIEW_REQUIRED: "等待审核",
  PARTIAL_SUCCESS: "部分成功（有待准备项）",
  CONFIRMED: "已确认",
  BLOCKED: "已阻塞",
  FAILED: "失败",
  CANCELLED: "已取消",
};
const STATUS_LABEL: Record<string, string> = {
  EXPLICIT: "已提取",
  DERIVED: "已计算",
  INFERRED: "AI 推断",
  DEFAULT: "默认配置",
  MISSING: "缺失",
  CONFLICT: "存在冲突",
};
const STATUS_TONE: Record<string, "ok" | "info" | "warn" | "bad" | "muted"> = {
  EXPLICIT: "ok",
  DERIVED: "info",
  INFERRED: "warn",
  DEFAULT: "muted",
  MISSING: "bad",
  CONFLICT: "bad",
};
const FILTERS = [
  { key: "all", label: "全部字段" },
  { key: "pending", label: "待处理" },
  { key: "confirm", label: "待确认" },
  { key: "conflict", label: "冲突" },
  { key: "missing", label: "缺失" },
  { key: "risk", label: "高风险" },
];

function statusOf(row: ImportProvenance): { label: string; tone: "ok" | "info" | "warn" | "bad" | "muted" } {
  if (row.validation_status === "error") return { label: "校验失败", tone: "bad" };
  if (row.source_type === "CONFLICT") return { label: "存在冲突", tone: "bad" };
  if (row.source_type === "MISSING") return { label: "缺失", tone: "bad" };
  if (row.review_required) return { label: "待确认", tone: "warn" };
  if (row.validation_status === "preparation") return { label: "待准备", tone: "info" };
  return { label: STATUS_LABEL[row.source_type] || row.source_type, tone: STATUS_TONE[row.source_type] || "muted" };
}

function rowRisk(row: ImportProvenance): boolean {
  return row.validation_status === "error" || row.source_type === "MISSING" || row.source_type === "CONFLICT" || row.review_required;
}

function SourcePane({ filename, content, activeRange }: { filename: string; content: string; activeRange: [number, number] | null }) {
  const lines = useMemo(() => content.split(/\r?\n/), [content]);
  const boxRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!activeRange || !boxRef.current) return;
    const el = boxRef.current.querySelector(`[data-line="${activeRange[0]}"]`);
    if (el) el.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [activeRange?.[0], activeRange?.[1]]);
  return (
    <div className="spec-source">
      <div className="spec-source-head">
        <div className="row gap"><Icon name="file" size={14} /><strong>{filename}</strong></div>
        <span className="tiny muted">{lines.length} 行 · 原文只读</span>
      </div>
      <div className="spec-source-body" ref={boxRef}>
        {lines.map((line, i) => {
          const n = i + 1;
          const hit = activeRange ? n >= activeRange[0] && n <= activeRange[1] : false;
          return (
            <div key={n} data-line={n} className={`spec-line ${hit ? "hit" : ""}`}>
              <span className="spec-ln">{n}</span>
              <span className="spec-text">{line || " "}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function UploadPanel({ projectId, onStarted }: { projectId: string; onStarted: (job: ImportJob) => void }) {
  const toast = useToast();
  const [files, setFiles] = useState<{ filename: string; content: string }[]>([]);
  const [allowTransfer, setAllowTransfer] = useState(false);
  const [agentFirst, setAgentFirst] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [drag, setDrag] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const readFiles = async (list: FileList | null) => {
    if (!list) return;
    const next: { filename: string; content: string }[] = [];
    let total = 0;
    for (const file of Array.from(list)) {
      if (!/\.(md|markdown|txt|ya?ml|json)$/i.test(file.name)) {
        toast.push(`${file.name} 不是支持的 Markdown/YAML/JSON 文件`, "bad");
        continue;
      }
      if (file.size > 1024 * 1024) {
        toast.push(`${file.name} 超过 1MB 上限`, "bad");
        continue;
      }
      total += file.size;
      if (total > 4 * 1024 * 1024) {
        toast.push("文件总大小超过 4MB 上限", "bad");
        break;
      }
      next.push({ filename: file.name, content: await file.text() });
    }
    if (next.length) setFiles((prev) => [...prev.filter((f) => !next.some((n) => n.filename === f.filename)), ...next]);
  };

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await post<{ job: ImportJob }>(`/api/builder/${projectId}/spec-import`, {
        files,
        allow_external_transfer: allowTransfer,
        mode: agentFirst && allowTransfer ? "agent_first" : "deterministic",
      });
      onStarted(res.job);
      toast.push(agentFirst && allowTransfer ? "文件已接收，等待 Agent 起草研究协议" : "文件已接收，正在自动解析", "ok");
    } catch (e) {
      setError(e);
      toast.push(errText(e), "bad");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="import-upload">
      <div className="import-upload-hero">
        <div className="eyebrow">INTELLIGENT RESEARCH SPEC IMPORT</div>
        <h2>上传研究协议 Markdown，系统自动生成可审核的研究配置</h2>
        <p className="muted">无需先填写研究名称、类型、问题或目标。系统会解析任意合理章节结构，提取字段并展示来源行号；所有内容均按不可信输入处理，不会执行文档中的命令。</p>
      </div>
      <label
        className={`dropzone spec-drop ${drag ? "drag" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); readFiles(e.dataTransfer.files); }}
      >
        <input ref={inputRef} type="file" multiple accept=".md,.markdown,.txt,.yaml,.yml,.json" hidden
          onChange={(e) => readFiles(e.target.files)} />
        <Icon name="download" size={26} />
        <strong>点击选择或拖入研究协议文件</strong>
        <span>主文档支持 .md / .markdown / .txt；可同时上传 research.yaml、evaluation_spec.yaml、dataset_manifest.json、resource_budget.yaml。单文件 ≤ 1MB，总计 ≤ 4MB。</span>
      </label>
      {!!files.length && (
        <div className="chip-row">
          {files.map((f) => (
            <span key={f.filename} className="chip">
              <Icon name="file" size={12} /> {f.filename}
              <button className="chip-x" onClick={() => setFiles(files.filter((x) => x.filename !== f.filename))} aria-label="移除">×</button>
            </span>
          ))}
        </div>
      )}
      <label className="check-row">
        <input type="checkbox" checked={allowTransfer} onChange={(e) => {
          setAllowTransfer(e.target.checked);
          if (!e.target.checked) setAgentFirst(false);
        }} />
        <span>允许把研究文档发送给已验证的桌面 Harness 做语义解析（外部数据传输，默认关闭）</span>
      </label>
      <label className="check-row">
        <input
          type="checkbox"
          checked={agentFirst}
          disabled={!allowTransfer}
          onChange={(e) => setAgentFirst(e.target.checked)}
        />
        <span>Agent 先起草研究协议（agent-first；需上方授权；科学字段仍会做来源校验与冲突门禁）</span>
      </label>
      <div className="notice">
        <Icon name="shield" size={15} />
        <div>导入不会执行 Markdown 中的 Shell/Python/JavaScript、不会下载 URL、不会修改系统。语义解析若不可用，会继续确定性解析并明确标注阻塞原因。</div>
      </div>
      {error ? <ErrorBox error={error} /> : null}
      <div className="row gap">
        <Button variant="primary" icon="spark" loading={busy} disabled={!files.length} onClick={start}>开始解析</Button>
        <span className="tiny muted">解析完成后进入字段审核；未审核确认不会写入研究协议。</span>
      </div>
    </div>
  );
}

function ProgressRail({ job }: { job: ImportJob }) {
  return (
    <div className="import-progress">
      <div className="row between wrap gap">
        <div className="row gap wrap">
          <Pill tone={job.state === "CONFIRMED" ? "ok" : job.state === "FAILED" ? "bad" : REVIEWABLE.has(job.state) ? "warn" : "info"} dot>
            {STATE_LABEL[job.state] || job.state}
          </Pill>
          <span className="tiny muted">v{job.version} · {job.files.map((f) => f.filename).join("、")}</span>
        </div>
        <span className="mono tiny muted">{job.progress.percent}%</span>
      </div>
      <ProgressBar value={job.progress.percent} max={100} />
      <div className="import-step-grid">
        {job.progress.steps.map((step) => (
          <div key={step.key} className={`import-step ${step.state}`} title={step.detail}>
            <span className="import-step-dot" />
            <span>
              <strong>{step.label}</strong>
              <small>{step.detail || "—"}</small>
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

function Overview({ review }: { review: ImportReview }) {
  const r = review.research_overview;
  const e = review.evaluation_overview;
  const res = review.resource_overview;
  return (
    <div className="review-grid">
      <section className="review-card">
        <h3>Research Overview</h3>
        <dl className="kv">
          <dt>研究名称</dt><dd>{r.name || "—"}</dd>
          <dt>研究类型</dt><dd><Pill tone="info">{r.research_type_label}</Pill></dd>
          <dt>研究问题</dt><dd>{r.question || <span className="muted">缺失</span>}</dd>
          <dt>研究背景</dt><dd className="pre-line">{r.background || "—"}</dd>
          <dt>研究目标</dt><dd>{r.objectives.length ? <ul className="tight-list">{r.objectives.map((x, i) => <li key={i}>{x}</li>)}</ul> : "—"}</dd>
          <dt>交付物</dt><dd className="chip-row">{r.deliverables.map((x, i) => <span key={i} className="chip">{x}</span>)}</dd>
        </dl>
      </section>
      <section className="review-card">
        <h3>Evaluation Overview</h3>
        <dl className="kv">
          <dt>主指标</dt><dd><strong>{e.primary_metric || "—"}</strong> {e.range ? <span className="muted">· {e.range[0]}～{e.range[1]} {e.unit || ""}</span> : null}</dd>
          <dt>优化方向</dt><dd>{e.direction === "minimize" ? "最小化 ↓" : "最大化 ↑"}</dd>
          <dt>最小改进</dt><dd>{e.minimum_improvement} ({e.improvement_type}){e.target_improvement !== undefined ? ` · 目标提升 ${e.target_improvement}` : ""}</dd>
          <dt>评估模式</dt><dd>{e.mode}</dd>
          <dt>评估公式</dt><dd>{e.formula?.text ? <code className="formula">{e.formula.text}</code> : "—"}{e.formula?.kind === "derived" ? <div className="tiny muted mt6">由分项权重推导；原文未给出显式公式</div> : null}</dd>
          <dt>指标权重</dt><dd>
            <div className="weight-list">
              {Object.entries(e.weights || {}).map(([k, v]) => (
                <span key={k} className={k === e.primary_metric ? "weight primary" : "weight"}>
                  {k}<em>{typeof v === "number" ? `${(v * 100).toFixed(v * 100 % 1 ? 1 : 0)}%` : String(v)}</em>
                </span>
              ))}
            </div>
          </dd>
          <dt>硬约束</dt><dd>{e.hard_constraints.length ? <ul className="tight-list">{e.hard_constraints.map((c, i) => <li key={i}><code>{c.metric} {c.op} {c.value}</code></li>)}</ul> : "—"}</dd>
        </dl>
      </section>
      <section className="review-card">
        <h3>Resource Overview</h3>
        <dl className="kv">
          <dt>Harness</dt><dd>{res.harnesses.length ? res.harnesses.map((h) => h.provider).join("、") : "未启用"}</dd>
          <dt>GPU</dt><dd>{res.gpu.budget_mib} MiB · 并发 {res.gpu.concurrency} · {res.gpu.execution_profile}</dd>
          <dt>CPU / 内存</dt><dd>{res.cpu_cores} 核 / {res.memory_gb} GB</dd>
          <dt>Token</dt><dd>{res.token_budget === null || res.token_budget === undefined ? <span className="muted">原文未提供（不虚构）</span> : res.token_budget}</dd>
          <dt>实验预算</dt><dd>{res.experiment_budget} 次 · 单次 {res.per_experiment_timeout_s}s · 分支 {res.max_research_branches}</dd>
          <dt>时间预算</dt><dd>正式 {res.wall_time_hours}h · 准备 {res.preparation_budget?.wall_time_minutes ?? 0}min</dd>
          <dt>停止条件</dt><dd><ul className="tight-list">{res.stop_conditions.map((s, i) => <li key={i}>{s}</li>)}</ul></dd>
        </dl>
      </section>
      <section className="review-card">
        <h3>Preparation Plan</h3>
        {review.preparation_plan.length ? (
          <ol className="prep-list">
            {review.preparation_plan.map((t) => (
              <li key={t.id}>
                <div className="row between gap"><strong>{t.title}</strong><Pill tone="info">{t.kind}</Pill></div>
                <p>{t.detail}</p>
                <small className="muted">验收：{t.acceptance}</small>
              </li>
            ))}
          </ol>
        ) : <p className="muted">没有待准备资源。</p>}
      </section>
    </div>
  );
}

function ReviewRequired({ items, onSelect }: { items: ReviewItem[]; onSelect: (path: string) => void }) {
  if (!items.length) return <p className="muted">没有待确认事项。</p>;
  return (
    <div className="review-required">
      {items.map((item, i) => (
        <button key={`${item.path}-${i}`} className={`review-item sev-${item.severity}`} onClick={() => onSelect(item.path)}>
          <span className="review-item-icon"><Icon name={item.kind === "risk" || item.kind === "error" ? "alert" : "clock"} size={15} /></span>
          <span className="review-item-body">
            <span className="row between gap"><strong>{item.label || item.path}</strong><Pill tone={item.severity === "high" ? "bad" : item.severity === "medium" ? "warn" : "muted"}>{item.kind}</Pill></span>
            <span>{item.message}</span>
            {item.evidence ? <small className="muted">{item.evidence}</small> : null}
          </span>
        </button>
      ))}
    </div>
  );
}

function SecurityPanel({ review }: { review: ImportReview }) {
  const s = review.security;
  return (
    <div className="security-panel">
      <div className="row gap wrap">
        <Pill tone={s.safe ? "ok" : "bad"}>{s.safe ? "未发现高风险内容" : `${s.high} 个高风险项`}</Pill>
        <span className="tiny muted">{s.policy}</span>
      </div>
      {s.findings.length ? (
        <div className="security-list">
          {s.findings.map((f, i) => (
            <div key={i} className={`security-row sev-${f.severity}`}>
              <Pill tone={f.severity === "high" ? "bad" : f.severity === "medium" ? "warn" : "muted"}>{f.kind}</Pill>
              <div>
                <div>{f.message}</div>
                {f.evidence ? <code className="tiny">{f.evidence}</code> : null}
                {f.line_range ? <span className="tiny muted"> · L{f.line_range[0]}-{f.line_range[1]}</span> : null}
              </div>
            </div>
          ))}
        </div>
      ) : null}
      <div className="notice"><Icon name="shield" size={15} /><div>所有代码块、命令与 URL 均按不可信数据处理；导入流程不会执行、下载或修改系统。</div></div>
    </div>
  );
}

function FieldRow({ row, active, onSelect, onDecision, onEdit }: {
  row: ImportProvenance;
  active: boolean;
  onSelect: () => void;
  onDecision: (action: "accept" | "reject" | "reset") => void;
  onEdit: () => void;
}) {
  const status = statusOf(row);
  return (
    <div className={`spec-field ${active ? "active" : ""}`} onClick={onSelect}>
      <div className="spec-field-head">
        <span className="spec-field-label">{row.label}</span>
        <Pill tone={status.tone}>{status.label}</Pill>
      </div>
      <div className="spec-field-value">{row.display_value || "—"}</div>
      <div className="spec-field-meta">
        <span className="tiny muted">{row.field_path}</span>
        {row.source_line_range ? (
          <span className="tiny muted"><Icon name="file" size={10} /> {row.source_file || "原文"} L{row.source_line_range[0]}-{row.source_line_range[1]}</span>
        ) : <span className="tiny muted">无原文定位</span>}
        {row.confidence_level && row.source_type === "INFERRED" ? <span className="tiny muted">置信度 {row.confidence_level}</span> : null}
      </div>
      {row.notes ? <div className="spec-field-note">{row.notes}</div> : null}
      <div className="spec-field-actions" onClick={(e) => e.stopPropagation()}>
        {row.source_type === "INFERRED" && <button className="btn btn-sm btn-subtle" onClick={() => onDecision("accept")}>接受建议</button>}
        {(row.source_type === "INFERRED" || row.source_type === "CONFLICT") && <button className="btn btn-sm btn-ghost" onClick={() => onDecision("reject")}>拒绝</button>}
        {row.source_type !== "MISSING" && row.editable !== false && <button className="btn btn-sm btn-ghost" onClick={onEdit}>编辑</button>}
      </div>
    </div>
  );
}

function EditModal({ row, onClose, onSave }: { row: ImportProvenance; onClose: () => void; onSave: (value: unknown) => Promise<void> }) {
  const isText = typeof row.extracted_value === "string" || row.extracted_value === null;
  const [text, setText] = useState(isText ? String(row.extracted_value ?? "") : JSON.stringify(row.extracted_value, null, 2));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const save = async () => {
    setBusy(true);
    setError("");
    try {
      let value: unknown = text;
      if (!isText) {
        try { value = JSON.parse(text); } catch { throw new Error("不是合法 JSON"); }
      }
      await onSave(value);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal wide" role="dialog" aria-modal="true">
        <header className="modal-head"><h2>编辑字段 · {row.label}</h2><button className="icon-btn" onClick={onClose} aria-label="关闭"><Icon name="x" size={18} /></button></header>
        <div className="modal-body">
          <p className="tiny muted">{row.field_path}</p>
          <label className="form-field">{isText ? "字段值" : "字段值（JSON）"}
            <textarea rows={isText ? 5 : 12} value={text} onChange={(e) => setText(e.target.value)} />
          </label>
          {error ? <div className="notice bad"><Icon name="alert" size={15} /><div>{error}</div></div> : null}
        </div>
        <footer className="modal-foot"><Button variant="ghost" onClick={onClose}>取消</Button><Button variant="primary" loading={busy} onClick={save}>保存并重新校验</Button></footer>
      </div>
    </div>
  );
}

export function ImportWorkbench({ projectId, saving, onSave, onConfirmed }: {
  projectId: string;
  saving: boolean;
  onSave: () => Promise<void>;
  onConfirmed: (builder: BuilderData) => void;
}) {
  const toast = useToast();
  const [job, setJob] = useState<ImportJob | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [tab, setTab] = useState("fields");
  const [filter, setFilter] = useState("pending");
  const [limit, setLimit] = useState(24);
  const [activePath, setActivePath] = useState("");
  const [editing, setEditing] = useState<ImportProvenance | null>(null);
  const [busy, setBusy] = useState(false);
  const [allowTransfer, setAllowTransfer] = useState(false);

  const load = async () => {
    try {
      const res = await api<{ jobs: ImportJob[] }>(`/api/builder/${projectId}/spec-import`);
      setJob(res.jobs[0] || null);
      if (res.jobs.length) setAllowTransfer(Boolean(res.jobs[0].source?.allow_external_transfer));
    } catch (e) {
      setError(e);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void load(); }, [projectId]);

  useEffect(() => {
    if (!job || !RUNNING.has(job.state)) return;
    const timer = window.setInterval(async () => {
      try {
        const res = await api<{ job: ImportJob }>(`/api/builder/${projectId}/spec-import/${job.id}`);
        setJob(res.job);
        if (!RUNNING.has(res.job.state)) {
          if (res.job.state === "FAILED") toast.push(res.job.error || "解析失败", "bad");
          else toast.push("解析完成，请审核字段与待确认事项", "ok");
        }
      } catch {
        window.clearInterval(timer);
      }
    }, 1200);
    return () => window.clearInterval(timer);
  }, [job?.id, job?.state, projectId, toast]);

  const rows = job?.provenance || [];
  const activeRow = rows.find((r) => r.field_path === activePath) || null;
  const activeRange = activeRow?.source_line_range || null;
  const mainDoc = job?.source?.documents?.find((d) => d.filename === job.source?.main) || job?.source?.documents?.[0] || null;

  const filtered = useMemo(() => rows.filter((row) => {
    if (filter === "all") return true;
    if (filter === "pending") return row.review_required || row.validation_status === "error" || row.source_type === "MISSING" || row.source_type === "CONFLICT";
    if (filter === "confirm") return row.review_required;
    if (filter === "conflict") return row.source_type === "CONFLICT" || job?.conflicts.some((c) => c.path === row.field_path);
    if (filter === "missing") return row.source_type === "MISSING";
    if (filter === "risk") return rowRisk(row);
    return true;
  }), [rows, filter, job?.conflicts]);

  const grouped = useMemo(() => {
    const map = new Map<string, ImportProvenance[]>();
    for (const row of filtered.slice(0, limit)) {
      const list = map.get(row.group) || [];
      list.push(row);
      map.set(row.group, list);
    }
    return Array.from(map.entries());
  }, [filtered, limit]);

  const decide = async (row: ImportProvenance, action: "accept" | "reject" | "reset" | "edit", value?: unknown) => {
    if (!job) return;
    setBusy(true);
    try {
      const res = await patch<{ job: ImportJob }>(`/api/builder/${projectId}/spec-import/${job.id}/fields`, {
        decisions: [{ path: row.field_path, action, value: action === "reject" ? undefined : (value ?? row.extracted_value) }],
      });
      setJob(res.job);
      toast.push(action === "reject" ? "已拒绝该建议" : "字段决策已保存并重新校验", "ok");
    } catch (e) {
      setError(e);
      toast.push(errText(e), "bad");
    } finally {
      setBusy(false);
    }
  };

  const runAction = async (kind: "reparse" | "semantic" | "confirm" | "cancel") => {
    if (!job) return;
    setBusy(true);
    setError(null);
    try {
      if (kind === "reparse") {
        const res = await post<{ job: ImportJob }>(`/api/builder/${projectId}/spec-import/${job.id}/reparse`);
        setJob(res.job);
        toast.push("已创建新的解析版本", "ok");
      } else if (kind === "semantic") {
        const res = await post<{ job: ImportJob }>(`/api/builder/${projectId}/spec-import/${job.id}/retry-semantic`, {
          allow_external_transfer: allowTransfer, provider: null,
        });
        setJob(res.job);
        toast.push(res.job.semantic?.reason || "语义解析任务已提交", res.job.semantic?.status === "queued" ? "ok" : "info");
      } else if (kind === "cancel") {
        const res = await post<{ job: ImportJob }>(`/api/builder/${projectId}/spec-import/${job.id}/cancel`);
        setJob(res.job);
        toast.push("解析任务已取消", "info");
      } else {
        const res = await post<{ job: ImportJob; builder: BuilderData }>(`/api/builder/${projectId}/spec-import/${job.id}/confirm`);
        setJob(res.job);
        onConfirmed(res.builder);
        toast.push("研究协议已确认并填充到构建器", "ok");
      }
    } catch (e) {
      setError(e);
      toast.push(errText(e), "bad");
    } finally {
      setBusy(false);
    }
  };

  const download = () => {
    if (!job) return;
    const a = document.createElement("a");
    a.href = `/api/builder/${projectId}/spec-import/${job.id}/export?format=json`;
    a.download = `research_spec_${job.id}.json`;
    a.click();
  };

  if (loading) return <Spinner label="加载导入任务" />;
  if (!job) {
    return <UploadPanel projectId={projectId} onStarted={(j) => { setJob(j); setError(null); }} />;
  }

  const review = job.review;
  const canReview = REVIEWABLE.has(job.state) && review?.research_overview;
  const selectedPath = (path: string) => {
    setActivePath(path);
    setTab("fields");
  };

  return (
    <div className="import-workbench">
      {error ? <ErrorBox error={error} /> : null}
      <ProgressRail job={job} />
      {job.error ? <div className="notice bad"><Icon name="alert" size={16} /><div>{job.error}</div></div> : null}
      {job.state === "CONFIRMED" ? (
        <div className="notice"><Icon name="check" size={16} />
          <div>该导入版本已确认。原始 Markdown、字段来源与导入报告已保存；可进入研究协议步骤继续审核，或重新导入生成新版本。</div>
        </div>
      ) : null}

      <div className="import-actions">
        <div className="row gap wrap">
          <Button variant="ghost" icon="refresh" onClick={() => void load()} loading={busy}>刷新</Button>
          <Button variant="ghost" icon="refresh" onClick={() => void runAction("reparse")} disabled={!job.source?.documents?.length}>重新解析</Button>
          <Button variant="ghost" icon="download" onClick={download}>导出配置</Button>
          <Button variant="ghost" icon="file" loading={saving} onClick={() => void onSave()}>保存草稿</Button>
          {RUNNING.has(job.state) && <Button variant="danger" icon="stop" onClick={() => void runAction("cancel")}>取消解析</Button>}
        </div>
        <div className="row gap wrap">
          {job.semantic?.status !== "queued" && job.state !== "CONFIRMED" && (
            <>
              <label className="check-row compact">
                <input type="checkbox" checked={allowTransfer} onChange={(e) => setAllowTransfer(e.target.checked)} />
                <span>允许外部语义解析</span>
              </label>
              <Button variant="subtle" icon="agents" loading={busy} onClick={() => void runAction("semantic")}>重试 Harness 语义解析</Button>
            </>
          )}
          {REVIEWABLE.has(job.state) && (
            <Button variant="primary" icon="check" loading={busy} onClick={() => void runAction("confirm")}>确认研究协议</Button>
          )}
        </div>
      </div>

      {canReview ? (
        <>
          <div className="import-stats">
            {[
              ["已提取", review.stats.explicit, "ok"],
              ["已计算", review.stats.derived, "info"],
              ["AI 推断", review.stats.inferred, "warn"],
              ["默认配置", review.stats.default, "muted"],
              ["缺失", review.stats.missing, "bad"],
              ["冲突", review.stats.conflict, "bad"],
            ].map(([label, value, tone]) => (
              <div key={String(label)} className={`import-stat tone-${tone}`}>
                <strong>{value ?? 0}</strong><span>{label}</span>
              </div>
            ))}
          </div>
          <Tabs
            tabs={[
              { key: "fields", label: "字段审核", count: rows.length },
              { key: "overview", label: "研究概览" },
              { key: "evaluation", label: "评估协议" },
              { key: "resources", label: "资源与准备" },
              { key: "review", label: "待确认事项", count: review.review_required?.length || 0 },
              { key: "security", label: "安全与可行性" },
            ]}
            active={tab}
            onChange={setTab}
          />

          {tab === "fields" && (
            <div className="import-dual">
              {mainDoc ? <SourcePane filename={mainDoc.filename} content={mainDoc.content} activeRange={activeRange} /> : <div className="spec-source" />}
              <div className="spec-fields">
                <div className="spec-filter">
                  {FILTERS.map((f) => (
                    <button key={f.key} className={`chip toggle ${filter === f.key ? "on" : ""}`} onClick={() => { setFilter(f.key); setLimit(24); }}>
                      {f.label}
                      {f.key === "conflict" && job.conflicts.length ? ` ${job.conflicts.length}` : ""}
                    </button>
                  ))}
                </div>
                {grouped.map(([group, list]) => (
                  <section key={group} className="spec-group">
                    <h4>{group}<span className="muted tiny"> · {list.length}</span></h4>
                    {list.map((row) => (
                      <FieldRow key={row.field_path} row={row} active={row.field_path === activePath}
                        onSelect={() => setActivePath(row.field_path)}
                        onDecision={(action) => void decide(row, action)}
                        onEdit={() => setEditing(row)} />
                    ))}
                  </section>
                ))}
                {!grouped.length && <p className="muted pad">当前筛选下没有字段。</p>}
                {filtered.length > limit && (
                  <div className="row center pad">
                    <Button variant="ghost" icon="chevron" onClick={() => setLimit((n) => n + 24)}>
                      显示更多（剩余 {filtered.length - limit}）
                    </Button>
                  </div>
                )}
              </div>
            </div>
          )}

          {tab === "overview" && <Overview review={{ ...review, evaluation_overview: review.evaluation_overview, resource_overview: review.resource_overview }} />}
          {tab === "evaluation" && (
            <div className="review-grid">
              <section className="review-card span2">
                <h3>评估协议</h3>
                <dl className="kv">
                  <dt>主指标</dt><dd><strong>{review.evaluation_overview.primary_metric}</strong> · {review.evaluation_overview.range?.join("～")} {review.evaluation_overview.unit}</dd>
                  <dt>方向 / 阈值</dt><dd>{review.evaluation_overview.direction} · 最小改进 {review.evaluation_overview.minimum_improvement} ({review.evaluation_overview.improvement_type}) · 目标 {review.evaluation_overview.target_improvement ?? "—"}</dd>
                  <dt>评估器</dt><dd><code>{review.evaluation_overview.evaluator?.kind || "—"}</code>{review.evaluation_overview.evaluator?.path ? <span className="muted"> · {review.evaluation_overview.evaluator.path}</span> : null}</dd>
                  <dt>评估公式</dt><dd>{review.evaluation_overview.formula?.text ? <pre className="formula-block">{review.evaluation_overview.formula.text}</pre> : "—"}{review.evaluation_overview.formula?.kind === "derived" ? <div className="tiny muted">该公式由提取到的分项权重推导，需用户确认。</div> : null}</dd>
                  <dt>分项权重</dt><dd>
                    <table className="table compact"><thead><tr><th>指标</th><th>权重</th><th>值域</th></tr></thead>
                      <tbody>{review.evaluation_overview.secondary_metrics.map((m) => (
                        <tr key={m.name}><td>{m.name}</td><td>{(m.weight * 100).toFixed(m.weight * 100 % 1 ? 1 : 0)}%</td><td>{m.range?.join("～") || "—"}</td></tr>
                      ))}</tbody>
                    </table>
                  </dd>
                  <dt>硬约束</dt><dd>{review.evaluation_overview.hard_constraints.map((c, i) => <div key={i}><code>{c.metric} {c.op} {c.value}</code></div>)}</dd>
                </dl>
              </section>
            </div>
          )}
          {tab === "resources" && (
            <div className="review-grid">
              <section className="review-card">
                <h3>资源预算</h3>
                <dl className="kv">
                  <dt>Harness</dt><dd>{review.resource_overview.all_harnesses.map((h) => <div key={h.provider}><Pill tone={h.enabled ? "info" : "muted"}>{h.provider}</Pill> <span className="tiny muted">{h.enabled ? "已启用（能力以验证注册表为准）" : "未启用"}</span></div>)}</dd>
                  <dt>GPU</dt><dd>{review.resource_overview.gpu.budget_mib} MiB · 并发 {review.resource_overview.gpu.concurrency} · {review.resource_overview.gpu.execution_profile}</dd>
                  <dt>CPU / 内存</dt><dd>{review.resource_overview.cpu_cores} 核 / {review.resource_overview.memory_gb} GB</dd>
                  <dt>Token</dt><dd>{review.resource_overview.token_budget === null || review.resource_overview.token_budget === undefined ? "未提供（不虚构）" : review.resource_overview.token_budget}</dd>
                  <dt>实验</dt><dd>{review.resource_overview.experiment_budget} 次 · 超时 {review.resource_overview.per_experiment_timeout_s}s · 分支 {review.resource_overview.max_research_branches}</dd>
                  <dt>时间</dt><dd>正式 {review.resource_overview.wall_time_hours}h · 准备 {review.resource_overview.preparation_budget?.wall_time_minutes ?? 0}min</dd>
                </dl>
              </section>
              <section className="review-card">
                <h3>准备计划</h3>
                {review.preparation_plan.length ? <ol className="prep-list">{review.preparation_plan.map((t) => <li key={t.id}><strong>{t.title}</strong><p>{t.detail}</p><small className="muted">{t.acceptance}</small></li>)}</ol> : <p className="muted">无待准备资源。</p>}
              </section>
            </div>
          )}
          {tab === "review" && (
            <div className="review-grid">
              <section className="review-card span2">
                <h3>待确认事项</h3>
                <ReviewRequired items={review.review_required || []} onSelect={selectedPath} />
                {job.diff?.counts && (job.diff.counts.added || job.diff.counts.removed || job.diff.counts.modified) ? (
                  <div className="diff-summary">
                    <h4>与当前协议比较（v{job.version}）</h4>
                    <div className="chip-row">
                      <span className="chip">新增 {job.diff.counts.added}</span>
                      <span className="chip">删除 {job.diff.counts.removed}</span>
                      <span className="chip">修改 {job.diff.counts.modified}</span>
                      <span className="chip">锁定 {job.diff.locked?.length || 0}</span>
                    </div>
                    <ul className="tight-list">
                      {(job.diff.changes || []).slice(0, 12).map((c, i) => <li key={i}><code>{c.path}</code> {c.kind}{c.locked ? " · 已锁定" : ""}</li>)}
                    </ul>
                  </div>
                ) : null}
              </section>
            </div>
          )}
          {tab === "security" && (
            <div className="review-grid">
              <section className="review-card">
                <h3>安全扫描</h3>
                <SecurityPanel review={review} />
              </section>
              <section className="review-card">
                <h3>研究可行性</h3>
                <Pill tone={review.feasibility?.status === "feasible" ? "ok" : review.feasibility?.status === "not_feasible" ? "bad" : "warn"}>{review.feasibility?.status || "unknown"}</Pill>
                <ul className="tight-list mt12">{(review.feasibility?.reasons || []).map((x, i) => <li key={i}>{x}</li>)}</ul>
                <h3 className="mt16">Harness 语义解析</h3>
                <p className="muted small">{job.semantic?.reason || (job.semantic?.status === "queued" ? `任务已入队：${job.semantic.task_id}` : "未请求")}</p>
                {job.semantic?.issues?.length ? <ul className="tight-list">{job.semantic.issues.slice(0, 5).map((x, i) => <li key={i}>{x.path}: {x.message}</li>)}</ul> : null}
              </section>
            </div>
          )}
        </>
      ) : (
        <div className="notice">
          <Icon name={job.state === "FAILED" ? "alert" : "clock"} size={16} />
          <div>{job.state === "FAILED" ? (job.error || "解析失败") : "解析进行中，完成后会展示字段审核与研究概览。"}</div>
        </div>
      )}

      {editing && (
        <EditModal
          row={editing}
          onClose={() => setEditing(null)}
          onSave={async (value) => { await decide(editing, "edit", value); }}
        />
      )}
    </div>
  );
}