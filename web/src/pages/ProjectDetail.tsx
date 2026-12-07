import React, { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import DOMPurify from "dompurify";
import { marked } from "marked";
import { api, del, fmt, post, stateTone } from "../api";
import { experimentName, findingKindLabel, findingStatusLabel, hypothesisStatusLabel, memoryKindLabel, phaseLabel, stateLabel } from "../i18n";
import type { DocumentRow, Experiment, Hypothesis, PreflightCheck, ProjectDetail } from "../types";
import { Icon } from "../components/Icon";
import { Button, Card, CopyButton, DecisionPill, Empty, ErrorBox, Metric, Modal, Pill, ProgressBar, Spinner, StatePill, Tabs, useToast } from "../components/ui";
import { Chart, usePalette } from "../components/Charts";
import { GraphView, focusGraph } from "../components/GraphView";

const ORIGIN_LABELS: Record<string, string> = { programmatic_strategy: "程序化策略", harness: "Harness", human: "人工" };
const MEMORY_KIND_LABELS: Record<string, string> = { semantic: "语义", failure: "失败", episodic: "事件", strategic: "策略" };

const TABS = [
  { key: "overview", label: "总览" },
  { key: "protocol", label: "研究协议" },
  { key: "hypotheses", label: "假设" },
  { key: "experiments", label: "实验" },
  { key: "graph", label: "图谱" },
  { key: "memory", label: "记忆" },
  { key: "artifacts", label: "工件" },
  { key: "report", label: "报告" },
  { key: "settings", label: "设置" },
];

function primaryMetric(p: ProjectDetail): string {
  return p.primary_metric || p.protocol?.research?.optimization?.primary_metric || "score";
}

function holdoutScore(p: ProjectDetail): number | null {
  const holdout = p.final?.holdout || {};
  const metric = primaryMetric(p);
  return holdout.candidate_score
    ?? holdout.candidate_metrics?.[metric]
    ?? holdout.candidate?.macro_f1
    ?? null;
}

function isGenericProject(p: ProjectDetail): boolean {
  return p.config?.execution_adapter === "command";
}

function metricDirection(p: ProjectDetail): string {
  return p.protocol?.research?.optimization?.direction || p.goal?.direction || "maximize";
}

export function ProjectDetailPage() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") || "overview";
  const qc = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const palette = usePalette();
  const [selectedExp, setSelectedExp] = useState<string | null>(null);
  const [budgetOpen, setBudgetOpen] = useState(false);

  const project = useQuery({ queryKey: ["project", id], queryFn: () => api<{ project: ProjectDetail }>(`/api/projects/${id}`) });
  const experiments = useQuery({ queryKey: ["experiments", id], queryFn: () => api<any>(`/api/projects/${id}/experiments`), enabled: Boolean(id) });
  const hypotheses = useQuery({ queryKey: ["hypotheses", id], queryFn: () => api<any>(`/api/projects/${id}/hypotheses`), enabled: Boolean(id) });
  const findings = useQuery({ queryKey: ["findings", id], queryFn: () => api<any>(`/api/projects/${id}/findings`), enabled: Boolean(id) });
  const memory = useQuery({ queryKey: ["memory", id], queryFn: () => api<any>(`/api/projects/${id}/memory`), enabled: Boolean(id && tab === "memory") });
  const artifacts = useQuery({ queryKey: ["artifacts", id], queryFn: () => api<any>(`/api/projects/${id}/artifacts`), enabled: Boolean(id && tab === "artifacts") });
  const graph = useQuery({ queryKey: ["graph", id], queryFn: () => api<any>(`/api/projects/${id}/graph`), enabled: Boolean(id && tab === "graph") });
  const report = useQuery({ queryKey: ["report", id], queryFn: () => api<any>(`/api/projects/${id}/report`), enabled: Boolean(id && tab === "report") });
  const protocol = useQuery({ queryKey: ["protocol", id], queryFn: () => api<any>(`/api/projects/${id}/protocol`), enabled: Boolean(id && tab === "protocol") });

  const action = useMutation({
    mutationFn: (act: string) => post(`/api/projects/${id}/actions/${act}`),
    onSuccess: () => { toast.push("Control action accepted", "ok"); qc.invalidateQueries(); },
    onError: (e) => toast.push(e instanceof Error ? e.message : "action failed", "bad"),
  });

  if (project.isLoading) return <div className="page"><Spinner label="正在加载项目工作区" /></div>;
  if (project.error) return <div className="page"><ErrorBox error={project.error} /></div>;
  const p = project.data!.project;
  const exps: Experiment[] = experiments.data?.experiments || [];
  const hyps: Hypothesis[] = hypotheses.data?.hypotheses || [];
  const fnd = findings.data?.findings || [];
  const budget = p.budget_status;
  const direction = metricDirection(p);
  const relativeToBaseline = p.best_score != null && p.baseline?.score != null
    ? (direction === "minimize" ? p.baseline.score - p.best_score : p.best_score - p.baseline.score)
    : null;

  const setTab = (t: string) => setParams({ tab: t }, { replace: true });

  const builderProject = Boolean(p.creation_mode && p.creation_mode !== "legacy");
  const gate = p.preflight_gate || { ok: true, reason: "" };
  const canStart = builderProject ? p.state === "READY" && gate.ok : ["DRAFT", "READY", "BLOCKED"].includes(p.state);
  const canBuild = builderProject && !p.protocol_frozen_at && ["DRAFT", "SCOPING", "DESIGNING", "REVIEW_REQUIRED", "BLOCKED"].includes(p.state);
  const canPause = ["BASELINING", "RUNNING", "PLANNING", "EXECUTING", "EVALUATING", "VERIFYING", "DECIDING", "RECORDING", "WAITING_FOR_AGENT"].includes(p.state);
  const canResume = ["PAUSED", "BLOCKED"].includes(p.state);
  const isTerminal = ["COMPLETED", "STOPPED", "FAILED", "CANCELLED"].includes(p.state);

  const control = (
    <div className="row gap wrap">
      {builderProject && !gate.ok && <Pill tone="warn" >{gate.reason}</Pill>}
      {canBuild && <Button icon="settings" onClick={() => navigate(`/projects/new/${p.id}`)}>继续构建</Button>}
      {canStart && <Button variant="primary" icon="play" loading={action.isPending} onClick={() => action.mutate("start")}>开始</Button>}
      {canPause && <Button icon="pause" loading={action.isPending} onClick={() => action.mutate("pause")}>暂停</Button>}
      {canResume && <Button variant="primary" icon="play" loading={action.isPending} onClick={() => action.mutate("resume")}>继续</Button>}
      {!isTerminal && <Button variant="danger" icon="stop" onClick={() => { if (confirm("停止本地派发？外部 Harness 任务可能继续运行。")) action.mutate("stop"); }}>停止</Button>}
      {!isTerminal && <Button variant="ghost" icon="x" onClick={() => { if (confirm("取消研究？证据会保留，但项目进入 CANCELLED 终态。")) action.mutate("cancel"); }}>取消</Button>}
      <Button variant="ghost" icon="refresh" onClick={() => qc.invalidateQueries()}>刷新</Button>
    </div>
  );

  return (
    <div className="page project-workspace">
      <div className="project-head">
        <div className="project-head-main">
          <div className="row gap wrap">
            <StatePill state={p.state} />
            <Pill tone="muted">{phaseLabel(p.phase)}</Pill>
            {p.worker_online ? <Pill tone="ok" dot>工作进程在线</Pill> : <Pill tone="warn" dot>工作进程离线</Pill>}
            {p.final?.holdout?.verified && <Pill tone="ok"><Icon name="shield" size={12} /> 留出集已验证</Pill>}
          </div>
          <h1>{p.name}</h1>
          <p className="lede">{p.goal?.objective || p.description}</p>
          <div className="row gap wrap small muted">
            <span>ID <code>{p.id}</code></span>
            <span>指标 <code>{primaryMetric(p)}</code></span>
            <span>创建于 {fmt.time(p.created_at)}</span>
          </div>
        </div>
        <div className="project-head-actions">{control}</div>
      </div>

      <div className="project-scorebar">
        <div><span>基线</span><strong className="mono">{fmt.score(p.baseline?.score)}</strong></div>
        <div><span>最佳开发集</span><strong className="mono accent">{fmt.score(p.best_score)}</strong></div>
        <div><span>相对基线</span><strong className={`mono ${relativeToBaseline != null ? (relativeToBaseline > 0 ? "pos" : relativeToBaseline < 0 ? "neg" : "") : ""}`}>{relativeToBaseline != null ? `${relativeToBaseline >= 0 ? "+" : ""}${fmt.score(relativeToBaseline)}` : "—"}</strong></div>
        <div><span>留出验证</span><strong className="mono">{fmt.score(holdoutScore(p))}</strong></div>
        <div><span>实验数</span><strong className="mono">{budget.experiments_used} / {budget.limits.max_experiments}</strong></div>
        <div className="scorebar-progress"><ProgressBar value={budget.experiments_used} max={budget.limits.max_experiments} /></div>
      </div>

      <Tabs tabs={TABS.map((t) => ({
        ...t,
        count: t.key === "hypotheses" ? hyps.length : t.key === "experiments" ? exps.length : t.key === "memory" ? fnd.length : undefined,
      }))} active={tab} onChange={setTab} />

      {tab === "overview" && <OverviewTab p={p} exps={exps} findings={fnd} palette={palette} onExp={setSelectedExp} />}
      {tab === "protocol" && <ProtocolTab p={p} q={protocol} onOpenBuilder={() => navigate(`/projects/new/${p.id}`)} onRefresh={() => { protocol.refetch(); qc.invalidateQueries(); }} />}
      {tab === "hypotheses" && <HypothesesTab hyps={hyps} />}
      {tab === "experiments" && <ExperimentsTab exps={exps} onSelect={setSelectedExp} />}
      {tab === "graph" && (
        <Card title="研究图谱" subtitle="目标 → 假设 → 实验 → 发现。点击实验节点可查看详情。"
          action={graph.isFetching ? <Spinner label="" /> : <Pill tone="info">{graph.data?.nodes?.length || 0} 个节点</Pill>}>
          {graph.data ? <GraphView {...focusGraph(graph.data.nodes, graph.data.edges, 6)} height={680}
            onSelect={(nid, kind) => { if (kind === "experiment") setSelectedExp(nid); else if (kind === "finding") setTab("memory"); }} /> :
            <Empty title="图谱为空" hint="启动项目后会生成假设与实验节点。" icon="graph" />}
        </Card>
      )}
      {tab === "memory" && <MemoryTab memory={memory.data?.memory || []} literature={memory.data?.literature || []} findings={fnd} />}
      {tab === "artifacts" && <ArtifactsTab artifacts={artifacts.data?.artifacts || []} />}
      {tab === "report" && <ReportTab report={report} onRefresh={() => report.refetch()} />}
      {tab === "settings" && <SettingsTab p={p} onBudget={() => setBudgetOpen(true)} onDelete={() => {
        if (!confirm(`删除研究项目「${p.name}」？\n\n项目将移入回收站，实验、证据和文档不会被永久删除，可在回收站恢复。`)) return;
        del(`/api/projects/${id}`).then(() => {
          toast.push("项目已移入回收站", "ok");
          qc.invalidateQueries();
          navigate("/projects");
        }).catch((e) => toast.push(e instanceof Error ? e.message : String(e), "bad"));
      }} />}

      {selectedExp && <ExperimentModal id={selectedExp} onClose={() => setSelectedExp(null)} />}
      {budgetOpen && <BudgetModal p={p} onClose={() => setBudgetOpen(false)} onDone={() => { setBudgetOpen(false); qc.invalidateQueries(); }} />}
    </div>
  );
}

function BaselineMetricList({ baseline }: { baseline: Record<string, any> }) {
  const entries = Object.entries(baseline?.metrics || {});
  if (!entries.length) {
    return <Empty title="尚未测量基线" hint="启动项目后会计算受保护的基线。" icon="layers" />;
  }
  return (
    <div className="kv-list">
      {entries.map(([key, value]) => (
        <div className="kv" key={key}>
          <span>{key}</span>
          <strong className="mono">{typeof value === "number" ? fmt.score(value) : String(value)}</strong>
        </div>
      ))}
    </div>
  );
}

function OverviewTab({ p, exps, findings, palette, onExp }:
  { p: ProjectDetail; exps: Experiment[]; findings: any[]; palette: ReturnType<typeof usePalette>; onExp: (id: string) => void }) {
  const asc = [...exps].sort((a, b) => a.created_at.localeCompare(b.created_at));
  const baseline = p.baseline?.score;
  const best = p.best_score;
  const metric = primaryMetric(p);
  const generic = isGenericProject(p);
  const direction = metricDirection(p);
  const improvement = best != null && baseline != null
    ? (direction === "minimize" ? baseline - best : best - baseline)
    : null;
  const baselineLatency = p.baseline?.latency_ms ?? p.baseline?.metrics?.latency_ms;
  const bestPath: number[] = [];
  let cur = baseline ?? (direction === "minimize" ? Number.POSITIVE_INFINITY : 0);
  asc.forEach((e) => {
    if (e.candidate_score == null) return;
    if (direction === "minimize" ? e.candidate_score < cur : e.candidate_score > cur) cur = e.candidate_score;
    bestPath.push(cur);
  });

  const chartOption = useMemo(() => ({
    backgroundColor: "transparent",
    grid: { left: 48, right: 20, top: 26, bottom: 32 },
    tooltip: { trigger: "axis", backgroundColor: palette.panel, borderColor: palette.grid, textStyle: { color: palette.textStrong, fontSize: 11 } },
    legend: { right: 0, top: 0, textStyle: { color: palette.text, fontSize: 10 }, itemWidth: 10, itemHeight: 2 },
    xAxis: { type: "category", data: asc.map((e, i) => `#${i + 1}`), axisLabel: { color: palette.text, fontSize: 9 }, axisLine: { lineStyle: { color: palette.axis } }, axisTick: { show: false } },
    yAxis: { type: "value", scale: true, splitLine: { lineStyle: { color: palette.grid } }, axisLabel: { color: palette.text, fontSize: 9 } },
    series: [
      { name: "candidate", type: "line", data: asc.map((e) => e.candidate_score), symbol: "circle", symbolSize: 5, lineStyle: { color: palette.blue, width: 1.4 }, itemStyle: { color: palette.blue }, areaStyle: { color: palette.blue, opacity: 0.05 } },
      { name: "best", type: "line", step: "end", data: bestPath, symbol: "none", lineStyle: { color: palette.teal, width: 2 } },
      ...(baseline != null ? [{ name: "baseline", type: "line" as const, data: asc.map(() => baseline), symbol: "none", lineStyle: { color: palette.amber, width: 1, type: "dashed" as const } }] : []),
    ],
  }), [asc, bestPath, baseline, palette]);

  const perClass = Object.entries(p.baseline?.per_class || {});
  const perClassOption = useMemo(() => ({
    backgroundColor: "transparent",
    grid: { left: 78, right: 30, top: 10, bottom: 24 },
    tooltip: { trigger: "axis", backgroundColor: palette.panel, borderColor: palette.grid, textStyle: { color: palette.textStrong, fontSize: 11 } },
    xAxis: { type: "value", max: 1, splitLine: { lineStyle: { color: palette.grid } }, axisLabel: { color: palette.text, fontSize: 9 } },
    yAxis: { type: "category", data: perClass.map(([k]) => k), axisLabel: { color: palette.text, fontSize: 9 }, axisLine: { show: false }, axisTick: { show: false } },
    series: [{ type: "bar", data: perClass.map(([, v]: any) => v.f1), itemStyle: { color: palette.blue, borderRadius: [0, 3, 3, 0] }, barWidth: 10,
      label: { show: true, position: "right", color: palette.text, fontSize: 9, formatter: (x: any) => Number(x.value).toFixed(3) } }],
  }), [perClass, palette]);

  return (
    <div className="tab-body">
      <div className="metric-grid compact">
        <Metric label="基线开发集" value={fmt.score(baseline)} sub={p.baseline?.dataset?.name || "—"} icon="layers" />
        <Metric label="最佳开发集" value={fmt.score(best)} tone="teal" sub={`${exps.filter((e) => e.decision?.startsWith("accept")).length} 个接受`} icon="zap" />
        <Metric label="提升幅度" value={improvement != null ? `${improvement >= 0 ? "+" : ""}${fmt.score(improvement)}` : "—"} tone={improvement != null && improvement > 0 ? "teal" : ""} sub={`${metric} 绝对提升`} icon="activity" />
        <Metric label="留出验证" value={p.final?.holdout?.verified ? fmt.score(p.verified_score) : "—"} sub={p.final?.holdout?.verified ? "冻结后验证一次" : "冻结前不公开"} icon="shield" />
        <Metric label="开放任务" value={p.counts.open_tasks} sub={`累计 ${p.budget_status.agent_tasks_used} 个智能体任务`} icon="agents" />
        <Metric label="延迟" value={baselineLatency != null ? `${Number(baselineLatency).toFixed(3)}ms` : "—"} sub={generic ? "项目自带评估器指标" : (p.config?.evaluation?.constraints?.max_latency_ms || 5) + "ms 硬约束"} icon="clock" />
      </div>

      <div className="grid two-one">
        <Card title="开发集轨迹" subtitle={generic ? "项目自带确定性评估器 · 每个点均为真实测量" : "固定评估器 · 配对自助法 · 每个点均为真实测量"}>
          {asc.length ? <Chart option={chartOption} height={300} /> : <Empty title="还没有实验" hint="启动项目后会测量基线与首批候选。" icon="experiments" />}
        </Card>
        <Card title={perClass.length ? "基线分类 F1" : "基线指标"} subtitle={perClass.length ? "失败主要集中在哪些类别" : "项目自带评估器的真实基线输出"}>
          {perClass.length ? <Chart option={perClassOption} height={300} /> : <BaselineMetricList baseline={p.baseline} />}
        </Card>
      </div>

      <div className="grid two-one">
        <Card title="实验明细" subtitle="接受与拒绝的候选都会保留"
          action={<span className="muted small">{exps.length} 个实验</span>} flush>
          {asc.length ? (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>#</th><th>名称</th><th>基线</th><th>候选</th><th>Δ</th><th>p</th><th>决策</th><th>提交</th></tr></thead>
                <tbody>
                  {[...asc].reverse().map((e, i) => (
                    <tr key={e.id} className="clickable" onClick={() => onExp(e.id)}>
                      <td className="muted mono">{asc.length - i}</td>
                      <td className="truncate" style={{ maxWidth: 280 }}>{experimentName(e.name)}</td>
                      <td className="mono">{fmt.score(e.baseline_score)}</td>
                      <td className="mono strong">{fmt.score(e.candidate_score)}</td>
                      <td className={`mono ${(e.improvement || 0) > 0 ? "pos" : "neg"}`}>{e.improvement != null ? `${e.improvement > 0 ? "+" : ""}${fmt.score(e.improvement)}` : "—"}</td>
                      <td className="mono muted">{fmt.score(e.statistical_confidence, 2)}</td>
                      <td><DecisionPill decision={e.decision} /></td>
                      <td className="mono small muted">{(e.commit_ref || "").slice(0, 8) || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <div className="pad"><Empty title="没有实验" hint="引擎会记录每个候选，包括失败结果。" icon="experiments" /></div>}
        </Card>

        <Card title="研究发现" subtitle="临时结论与已验证结论明确区分">
          {findings.length ? findings.map((f: any) => (
            <div key={f.id} className="finding-item">
              <div className="finding-head"><Pill tone={f.status === "verified" ? "ok" : f.status === "refuted" ? "bad" : "warn"}>{findingStatusLabel(f.status)}</Pill><span className="muted small">置信度 {fmt.score(f.confidence, 2)}</span></div>
              <div className="finding-title">{experimentName(f.title)}</div>
              <div className="finding-text">{f.statement}</div>
            </div>
          )) : <Empty title="还没有发现" hint="被接受的假设会成为带证据链接的发现。" icon="spark" />}
        </Card>
      </div>

      <div className="grid two">
        <Card title="当前最佳配置" subtitle="冻结证据以内容寻址工件保存">
          {p.branch?.best_config ? <JsonBlock value={p.branch.best_config} /> : <Empty title="暂无被接受的配置" hint="基线仍是当前保留方案。" icon="layers" />}
        </Card>
        <Card title="基线证据" subtitle={`数据集 ${p.baseline?.dataset?.name || "—"}`}>
          <div className="kv-list">
            <div className="kv"><span>分数</span><strong className="mono">{fmt.score(p.baseline?.score)}</strong></div>
            <div className="kv"><span>准确率</span><strong className="mono">{fmt.score(p.baseline?.accuracy)}</strong></div>
            <div className="kv"><span>延迟</span><strong className="mono">{p.baseline?.latency_ms != null ? `${Number(p.baseline.latency_ms).toFixed(4)} ms` : "—"}</strong></div>
            <div className="kv"><span>SHA-256</span><strong className="mono small">{(p.baseline?.dataset?.sha256 || "").slice(0, 20)}…</strong></div>
            <div className="kv"><span>工件</span><strong className="mono small">{p.baseline?.artifact_id || "—"}</strong></div>
          </div>
          {p.error && <div className="notice bad"><Icon name="alert" size={14} /> {p.error}</div>}
        </Card>
      </div>
    </div>
  );
}

function JsonBlock({ value }: { value: any }) {
  return <pre className="json-block">{JSON.stringify(value, null, 2)}</pre>;
}

function HypothesesTab({ hyps }: { hyps: Hypothesis[] }) {
  if (!hyps.length) return <Card><Empty title="还没有假设" hint="策略会生成假设，并持久化其否证条件。" icon="spark" /></Card>;
  return (
    <div className="hyp-grid">
      {hyps.map((h) => (
        <div key={h.id} className="hyp-card">
          <div className="row between">
            <Pill tone={h.status === "supported" ? "ok" : h.status === "refuted" ? "bad" : "warn"}>{hypothesisStatusLabel(h.status)}</Pill>
            <span className="muted small">{ORIGIN_LABELS[h.origin] || h.origin}</span>
          </div>
          <h3>{h.title}</h3>
          <p className="hyp-statement">{h.hypothesis}</p>
          <div className="hyp-meta">
            <div><span>问题</span>{h.question}</div>
            <div><span>动机</span>{h.motivation}</div>
            <div><span>方法</span>{h.method}</div>
            <div><span>否证条件</span>{h.falsification_criteria}</div>
            <div><span>风险</span>{h.risk}</div>
          </div>
          <div className="hyp-foot"><span className="mono">{h.id}</span><span>{fmt.time(h.created_at)}</span></div>
        </div>
      ))}
    </div>
  );
}

function ExperimentsTab({ exps, onSelect }: { exps: Experiment[]; onSelect: (id: string) => void }) {
  return (
    <Card title="全部实验" subtitle="可检索的实验明细；点击行查看差异、日志、决策与复现" flush
      action={<Pill tone="info">{exps.length} records</Pill>}>
      {exps.length ? (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>ID</th><th>名称</th><th>状态</th><th>基线</th><th>候选</th><th>Δ</th><th>p_min</th><th>约束</th><th>决策</th><th>耗时</th></tr></thead>
            <tbody>
              {exps.map((e) => (
                <tr key={e.id} className="clickable" onClick={() => onSelect(e.id)}>
                  <td className="mono small">{e.id.replace("exp_", "")}</td>
                  <td className="truncate" style={{ maxWidth: 260 }}>{experimentName(e.name)}</td>
                  <td><Pill tone={e.run_state === "completed" ? "ok" : e.run_state === "failed" ? "bad" : "warn"}>{e.run_state || e.status}</Pill></td>
                  <td className="mono">{fmt.score(e.baseline_score)}</td>
                  <td className="mono strong">{fmt.score(e.candidate_score)}</td>
                  <td className={`mono ${(e.improvement || 0) > 0 ? "pos" : "neg"}`}>{e.improvement != null ? `${e.improvement > 0 ? "+" : ""}${fmt.score(e.improvement)}` : "—"}</td>
                  <td className="mono muted">{fmt.score(e.statistical_confidence, 2)}</td>
                  <td>{e.constraints_satisfied === 1 ? <Pill tone="ok">通过</Pill> : <Pill tone="bad">失败</Pill>}</td>
                  <td><DecisionPill decision={e.decision} /></td>
                  <td className="muted small">{fmt.duration(e.run_duration_s)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <div className="pad"><Empty title="没有实验" hint="启动项目后会创建第一个被测量的候选。" icon="experiments" /></div>}
    </Card>
  );
}

function MemoryTab({ memory, literature, findings }: { memory: any[]; literature: any[]; findings: any[] }) {
  return (
    <div className="grid two">
      <Card title="语义 / 失败记忆" subtitle="带证据的经验与负结果">
        {memory.length ? memory.map((m) => (
          <div key={m.id} className="memory-item">
            <div className="row between"><Pill tone={m.kind === "failure" ? "bad" : m.kind === "semantic" ? "ok" : "info"}>{memoryKindLabel(m.kind)}</Pill><span className="muted small">conf {fmt.score(m.confidence, 2)}</span></div>
            <div className="memory-title">{m.title}</div>
            <div className="memory-content">{m.content}</div>
            <div className="muted small mono">{(m.refs || []).join(" · ") || "no refs"}</div>
          </div>
        )) : <Empty title="记忆为空" hint="接受与拒绝的实验都会形成语义/失败记忆。" icon="memory" />}
      </Card>
      <div className="stack">
        <Card title="验证发现" subtitle="留出集验证结论与临时结论">
          {findings.length ? findings.map((f: any) => (
            <div key={f.id} className="finding-item">
              <div className="finding-head"><Pill tone={f.status === "verified" ? "ok" : f.status === "refuted" ? "bad" : "warn"}>{findingStatusLabel(f.status)}</Pill><span className="muted small">{findingKindLabel(f.kind)}</span></div>
              <div className="finding-title">{experimentName(f.title)}</div><div className="finding-text">{f.statement}</div>
            </div>
          )) : <Empty title="暂无发现" icon="spark" />}
        </Card>
        <Card title="文献" subtitle="不可信外部来源会带可信度状态保存">
          {literature.length ? literature.map((l) => (
            <div key={l.id} className="memory-item"><div className="memory-title">{l.title}</div><div className="muted small">{l.url}</div></div>
          )) : <Empty title="尚未关联文献" hint="文献研究需要已验证 Harness；条目会标记为未验证。" icon="file" />}
        </Card>
      </div>
    </div>
  );
}

function ArtifactsTab({ artifacts }: { artifacts: any[] }) {
  return (
    <Card title="工件" subtitle="内容寻址、不可篡改的证据" flush>
      {artifacts.length ? (
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>类型</th><th>ID</th><th>SHA-256</th><th>大小</th><th>MIME</th><th>创建时间</th><th /></tr></thead>
            <tbody>
              {artifacts.map((a) => (
                <tr key={a.id}>
                  <td><Pill tone="info">{a.kind}</Pill></td>
                  <td className="mono small">{a.id}</td>
                  <td className="mono small muted">{a.sha256.slice(0, 20)}…</td>
                  <td className="mono small">{a.size_bytes < 1024 ? `${a.size_bytes} B` : `${(a.size_bytes / 1024).toFixed(1)} KB`}</td>
                  <td className="small muted">{a.mime}</td>
                  <td className="small muted">{fmt.time(a.created_at)}</td>
                  <td><a className="btn btn-ghost btn-sm" href={`/api/artifacts/${a.id}/download`}><Icon name="download" size={14} /> 下载</a></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <div className="pad"><Empty title="没有工件" hint="评估 JSON、日志、配置和报告会出现在这里。" icon="file" /></div>}
    </Card>
  );
}

function ReportTab({ report, onRefresh }: { report: any; onRefresh: () => void }) {
  const md = report.data?.report?.markdown || "";
  const html = useMemo(() => (md ? DOMPurify.sanitize(marked.parse(md) as string) : ""), [md]);
  const download = () => {
    const blob = new Blob([md], { type: "text/markdown" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "research-report.md";
    a.click();
    URL.revokeObjectURL(a.href);
  };
  return (
    <Card title="研究报告" subtitle="由数据库生成，每个数字都可追溯到实验"
      action={<div className="row gap"><Button size="sm" icon="refresh" onClick={onRefresh} loading={report.isFetching}>重新生成</Button><Button size="sm" icon="download" onClick={download} disabled={!md}>下载 .md</Button></div>}>
      {report.isLoading ? <Spinner label="正在生成报告" /> : md ? (
        <article className="markdown" dangerouslySetInnerHTML={{ __html: html }} />
      ) : <Empty title="报告暂不可用" hint="完成基线测量或项目收尾后即可生成。" icon="file" />}
    </Card>
  );
}

function SettingsTab({ p, onBudget, onDelete }: { p: ProjectDetail; onBudget: () => void; onDelete: () => void }) {
  return (
    <div className="grid two">
      <Card title="研究配置" subtitle="启动后冻结；修改需要新项目或审批">
        <JsonBlock value={{ config: p.config, budget: p.budget, routing: p.routing }} />
      </Card>
      <div className="stack">
        <Card title="预算" subtitle="硬约束；不透明外部任务无法保证 Token 上限">
          <div className="kv-list">
            <div className="kv"><span>实验</span><strong>{p.budget_status.experiments_used} / {p.budget_status.limits.max_experiments}</strong></div>
            <div className="kv"><span>智能体任务</span><strong>{p.budget_status.agent_tasks_used} / {p.budget_status.limits.max_agent_tasks}</strong></div>
            <div className="kv"><span>运行时长</span><strong>{p.budget_status.runtime_hours_used} / {p.budget_status.limits.max_runtime_hours} h</strong></div>
            <div className="kv"><span>Token</span><strong>{p.budget_status.tokens_observed ? `${p.budget_status.tokens_input} / ${p.budget_status.tokens_output}` : "未知"}</strong></div>
            <div className="kv"><span>付费成本</span><strong>${p.budget_status.cost_usd}</strong></div>
          </div>
          <div className="row gap mt12"><Button icon="settings" onClick={onBudget}>调整预算</Button>
            {["COMPLETED", "STOPPED", "FAILED", "BLOCKED", "DRAFT", "DESIGNING", "REVIEW_REQUIRED", "READY"].includes(p.state) && <Button variant="danger" icon="trash" onClick={onDelete}>删除项目</Button>}</div>
        </Card>
        <Card title="保护状态" subtitle="评估器与留出集不在候选可触及范围内">
          <div className="kv-list">
            <div className="kv"><span>评估器</span><Pill tone="ok">受保护</Pill></div>
            <div className="kv"><span>留出集</span><Pill tone={p.final?.holdout?.valid ? "ok" : "muted"}>{p.final?.holdout?.valid ? "已使用一次" : "已封存"}</Pill></div>
            <div className="kv"><span>候选代码</span><Pill tone="ok">仅数据</Pill></div>
            <div className="kv"><span>沙箱</span><span className="small">进程隔离</span></div>
          </div>
        </Card>
      </div>
    </div>
  );
}


const CHECK_TONE: Record<string, "ok" | "warn" | "bad" | "muted"> = { pass: "ok", warn: "warn", fail: "bad", skip: "muted" };

function DocumentCard({ pid, doc, frozen, onRefresh }: { pid: string; doc: DocumentRow; frozen: boolean; onRefresh: () => void }) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [content, setContent] = useState(doc.content);
  const [saving, setSaving] = useState(false);
  const [versions, setVersions] = useState<any[]>([]);
  const editable = !frozen && doc.doc_type !== "source" && !doc.doc_type.startsWith("source/");
  const structured = doc.structured;
  const toggle = async () => {
    if (!open) {
      try {
        const res = await api<any>(`/api/projects/${pid}/documents/detail?doc_type=${encodeURIComponent(doc.doc_type)}`);
        setVersions(res.versions || []);
      } catch { /* preview remains available */ }
    }
    setOpen(!open);
  };
  const save = async () => {
    setSaving(true);
    try {
      await api(`/api/projects/${pid}/documents`, { method: "PUT", body: JSON.stringify({ doc_type: doc.doc_type, content }) });
      toast.push(structured ? "文档已同步到研究协议并重新生成工件" : "文档版本已保存", "ok");
      onRefresh();
    } catch (e) {
      toast.push(e instanceof Error ? e.message : "保存失败", "bad");
    } finally {
      setSaving(false);
    }
  };
  const download = () => {
    const blob = new Blob([doc.content], { type: "text/plain;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = doc.doc_type.replaceAll("/", "_");
    a.click();
    URL.revokeObjectURL(a.href);
  };
  return (
    <div className={`doc-card ${doc.structured ? "structured" : ""}`}>
      <div className="doc-head">
        <div>
          <div className="row gap wrap">
            <strong>{doc.title}</strong>
            <Pill tone="muted">v{doc.version}</Pill>
            {doc.structured && <Pill tone="info">结构化</Pill>}
            <Pill tone={doc.source === "user" ? "warn" : "muted"}>{doc.source}</Pill>
          </div>
          <div className="muted tiny mono">{doc.sha256.slice(0, 20)}… · {fmt.time(doc.updated_at)}</div>
        </div>
        <div className="row gap">
          <button className="btn btn-ghost btn-sm" onClick={toggle}>{open ? "收起" : "预览"}</button>
          <button className="btn btn-ghost btn-sm" onClick={download}><Icon name="download" size={14} /></button>
        </div>
      </div>
      {open && (
        <div className="doc-body">
          {editable ? (
            <>
              <textarea className="doc-editor" rows={12} value={content} onChange={(e) => setContent(e.target.value)} spellCheck={false} />
              <div className="row between wrap gap">
                <span className="muted tiny">{structured ? "保存会解析该文档并同步回数据库，然后重新生成全部工件。" : "保存为新版本；不改变研究协议。"}</span>
                <button className="btn btn-primary btn-sm" disabled={saving || content === doc.content} onClick={save}>
                  {saving ? <span className="spin small" /> : <Icon name="check" size={14} />} 保存新版本
                </button>
              </div>
            </>
          ) : (
            <pre className="doc-preview">{doc.content.slice(0, 12000)}{doc.content.length > 12000 ? "\n…（已截断预览，下载查看完整内容）" : ""}</pre>
          )}
          {!!versions.length && (
            <div className="doc-versions">
              <span className="muted small">历史版本：</span>
              {versions.slice(0, 8).map((v) => <span key={v.id} className="chip">v{v.version} · {v.source} · {fmt.time(v.created_at)}</span>)}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function ProtocolTab({ p, q, onOpenBuilder, onRefresh }: { p: ProjectDetail; q: any; onOpenBuilder: () => void; onRefresh: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  if (q.isLoading) return <Spinner label="正在加载研究协议" />;
  if (q.error) return <ErrorBox error={q.error} />;
  const d = q.data;
  if (d.creation_mode === "legacy" || !d.protocol?.schema_version) {
    return <Card title="研究协议" subtitle="旧版项目"><Empty title="旧版项目没有 Research Protocol" hint="该项目由旧版创建流程创建，保留原有目标与实验闭环。新项目请使用 Research Project Builder。" icon="projects" /></Card>;
  }
  const protocol = d.protocol;
  const resources = d.resources;
  const validation = d.validation;
  const preflight = d.preflight || {};
  const docs: DocumentRow[] = d.documents?.documents || [];
  const frozen = Boolean(d.protocol_frozen_at);
  const checks: PreflightCheck[] = preflight.checks || [];
  const runPreflight = async () => {
    setBusy(true);
    try {
      const res = await post<any>(`/api/projects/${p.id}/preflight`);
      toast.push(res.report?.passed ? "预检通过" : "预检未通过，项目保持阻塞", res.report?.passed ? "ok" : "bad");
      q.refetch();
      onRefresh();
    } catch (e) {
      toast.push(e instanceof Error ? e.message : "预检失败", "bad");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="tab-body stack">
      <div className="grid two-one">
        <Card title="研究协议" subtitle={`${protocol.research_type} · ${protocol.provenance?.planner || "not_generated"}`}
          action={<div className="row gap">
            {!frozen && <Button size="sm" icon="settings" onClick={onOpenBuilder}>继续构建</Button>}
            {frozen && <Button size="sm" icon="refresh" loading={busy} onClick={runPreflight}>重新预检</Button>}
          </div>}>
          <div className="kv-list">
            <div className="kv"><span>研究问题</span><strong>{protocol.definition.question || "—"}</strong></div>
            <div className="kv"><span>研究目标</span><span>{(protocol.definition.objectives || []).join("；") || "—"}</span></div>
            <div className="kv"><span>Planner</span><strong>{protocol.provenance?.planner || "not_generated"} · {protocol.provenance?.provider || "local"}</strong></div>
            <div className="kv"><span>Planner Run</span><strong className="mono small">{protocol.provenance?.planner_run_id || "—"}</strong></div>
            <div className="kv"><span>协议版本</span><strong>v{d.protocol_version || 0} {frozen ? "· 已冻结" : "· 草案"}</strong></div>
            <div className="kv"><span>协议哈希</span><strong className="mono small">{(d.protocol_hash || "—").slice(0, 24)}</strong></div>
            <div className="kv"><span>冻结时间</span><span>{d.protocol_frozen_at ? fmt.time(d.protocol_frozen_at) : "—"}</span></div>
            <div className="kv"><span>Preflight</span><Pill tone={preflight.passed ? "ok" : "warn"}>{preflight.passed ? "通过" : preflight.generated_at ? "未通过" : "未运行"}</Pill></div>
          </div>
          {!!validation?.errors?.length && <div className="notice bad"><Icon name="alert" size={15} /><div>{validation.errors.slice(0, 4).map((x: any) => `${x.path}: ${x.message}`).join("；")}</div></div>}
          {!!validation?.warnings?.length && <div className="notice warn"><Icon name="alert" size={15} /><div>{validation.warnings.slice(0, 4).map((x: any) => x.message).join("；")}</div></div>}
        </Card>
        <Card title="数据与执行" subtitle="Baseline / Evaluator / 资源">
          <div className="kv-list">
            <div className="kv"><span>数据集</span><strong>{protocol.research.dataset.name || "—"} · {protocol.research.dataset.kind}</strong></div>
            <div className="kv"><span>SHA-256</span><strong className="mono tiny">{(protocol.research.dataset.sha256 || "—").slice(0, 24)}</strong></div>
            <div className="kv"><span>Baseline</span><strong>{protocol.research.baseline.name || "—"} · {protocol.research.baseline.kind}</strong></div>
            <div className="kv"><span>Evaluator</span><strong>{protocol.research.evaluation.evaluator.kind}</strong></div>
            <div className="kv"><span>评估模式</span><strong>{protocol.research.evaluation.mode}</strong></div>
            <div className="kv"><span>执行方式</span><strong>{resources.execution_profile}</strong></div>
            <div className="kv"><span>实验预算</span><strong>{resources.experiment_budget} · 任务 {resources.task_budget}</strong></div>
            <div className="kv"><span>GPU 预算</span><strong>{resources.gpu_budget_mib} MiB</strong></div>
          </div>
        </Card>
      </div>

      <Card title="评估指标" subtitle="研究开始后该配置只读；研究 Agent 无法访问写入接口。">
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>指标</th><th>角色</th><th>方向</th><th>权重</th><th>值域</th><th>最小改进</th><th>硬约束</th><th>统计方法</th></tr></thead>
            <tbody>
              {(protocol.research.evaluation.metrics || []).map((m: any, i: number) => (
                <tr key={i}>
                  <td className="strong">{m.name}<div className="muted tiny">{m.description}</div></td>
                  <td><Pill tone={m.role === "primary" ? "info" : "muted"}>{m.role}</Pill></td>
                  <td>{m.direction}</td>
                  <td className="mono">{m.weight}</td>
                  <td className="mono">{String(m.range?.[0])}..{String(m.range?.[1])}</td>
                  <td className="mono">{m.minimum_improvement} {m.improvement_type}</td>
                  <td>{m.hard_constraint ? `${m.constraint?.op || ""} ${m.constraint?.value ?? ""}` : "—"}</td>
                  <td className="mono">{m.statistical_method}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title="Preflight Check" subtitle="最近一次真实预检；失败项会阻止正式启动。"
        action={frozen ? <Button size="sm" icon="refresh" loading={busy} onClick={runPreflight}>重新运行</Button> : null}>
        {checks.length ? (
          <>
            <div className="preflight-summary">
              <Pill tone={preflight.passed ? "ok" : "bad"}>{preflight.passed ? "通过" : "未通过"}</Pill>
              <span className="muted small">{preflight.generated_at ? fmt.time(preflight.generated_at) : ""}</span>
              <span className="muted small">· {preflight.summary?.pass || 0} 通过 / {preflight.summary?.warn || 0} 警告 / {preflight.summary?.fail || 0} 失败</span>
            </div>
            <div className="check-list">
              {checks.map((c) => (
                <div key={c.id} className={`check-row status-${c.status}`}>
                  <span className={`check-icon ${c.status}`}><Icon name={c.status === "pass" ? "check" : c.status === "fail" ? "x" : "alert"} size={14} /></span>
                  <div className="check-body">
                    <div className="row between wrap gap"><strong>{c.label}</strong><Pill tone={CHECK_TONE[c.status] || "muted"}>{c.status}</Pill></div>
                    <p>{c.detail}</p>
                  </div>
                </div>
              ))}
            </div>
          </>
        ) : <Empty title="尚未运行预检" hint="协议冻结后将执行数据、基线、评估器、GPU、预算与权限检查。" icon="shield" />}
      </Card>

      <Card title="研究工件" subtitle={`${docs.length} 个最新版本；结构化文档保存后会同步回研究协议。`}>
        {docs.length ? <div className="doc-grid">{docs.map((doc) => <DocumentCard key={doc.doc_type} pid={p.id} doc={doc} frozen={frozen} onRefresh={onRefresh} />)}</div> : <Empty title="尚未生成工件" hint="冻结协议并完成研究准备后会生成 9 类工件。" icon="file" />}
      </Card>
    </div>
  );
}

export function ExperimentModal({ id, onClose }: { id: string; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [reproducing, setReproducing] = useState(false);
  const q = useQuery({ queryKey: ["experiment", id], queryFn: () => api<any>(`/api/experiments/${id}`) });
  const run = async () => {
    setReproducing(true);
    try {
      const res = await post<any>(`/api/experiments/${id}/reproduce`);
      toast.push(res.match ? "Reproduced: metrics match" : `Reproduced score ${res.reproduced_score}`, res.match ? "ok" : "bad");
      qc.invalidateQueries();
    } catch (e) { toast.push(e instanceof Error ? e.message : "reproduce failed", "bad"); }
    finally { setReproducing(false); }
  };
  return (
    <Modal open onClose={onClose} title="实验详情" wide
      footer={<><Button variant="ghost" onClick={onClose}>关闭</Button>
        <Button icon="refresh" loading={reproducing} onClick={run}>复现</Button></>}>
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : (() => {
        const d = q.data;
        const e = d.experiment;
        const r = d.results?.[0];
        return (
          <div className="stack">
            <div className="row between wrap">
              <div><div className="eyebrow">{e.id}</div><h3>{experimentName(e.name)}</h3></div>
              <DecisionPill decision={d.decisions?.[0]?.decision} />
            </div>
            <div className="metric-grid compact">
              <Metric label="基线" value={fmt.score(r?.baseline_score)} />
              <Metric label="候选" value={fmt.score(r?.candidate_score)} tone="teal" />
              <Metric label="Δ" value={r ? `${r.improvement > 0 ? "+" : ""}${fmt.score(r.improvement)}` : "—"} />
              <Metric label="改进概率" value={fmt.score(r?.statistical_confidence, 2)} />
            </div>
            {d.decisions?.[0]?.reason && <div className="notice"><Icon name="spark" size={14} /><div>{d.decisions[0].reason}</div></div>}
            <div>
              <h4 className="section-title">配置差异</h4>
              {d.diff?.length ? (
                <div className="table-wrap"><table className="table"><thead><tr><th>路径</th><th>对照</th><th>处理</th></tr></thead>
                  <tbody>{d.diff.map((c: any) => <tr key={c.path}><td className="mono small">{c.path}</td><td className="mono small">{JSON.stringify(c.control)}</td><td className="mono small accent">{JSON.stringify(c.treatment)}</td></tr>)}</tbody></table></div>
              ) : <div className="muted small">没有配置差异。</div>}
            </div>
            <div className="grid two">
              <div><h4 className="section-title">运行元数据</h4>
                <div className="kv-list">
                  {d.runs?.map((run: any) => (
                    <React.Fragment key={run.id}>
                      <div className="kv"><span>运行</span><strong className="mono small">{run.id}</strong></div>
                      <div className="kv"><span>状态</span><span>{stateLabel(run.state)}</span></div>
                      <div className="kv"><span>提交</span><strong className="mono small">{run.commit_ref || "—"}</strong></div>
                      <div className="kv"><span>耗时</span><span>{fmt.duration(run.duration_s)}</span></div>
                      <div className="kv"><span>退出码</span><span>{run.exit_code ?? "—"}</span></div>
                    </React.Fragment>
                  ))}
                </div>
              </div>
              <div><h4 className="section-title">证据</h4>
                <div className="artifact-chips">
                  {d.artifacts?.map((a: any) => <a key={a.id} className="artifact-chip" href={`/api/artifacts/${a.id}/download`}><Icon name="download" size={13} /> {a.kind} · {a.id}</a>)}
                  {!d.artifacts?.length && <span className="muted small">没有工件。</span>}
                </div>
                <h4 className="section-title mt16">控制项</h4>
                <div className="kv-list">
                  <div className="kv"><span>评估有效</span><span>{r?.evaluation_valid ? "是" : "否"}</span></div>
                  <div className="kv"><span>约束</span><span>{r?.constraints_satisfied ? "满足" : "失败"}</span></div>
                  <div className="kv"><span>限制</span><span className="small">{(r?.limitations || []).join("; ") || "—"}</span></div>
                </div>
              </div>
            </div>
            <div><h4 className="section-title">候选配置</h4><JsonBlock value={e.treatment} /></div>
          </div>
        );
      })()}
    </Modal>
  );
}

function BudgetModal({ p, onClose, onDone }: { p: ProjectDetail; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [form, setForm] = useState({
    max_experiments: p.budget_status.limits.max_experiments,
    max_agent_tasks: p.budget_status.limits.max_agent_tasks,
    max_runtime_hours: p.budget_status.limits.max_runtime_hours,
    max_additional_paid_cost: p.budget_status.limits.max_additional_paid_cost,
  });
  const [error, setError] = useState<unknown>(null);
  const submit = async () => {
    try {
      const res = await post<any>(`/api/projects/${p.id}/budget`, form);
      if (res.pending_approval) toast.push("Budget increase submitted for approval", "info");
      else toast.push("Budget updated", "ok");
      onDone();
    } catch (e) { setError(e); }
  };
  return (
    <Modal open onClose={onClose} title="调整预算"
      footer={<><Button variant="ghost" onClick={onClose}>取消</Button><Button variant="primary" icon="check" onClick={submit}>提交</Button></>}>
      <div className="form grid-form">
        <label>最大实验数<input type="number" min={0} value={form.max_experiments} onChange={(e) => setForm({ ...form, max_experiments: Number(e.target.value) })} /></label>
        <label>最大智能体任务数<input type="number" min={0} value={form.max_agent_tasks} onChange={(e) => setForm({ ...form, max_agent_tasks: Number(e.target.value) })} /></label>
        <label>最长运行时间（小时）<input type="number" min={0} step={0.5} value={form.max_runtime_hours} onChange={(e) => setForm({ ...form, max_runtime_hours: Number(e.target.value) })} /></label>
        <label>最大额外付费成本（$）<input type="number" min={0} value={form.max_additional_paid_cost} onChange={(e) => setForm({ ...form, max_additional_paid_cost: Number(e.target.value) })} /></label>
      </div>
      <div className="notice"><Icon name="shield" size={15} /><div>项目运行期间提高预算需要管理员审批，并会写入审计日志。</div></div>
      {error ? <ErrorBox error={error} /> : null}
    </Modal>
  );
}







