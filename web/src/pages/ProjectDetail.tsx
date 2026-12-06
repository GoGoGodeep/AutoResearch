import React, { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import DOMPurify from "dompurify";
import { marked } from "marked";
import { api, fmt, post, stateTone } from "../api";
import { experimentName, findingKindLabel, findingStatusLabel, hypothesisStatusLabel, memoryKindLabel, phaseLabel, stateLabel } from "../i18n";
import type { Experiment, Hypothesis, ProjectDetail } from "../types";
import { Icon } from "../components/Icon";
import { Button, Card, CopyButton, DecisionPill, Empty, ErrorBox, Metric, Modal, Pill, ProgressBar, Spinner, StatePill, Tabs, useToast } from "../components/ui";
import { Chart, usePalette } from "../components/Charts";
import { GraphView, focusGraph } from "../components/GraphView";

const ORIGIN_LABELS: Record<string, string> = { programmatic_strategy: "程序化策略", harness: "Harness", human: "人工" };
const MEMORY_KIND_LABELS: Record<string, string> = { semantic: "语义", failure: "失败", episodic: "事件", strategic: "策略" };

const TABS = [
  { key: "overview", label: "总览" },
  { key: "hypotheses", label: "假设" },
  { key: "experiments", label: "实验" },
  { key: "graph", label: "图谱" },
  { key: "memory", label: "记忆" },
  { key: "artifacts", label: "工件" },
  { key: "report", label: "报告" },
  { key: "settings", label: "设置" },
];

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

  const setTab = (t: string) => setParams({ tab: t }, { replace: true });

  const canStart = ["DRAFT", "READY", "BLOCKED"].includes(p.state);
  const canPause = ["BASELINING", "RUNNING", "PLANNING", "EXECUTING", "EVALUATING", "VERIFYING", "DECIDING", "RECORDING", "WAITING_FOR_AGENT"].includes(p.state);
  const canResume = ["PAUSED", "BLOCKED"].includes(p.state);
  const isTerminal = ["COMPLETED", "STOPPED", "FAILED"].includes(p.state);

  const control = (
    <div className="row gap wrap">
      {canStart && <Button variant="primary" icon="play" loading={action.isPending} onClick={() => action.mutate("start")}>开始</Button>}
      {canPause && <Button icon="pause" loading={action.isPending} onClick={() => action.mutate("pause")}>暂停</Button>}
      {canResume && <Button variant="primary" icon="play" loading={action.isPending} onClick={() => action.mutate("resume")}>继续</Button>}
      {!isTerminal && <Button variant="danger" icon="stop" onClick={() => { if (confirm("停止本地派发？外部 Harness 任务可能继续运行。")) action.mutate("stop"); }}>停止</Button>}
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
            <span>指标 <code>{p.goal?.primary_metric || "—"}</code></span>
            <span>创建于 {fmt.time(p.created_at)}</span>
          </div>
        </div>
        <div className="project-head-actions">{control}</div>
      </div>

      <div className="project-scorebar">
        <div><span>基线</span><strong className="mono">{fmt.score(p.baseline?.score)}</strong></div>
        <div><span>最佳开发集</span><strong className="mono accent">{fmt.score(p.best_score)}</strong></div>
        <div><span>相对基线</span><strong className={`mono ${p.best_score && p.baseline?.score ? (p.best_score > p.baseline.score ? "pos" : "neg") : ""}`}>{p.best_score != null && p.baseline?.score != null ? `${p.best_score >= p.baseline.score ? "+" : ""}${fmt.score(p.best_score - p.baseline.score)}` : "—"}</strong></div>
        <div><span>留出验证</span><strong className="mono">{fmt.score(p.final?.holdout?.candidate?.macro_f1)}</strong></div>
        <div><span>实验数</span><strong className="mono">{budget.experiments_used} / {budget.limits.max_experiments}</strong></div>
        <div className="scorebar-progress"><ProgressBar value={budget.experiments_used} max={budget.limits.max_experiments} /></div>
      </div>

      <Tabs tabs={TABS.map((t) => ({
        ...t,
        count: t.key === "hypotheses" ? hyps.length : t.key === "experiments" ? exps.length : t.key === "memory" ? fnd.length : undefined,
      }))} active={tab} onChange={setTab} />

      {tab === "overview" && <OverviewTab p={p} exps={exps} findings={fnd} palette={palette} onExp={setSelectedExp} />}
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
      {tab === "settings" && <SettingsTab p={p} onBudget={() => setBudgetOpen(true)} onArchive={() => {
        if (confirm("Archive this project? It will be hidden from the default portfolio.")) post(`/api/projects/${id}/actions/archive`).then(() => { toast.push("Archived", "ok"); qc.invalidateQueries(); navigate("/projects"); });
      }} />}

      {selectedExp && <ExperimentModal id={selectedExp} onClose={() => setSelectedExp(null)} />}
      {budgetOpen && <BudgetModal p={p} onClose={() => setBudgetOpen(false)} onDone={() => { setBudgetOpen(false); qc.invalidateQueries(); }} />}
    </div>
  );
}

function OverviewTab({ p, exps, findings, palette, onExp }:
  { p: ProjectDetail; exps: Experiment[]; findings: any[]; palette: ReturnType<typeof usePalette>; onExp: (id: string) => void }) {
  const asc = [...exps].sort((a, b) => a.created_at.localeCompare(b.created_at));
  const baseline = p.baseline?.score;
  const best = p.best_score;
  const improves = exps.filter((e) => e.candidate_score != null).map((e) => e.candidate_score!);
  const bestPath: number[] = [];
  let cur = baseline || 0;
  asc.forEach((e) => { if ((e.candidate_score || 0) > cur) cur = e.candidate_score!; bestPath.push(cur); });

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
        <Metric label="提升幅度" value={best != null && baseline != null ? `${best >= baseline ? "+" : ""}${fmt.score(best - baseline)}` : "—"} tone={best != null && baseline != null && best > baseline ? "teal" : ""} sub="macro-F1 绝对提升" icon="activity" />
        <Metric label="留出验证" value={p.final?.holdout?.verified ? fmt.score(p.verified_score) : "—"} sub={p.final?.holdout?.verified ? "冻结后验证一次" : "冻结前不公开"} icon="shield" />
        <Metric label="任务" value={p.counts.open_tasks} sub={`已使用 ${p.budget_status.agent_tasks_used} 个智能体任务`} icon="agents" />
        <Metric label="延迟" value={p.baseline?.latency_ms != null ? `${Number(p.baseline.latency_ms).toFixed(3)}ms` : "—"} sub={(p.config?.evaluation?.constraints?.max_latency_ms || 5) + "ms 硬约束"} icon="clock" />
      </div>

      <div className="grid two-one">
        <Card title="开发集轨迹" subtitle="固定评估器 · 配对自助法 · 每个点均为真实测量">
          {asc.length ? <Chart option={chartOption} height={300} /> : <Empty title="还没有实验" hint="启动项目后会测量基线与首批候选。" icon="experiments" />}
        </Card>
        <Card title="基线分类 F1" subtitle="失败主要集中在哪些类别">
          {perClass.length ? <Chart option={perClassOption} height={300} /> : <Empty title="尚未测量基线" hint="启动项目后会计算受保护的基线。" icon="layers" />}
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

function SettingsTab({ p, onBudget, onArchive }: { p: ProjectDetail; onBudget: () => void; onArchive: () => void }) {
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
            {["COMPLETED", "STOPPED", "FAILED", "BLOCKED"].includes(p.state) && <Button variant="danger" icon="trash" onClick={onArchive}>归档</Button>}</div>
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






