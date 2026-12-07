import React, { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api, post } from "../api";
import type { ImportJob, ImportStep, QuickstartResult, QuickstartSummary } from "../types";
import { Icon } from "../components/Icon";
import { Button, Card, ErrorBox, Metric, Pill, ProgressBar, useToast } from "../components/ui";

const PROVIDERS = [
  { value: "qwen_work", label: "千问工作" },
  { value: "workbuddy", label: "WorkBuddy" },
  { value: "doubao_work", label: "豆包工作" },
];

function splitText(split?: Record<string, number> | null) {
  if (!split) return "—";
  return Object.entries(split).map(([key, value]) => `${key} ${value}`).join(" / ");
}

const ACTIVE_JOB_STATES = new Set(["UPLOADED", "PARSING", "EXTRACTING", "SEMANTIC_ANALYZING", "MERGING", "VALIDATING"]);
const QUICKSTART_STORAGE_KEY = "arl.quickstart.last";
const PREPARING_PROJECT_STATES = new Set(["DESIGNING", "PREPARING", "VALIDATING"]);
const RUNNING_PROJECT_STATES = new Set([
  "BASELINING", "PLANNING", "IMPLEMENTING", "EXECUTING", "EVALUATING",
  "VERIFYING", "DECIDING", "RECONCILING", "RUNNING", "COMPLETED",
]);
const FAILED_PROJECT_STATES = new Set(["BLOCKED", "FAILED", "STOPPED", "CANCELLED"]);

type PhaseState = "done" | "running" | "pending" | "blocked" | "failed";

interface QuickstartPhase {
  key: string;
  label: string;
  detail: string;
  state: PhaseState;
}

const PHASE_TONE: Record<PhaseState, string> = {
  done: "ok", running: "info", pending: "muted", blocked: "warn", failed: "bad",
};
const PHASE_LABEL: Record<PhaseState, string> = {
  done: "完成", running: "进行中", pending: "等待", blocked: "阻塞", failed: "失败",
};

function phaseState(stepList: (ImportStep | undefined)[]): PhaseState {
  const steps = stepList.filter((step): step is ImportStep => Boolean(step));
  if (!steps.length) return "pending";
  if (steps.some((step) => step.state === "failed")) return "failed";
  if (steps.some((step) => step.state === "blocked")) return "blocked";
  if (steps.every((step) => step.state === "done" || step.state === "skipped")) return "done";
  if (steps.some((step) => step.state === "running")) return "running";
  return "pending";
}

function findStep(job: ImportJob | null, key: string) {
  return job?.progress?.steps?.find((step) => step.key === key);
}

function buildPhases(job: ImportJob | null, result: QuickstartResult): QuickstartPhase[] {
  const semantic = job?.semantic?.status || result.readiness.semantic_status || (result.waiting_for_agent ? "queued" : "pending");
  const taskId = job?.semantic?.task_id || result.readiness.task_id;
  const errors = Number(job?.validation?.summary?.errors || 0);
  const warnings = Number(job?.validation?.summary?.warnings || result.readiness.warnings || 0);
  const reviewCount = Number(job?.review?.review_required?.length || result.readiness.confirm_required || 0);
  const prepCount = Number(job?.missing?.preparation_tasks?.length || result.readiness.preparation || 0);
  const projectState = result.project_state || "DRAFT";

  const docState = phaseState([
    findStep(job, "file_received"), findStep(job, "structure"), findStep(job, "explicit_fields"),
  ]);
  let agentState: PhaseState = "pending";
  let agentDetail = "等待文档结构解析";
  if (semantic === "queued") {
    agentState = "running";
    agentDetail = `已排队，等待 Worker 领取${taskId ? ` · ${taskId}` : ""}`;
  } else if (semantic === "completed") {
    agentState = "done";
    agentDetail = "语义结果已合并到研究协议";
  } else if (semantic === "skipped") {
    agentState = "done";
    agentDetail = "确定性模式，无需 Agent";
  } else if (semantic === "blocked" || semantic === "failed" || semantic === "invalid") {
    agentState = semantic === "failed" ? "failed" : "blocked";
    agentDetail = job?.semantic?.reason || "需要重试语义解析或改用确定性模式";
  }

  let mergeState = phaseState([
    findStep(job, "merge"), findStep(job, "schema"),
    findStep(job, "semantic_validation"), findStep(job, "conflicts"), findStep(job, "draft"),
  ]);
  if (errors > 0) mergeState = "blocked";
  const mergeDetail = mergeState === "done"
    ? `校验通过 · ${warnings} 条提示`
    : mergeState === "running"
      ? "正在合并语义候选并校验字段"
      : mergeState === "blocked"
        ? (errors > 0
          ? `存在 ${errors} 个校验错误，需处理后才能确认`
          : "合并或校验阶段存在阻塞，请打开草稿查看")
        : "等待语义结果";

  let reviewState: PhaseState = "pending";
  let reviewDetail = "合并完成后进入字段审核";
  if (job?.state === "CONFIRMED") {
    reviewState = "done";
    reviewDetail = "已确认，字段已写入研究协议";
  } else if (semantic === "queued") {
    reviewState = "pending";
    reviewDetail = "等待 Agent 语义结果返回";
  } else if (job?.state === "REVIEW_REQUIRED" || job?.state === "PARTIAL_SUCCESS") {
    reviewState = "running";
    reviewDetail = reviewCount ? `待确认 ${reviewCount} 项 · 可打开草稿审核` : "可以确认研究协议";
  } else if (job?.state === "FAILED" || job?.state === "CANCELLED") {
    reviewState = "failed";
    reviewDetail = job.error || "导入任务已终止";
  }

  let prepareState: PhaseState = "pending";
  let prepareDetail = job?.state === "CONFIRMED"
    ? "等待冻结协议并生成准备计划"
    : "确认后冻结协议，准备数据、Baseline 与 Evaluator";
  if (FAILED_PROJECT_STATES.has(projectState)) {
    prepareState = projectState === "BLOCKED" ? "blocked" : "failed";
    prepareDetail = result.error || `项目状态：${projectState}`;
  } else if (PREPARING_PROJECT_STATES.has(projectState)) {
    prepareState = "running";
    prepareDetail = `项目状态：${projectState} · 正在冻结并生成准备计划`;
  } else if (projectState === "READY" || RUNNING_PROJECT_STATES.has(projectState) || result.started) {
    prepareState = "done";
    prepareDetail = prepCount ? `准备完成 · 仍有 ${prepCount} 个准备任务` : "数据、Baseline 与 Evaluator 已准备";
  }

  let startState: PhaseState = "pending";
  let startDetail = result.started ? "研究已启动" : "预检通过后启动正式研究";
  if (result.started || RUNNING_PROJECT_STATES.has(projectState)) {
    startState = "done";
    startDetail = "研究已启动";
  } else if (projectState === "READY") {
    startState = "running";
    startDetail = "预检通过，等待启动";
  } else if (FAILED_PROJECT_STATES.has(projectState)) {
    startState = "blocked";
    startDetail = "准备或预检未通过";
  }

  return [
    { key: "doc", label: "文档解析", detail: job ? `导入进度 ${job.progress.percent}% · ${job.files.map((file) => file.filename).join("、")}` : "等待创建导入任务", state: docState },
    { key: "agent", label: "Agent 语义分析", detail: agentDetail, state: agentState },
    { key: "merge", label: "合并与校验", detail: mergeDetail, state: mergeState },
    { key: "review", label: "审核确认", detail: reviewDetail, state: reviewState },
    { key: "prepare", label: "冻结与准备", detail: prepareDetail, state: prepareState },
    { key: "start", label: "启动研究", detail: startDetail, state: startState },
  ];
}

function formatElapsed(seconds: number) {
  const safe = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(safe / 60)).padStart(2, "0")}:${String(safe % 60).padStart(2, "0")}`;
}

export function QuickstartPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [files, setFiles] = useState<{ filename: string; content: string }[]>([]);
  const [mode, setMode] = useState<"deterministic" | "agent_first">("deterministic");
  const [allowTransfer, setAllowTransfer] = useState(false);
  const [provider, setProvider] = useState("qwen_work");
  const [start, setStart] = useState(true);
  const [waitSeconds, setWaitSeconds] = useState(0);
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<QuickstartResult | null>(() => {
    try {
      const raw = window.sessionStorage.getItem(QUICKSTART_STORAGE_KEY);
      return raw ? (JSON.parse(raw) as QuickstartResult) : null;
    } catch {
      return null;
    }
  });
  const [error, setError] = useState<unknown>(null);
  const [job, setJob] = useState<ImportJob | null>(null);
  const [polling, setPolling] = useState(false);
  const [pollError, setPollError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [clock, setClock] = useState(() => Date.now());

  useEffect(() => {
    if (!result?.job_id) {
      setPolling(false);
      return;
    }
    let stopped = false;
    let timer: number | undefined;
    const load = async () => {
      try {
        const res = await api<{ job: ImportJob }>(
          `/api/builder/${result.project_id}/spec-import/${result.job_id}`,
        );
        if (stopped) return;
        setJob(res.job);
        setLastUpdated(new Date().toISOString());
        setPollError(null);
        const active = !result.started && (res.job.semantic?.status === "queued" || ACTIVE_JOB_STATES.has(res.job.state));
        setPolling(active);
        if (active) timer = window.setTimeout(load, 3000);
      } catch (e) {
        if (stopped) return;
        setPolling(false);
        setPollError(e instanceof Error ? e.message : "无法读取任务进度");
      }
    };
    setPolling(true);
    void load();
    return () => {
      stopped = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [result?.project_id, result?.job_id, result?.project_state, result?.started, refreshKey]);

  useEffect(() => {
    if (!polling) return;
    const timer = window.setInterval(() => setClock(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [polling]);

  const refresh = () => setRefreshKey((value) => value + 1);

  useEffect(() => {
    try {
      if (result) window.sessionStorage.setItem(QUICKSTART_STORAGE_KEY, JSON.stringify(result));
      else window.sessionStorage.removeItem(QUICKSTART_STORAGE_KEY);
    } catch {
      // Ignore storage quota/privacy errors; the page still works without restore.
    }
  }, [result]);

  const readFiles = async (list: FileList | null) => {
    if (!list) return;
    const next: { filename: string; content: string }[] = [];
    for (const file of Array.from(list)) {
      if (!/\.(md|markdown|txt|ya?ml|json)$/i.test(file.name)) {
        toast.push(`${file.name} 不是支持的 Markdown/YAML/JSON 文件`, "bad");
        continue;
      }
      if (file.size > 1024 * 1024) {
        toast.push(`${file.name} 超过 1MB 上限`, "bad");
        continue;
      }
      next.push({ filename: file.name, content: await file.text() });
    }
    if (next.length) {
      setFiles((prev) => [...prev.filter((f) => !next.some((n) => n.filename === f.filename)), ...next]);
      setError(null);
    }
  };

  const run = async () => {
    if (!files.length) {
      toast.push("请先选择研究协议 Markdown", "bad");
      return;
    }
    if (!files.some((file) => /\.(md|markdown|txt)$/i.test(file.filename))) {
      toast.push("至少需要一个 Markdown 主文档（.md/.markdown/.txt）", "bad");
      return;
    }
    if (mode === "agent_first" && !allowTransfer) {
      toast.push("agent-first 需要先授权外部传输", "bad");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await post<{ quickstart: QuickstartResult }>("/api/research/quickstart", {
        files,
        mode,
        allow_external_transfer: mode === "agent_first" ? allowTransfer : false,
        provider: mode === "agent_first" ? provider : null,
        start,
        wait_seconds: mode === "agent_first" ? waitSeconds : 0,
      });
      setResult(res.quickstart);
      setJob(null);
      setPollError(null);
      setLastUpdated(null);
      await qc.invalidateQueries({ queryKey: ["projects"] });
      await qc.invalidateQueries({ queryKey: ["overview"] });
      if (res.quickstart.started) toast.push("研究已启动", "ok");
      else if (res.quickstart.waiting_for_agent) toast.push("Agent 任务已排队，页面会自动刷新", "info");
      else if (res.quickstart.readiness.blocking.length) toast.push("研究已准备，但仍有阻塞项", "info");
      else toast.push("研究已准备", "ok");
    } catch (e) {
      setError(e);
      toast.push(e instanceof Error ? e.message : "quickstart 失败", "bad");
    } finally {
      setBusy(false);
    }
  };

  const resume = async () => {
    if (!result) return;
    setBusy(true);
    setError(null);
    try {
      const res = await post<{ quickstart: QuickstartResult }>(
        `/api/research/${result.project_id}/quickstart/resume`,
        { start, wait_seconds: 0 },
      );
      setResult(res.quickstart);
      setRefreshKey((value) => value + 1);
      await qc.invalidateQueries({ queryKey: ["projects"] });
      await qc.invalidateQueries({ queryKey: ["overview"] });
      if (res.quickstart.started) {
        toast.push("研究已启动", "ok");
      } else if (res.quickstart.waiting_for_agent) {
        toast.push("Agent 仍在排队，进度会自动刷新", "info");
      } else if (res.quickstart.readiness.blocking.length) {
        toast.push("草稿已确认，但仍有阻塞项", "info");
      } else {
        toast.push("草稿已确认，准备流程已启动", "ok");
      }
    } catch (e) {
      setError(e);
      toast.push(e instanceof Error ? e.message : "resume 失败", "bad");
    } finally {
      setBusy(false);
    }
  };

  const summary: QuickstartSummary | null = useMemo(() => {
    if (result?.summary) return result.summary;
    const protocol = job?.parsed?.protocol;
    if (!protocol) return null;
    const research = protocol.research;
    const evaluation = research.evaluation;
    const optimization = research.optimization;
    return {
      name: protocol.definition?.name,
      primary_metric: optimization?.primary_metric,
      direction: optimization?.direction,
      minimum_improvement: optimization?.minimum_improvement,
      dataset: {
        name: research.dataset?.name,
        kind: research.dataset?.kind,
        size: research.dataset?.size,
        split: research.dataset?.split,
      },
      baseline: { name: research.baseline?.name, kind: research.baseline?.kind },
      evaluator: { kind: evaluation?.evaluator?.kind, command: evaluation?.evaluator?.command },
      metrics: evaluation?.metrics?.length,
      experiment_budget: job?.parsed?.resources?.experiment_budget,
      wall_time_hours: job?.parsed?.resources?.wall_time_hours,
    };
  }, [result?.summary, job]);

  const semanticStatus = job?.semantic?.status || result?.readiness?.semantic_status || (result?.waiting_for_agent ? "queued" : "");
  const waitingForAgent = semanticStatus === "queued";
  const jobConfirmed = job?.state === "CONFIRMED";
  const jobStopped = job?.state === "FAILED" || job?.state === "CANCELLED";
  const semanticReady = !semanticStatus || semanticStatus === "completed" || semanticStatus === "skipped";
  const projectState = result?.project_state || "";
  const projectRunning = RUNNING_PROJECT_STATES.has(projectState);
  const projectFailed = FAILED_PROJECT_STATES.has(projectState);
  const needsConfirm = !jobConfirmed && semanticReady;
  const needsPrepare = jobConfirmed && (projectState === "DRAFT" || PREPARING_PROJECT_STATES.has(projectState));
  const needsStart = jobConfirmed && projectState === "READY" && start;
  const canResume = result !== null && !result.started && !waitingForAgent
    && !jobStopped && !projectRunning && !projectFailed && semanticReady
    && (needsConfirm || needsPrepare || needsStart);
  const resumeLabel = jobConfirmed ? (projectState === "READY" ? "启动研究" : "继续准备") : "确认并继续";
  const phases = result ? buildPhases(job, result) : [];
  const donePhases = phases.filter((phase) => phase.state === "done").length;
  const errors = Number(job?.validation?.summary?.errors || 0);
  const reviewCount = Number(job?.review?.review_required?.length || result?.readiness?.confirm_required || 0);
  const prepCount = Number(job?.missing?.preparation_tasks?.length || result?.readiness?.preparation || 0);
  const elapsed = job?.created_at ? (clock - new Date(job.created_at).getTime()) / 1000 : 0;
  const lastUpdatedText = lastUpdated
    ? new Date(lastUpdated).toLocaleTimeString("zh-CN", { hour12: false })
    : "—";
  const blockers = (result?.readiness?.blocking || []).filter(
    (item) => !(item.id === "agent.pending" && semanticStatus === "completed"),
  );
  const overall = result?.started
    ? { label: "研究已启动", tone: "ok" }
    : jobConfirmed
      ? { label: result?.project_state === "READY" ? "预检通过" : "草稿已确认", tone: "ok" }
      : waitingForAgent
        ? { label: "等待 Agent", tone: "info" }
        : semanticStatus === "blocked" || semanticStatus === "failed" || semanticStatus === "invalid"
          ? { label: "Agent 阻塞", tone: "bad" }
          : errors > 0
            ? { label: "校验有错误", tone: "bad" }
            : job?.state === "REVIEW_REQUIRED" || job?.state === "PARTIAL_SUCCESS"
              ? { label: "待审核确认", tone: "warn" }
              : { label: result?.project_state || "DRAFT", tone: "muted" };

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">QUICKSTART</div>
          <h1>一键研究</h1>
          <p className="lede">
            上传研究协议 Markdown，一次调用完成建项目、审核确认、冻结、准备、预检与启动。
            科学字段门禁、预检、holdout 与证据规则不会被跳过；缺少资源时会返回具体阻塞项。
          </p>
        </div>
        <Button variant="ghost" icon="projects" onClick={() => navigate("/projects")}>返回项目</Button>
      </div>

      <div className="grid two-one">
        <Card title="上传研究协议" subtitle="主文档支持 .md / .markdown / .txt；可附加 research.yaml、evaluation_spec.yaml、dataset_manifest.json、resource_budget.yaml。单文件 ≤ 1MB。">
          <label
            className={`dropzone spec-drop ${drag ? "drag" : ""}`}
            onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); void readFiles(e.dataTransfer.files); }}
          >
            <input ref={inputRef} type="file" multiple accept=".md,.markdown,.txt,.yaml,.yml,.json" hidden
              onChange={(e) => void readFiles(e.target.files)} />
            <Icon name="download" size={26} />
            <strong>点击选择或拖入研究协议文件</strong>
            <span>文档按不可信输入处理，不会执行其中的命令。</span>
          </label>
          {!!files.length && (
            <div className="chip-row">
              {files.map((file) => (
                <span key={file.filename} className="chip">
                  <Icon name="file" size={12} /> {file.filename}
                  <button className="chip-x" onClick={() => setFiles(files.filter((x) => x.filename !== file.filename))} aria-label="移除">×</button>
                </span>
              ))}
            </div>
          )}
          <div className="notice">
            <Icon name="shield" size={15} />
            <div>导入不会执行 Markdown 中的 Shell/Python/JavaScript，不会下载 URL，也不会修改系统。</div>
          </div>
        </Card>

        <Card title="运行选项" subtitle="默认确定性解析；Agent-first 需要显式授权外部传输。">
          <div className="form">
            <label>
              <span>解析模式</span>
              <select value={mode} onChange={(e) => setMode(e.target.value as "deterministic" | "agent_first")}>
                <option value="deterministic">确定性解析（本机）</option>
                <option value="agent_first">Agent 先起草（需授权）</option>
              </select>
            </label>
            {mode === "agent_first" && (
              <>
                <label className="check-row">
                  <input type="checkbox" checked={allowTransfer} onChange={(e) => setAllowTransfer(e.target.checked)} />
                  <span>允许把研究文档发送给已验证的桌面 Harness（外部数据传输，默认关闭）</span>
                </label>
                <label>
                  <span>Harness Provider</span>
                  <select value={provider} onChange={(e) => setProvider(e.target.value)} disabled={!allowTransfer}>
                    {PROVIDERS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
                  </select>
                </label>
                <label>
                  <span>提交后同步等待 Agent（秒）</span>
                  <input type="number" min={0} max={600} value={waitSeconds}
                    onChange={(e) => setWaitSeconds(Math.max(0, Math.min(600, Number(e.target.value) || 0)))}
                    disabled={!allowTransfer} />
                </label>
              </>
            )}
            <label className="check-row">
              <input type="checkbox" checked={start} onChange={(e) => setStart(e.target.checked)} />
              <span>预检通过后立即启动正式研究</span>
            </label>
            <div className="row gap wrap" style={{ marginTop: 12 }}>
              <Button variant="primary" icon="spark" loading={busy} onClick={() => void run()}
                disabled={!files.length || (mode === "agent_first" && !allowTransfer)}>
                开始研究
              </Button>
              <span className="tiny muted">一次调用；失败时返回可执行的阻塞项。</span>
            </div>
          </div>
        </Card>
      </div>

      {result && (
        <Card
          title="研究启动进度"
          subtitle={`项目 ${result.project_id} · job ${result.job_id || "—"} · mode ${result.mode}`}
          action={<Pill tone={overall.tone} dot>{overall.label}</Pill>}
        >
          <div className="import-progress">
            <div className="row between wrap gap">
              <div className="row gap wrap">
                <span className="tiny muted">{job ? `job ${job.id} · v${job.version}` : "正在读取任务进度"}</span>
              </div>
              <span className="mono tiny muted">{donePhases}/{phases.length} 阶段 · 导入 {job?.progress?.percent ?? 0}%</span>
            </div>
            <ProgressBar value={job?.progress?.percent ?? 0} max={100} />
            <div className="row between wrap gap">
              <span className="tiny muted row gap">
                {polling ? (
                  <>
                    <span className="spin small" /> 自动刷新中 · 已等待 {formatElapsed(elapsed)}
                  </>
                ) : lastUpdated ? `最后更新 ${lastUpdatedText}` : "尚未读取到进度"}
              </span>
              {pollError ? <span className="tiny" style={{ color: "var(--amber)" }}>刷新失败：{pollError}</span> : null}
            </div>
            <div className="row gap wrap">
              {job ? (
                <>
                  <Pill tone={errors ? "bad" : "ok"}>{errors ? `校验错误 ${errors}` : "校验通过"}</Pill>
                  <Pill tone={reviewCount ? "warn" : "ok"}>{reviewCount ? `待确认 ${reviewCount} 项` : "无待确认项"}</Pill>
                  {prepCount ? <Pill tone="info">准备任务 {prepCount}</Pill> : null}
                  {waitingForAgent ? <Pill tone="info">任务 {job.semantic?.task_id || "—"}</Pill> : null}
                </>
              ) : (
                <Pill tone="info">读取任务中</Pill>
              )}
            </div>
          </div>

          <div className="timeline" style={{ marginTop: 16 }}>
            {phases.map((phase) => (
              <div className="timeline-item" key={phase.key}>
                <span
                  className={`timeline-dot ${
                    phase.state === "done" ? "ok"
                      : phase.state === "failed" ? "bad"
                        : phase.state === "blocked" ? "warn"
                          : phase.state === "running" ? "running" : ""
                  }`}
                />
                <div className="timeline-body">
                  <div className="row between wrap gap">
                    <strong>{phase.label}</strong>
                    <Pill tone={PHASE_TONE[phase.state]}>{PHASE_LABEL[phase.state]}</Pill>
                  </div>
                  <p>{phase.detail}</p>
                </div>
              </div>
            ))}
          </div>

          {summary ? (
            <div className="metric-grid compact" style={{ marginTop: 4 }}>
              <Metric label="研究名称" value={summary.name || "—"} sub="从文档提取" icon="projects" />
              <Metric label="主指标" value={summary.primary_metric || "—"}
                sub={`${summary.direction || "—"} · 最小改进 ${summary.minimum_improvement ?? "—"}`} icon="activity" />
              <Metric label="数据集" value={summary.dataset?.name || "—"}
                sub={`${summary.dataset?.kind || "—"} · ${summary.dataset?.size ?? "—"} · ${splitText(summary.dataset?.split)}`} icon="layers" />
              <Metric label="Baseline" value={summary.baseline?.name || "—"} sub={summary.baseline?.kind || "—"} icon="experiments" />
              <Metric label="Evaluator" value={summary.evaluator?.kind || "—"} sub={summary.evaluator?.command || "—"} icon="shield" />
              <Metric label="预算" value={`${summary.experiment_budget ?? "—"} 次`}
                sub={`${summary.wall_time_hours ?? "—"} 小时 · ${summary.metrics ?? "—"} 个指标`} icon="clock" />
            </div>
          ) : (
            <p className="muted" style={{ marginTop: 12 }}>
              Agent 正在起草研究协议；页面会自动刷新，语义结果合并后显示摘要。
            </p>
          )}

          {result.error ? <ErrorBox error={new Error(result.error)} /> : null}

          {blockers.length ? (
            <div style={{ marginTop: 14 }}>
              <h3 style={{ fontSize: 13, marginBottom: 8 }}>当前阻塞项</h3>
              <div className="grid" style={{ gap: 8 }}>
                {blockers.map((item, index) => (
                  <div key={`${item.id}-${index}`} className="check-row status-warn">
                    <Pill tone="warn">{item.id}</Pill>
                    <span>
                      {item.path ? <code>{item.path}</code> : null}
                      {item.path ? " · " : null}
                      {item.detail}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {waitingForAgent ? (
            <div className="notice" style={{ marginTop: 14 }}>
              <Icon name="agents" size={15} />
              <div>
                Agent 任务 <code>{job?.semantic?.task_id || result.readiness.task_id || "—"}</code> 已排队，页面每 3 秒自动刷新。
                Worker 领取并提交后会显示“确认并继续”，不需要反复点击。
              </div>
            </div>
          ) : null}

          <div className="row between wrap gap" style={{ marginTop: 16 }}>
            <label className="check-row">
              <input type="checkbox" checked={start} onChange={(e) => setStart(e.target.checked)} />
              <span>预检通过后立即启动</span>
            </label>
            <div className="row gap wrap">
              <Button
                variant={canResume ? "subtle" : "primary"}
                icon="external"
                onClick={() => navigate(`/projects/${result.project_id}`)}
              >
                打开项目
              </Button>
              {job && (reviewCount > 0 || job.state === "REVIEW_REQUIRED" || job.state === "PARTIAL_SUCCESS") ? (
                <Button variant="subtle" icon="file" onClick={() => navigate(`/projects/new/${result.project_id}`)}>审核草稿</Button>
              ) : null}
              {waitingForAgent ? (
                <Button variant="subtle" icon="refresh" onClick={refresh}>立即刷新</Button>
              ) : canResume ? (
                <Button variant="primary" icon="play" loading={busy} onClick={() => void resume()}>
                  {resumeLabel}
                </Button>
              ) : null}
              <Button
                variant="ghost"
                icon="refresh"
                onClick={() => { setResult(null); setJob(null); setError(null); setPollError(null); }}
              >
                重新开始
              </Button>
            </div>
          </div>
          <p className="tiny muted" style={{ marginTop: 8 }}>
            {jobConfirmed && projectState === "READY"
              ? (start
                ? "“启动研究”会先完成预检，然后启动正式研究。"
                : "研究已准备就绪；勾选上方“预检通过后立即启动”后即可启动。")
              : start
                ? `“${resumeLabel}”会按当前设置自动确认草稿、冻结并准备；预检通过后启动研究。`
                : `“${resumeLabel}”只完成确认、冻结与准备，不自动启动研究。`}
          </p>
        </Card>
      )}

      {error ? <ErrorBox error={error} /> : null}
    </div>
  );
}