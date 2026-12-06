import React, { useMemo } from "react";
import { useNavigate, useOutletContext } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, fmt, post, stateTone } from "../api";
import { experimentName, findingStatusLabel, phaseLabel, stateLabel } from "../i18n";
import type { Overview, ProjectSummary } from "../types";
import { Icon } from "../components/Icon";
import { Button, Card, DecisionPill, Empty, ErrorBox, Metric, Pill, ProgressBar, Spinner, StatePill, useToast } from "../components/ui";
import { Chart, Gauge, Spark, usePalette } from "../components/Charts";

export function OverviewPage() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();
  const { openPanel } = useOutletContext<{ openPanel: (tab: string) => void }>();
  const p = usePalette();
  const q = useQuery({ queryKey: ["overview"], queryFn: () => api<Overview>("/api/overview"), refetchInterval: 12000 });
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api<any>("/api/projects") });

  const active = q.data?.projects.active || null;
  const experiments = useMemo(() => [...(q.data?.series.experiments || [])].sort((a, b) => a.ts.localeCompare(b.ts)), [q.data]);
  const bestSeries = q.data?.series.best || [];
  const baseline = active?.baseline_score ?? null;

  const action = useMutation({
    mutationFn: ({ id, act }: { id: string; act: string }) => post(`/api/projects/${id}/actions/${act}`),
    onSuccess: () => { toast.push("Control action accepted", "ok"); qc.invalidateQueries(); },
    onError: (e) => toast.push(e instanceof Error ? e.message : "action failed", "bad"),
  });

  const controlButton = (() => {
    const pj = q.data?.summaries?.find((s) => s.id === active?.id) || active;
    if (!pj) return null;
    if (pj.state === "READY" || pj.state === "DRAFT") return <Button variant="primary" icon="play" onClick={() => action.mutate({ id: pj.id, act: "start" })}>开始研究</Button>;
    if (pj.state === "RUNNING" || pj.state === "BASELINING" || pj.state === "PLANNING" || pj.state === "EXECUTING") return <Button variant="subtle" icon="pause" onClick={() => action.mutate({ id: pj.id, act: "pause" })}>暂停</Button>;
    if (pj.state === "PAUSED") return <Button variant="primary" icon="play" onClick={() => action.mutate({ id: pj.id, act: "resume" })}>继续</Button>;
    return <Button variant="subtle" icon="file" onClick={() => navigate(`/projects/${pj.id}`)}>打开工作区</Button>;
  })();

  const pipeline = ["BASELINING", "PLANNING", "EXECUTING", "EVALUATING", "VERIFYING", "DECIDING", "RECORDING"];
  const currentIdx = active ? pipeline.indexOf(active.state) : -1;

  const chartOption = useMemo(() => ({
    backgroundColor: "transparent",
    grid: { left: 44, right: 18, top: 30, bottom: 34 },
    tooltip: { trigger: "axis", backgroundColor: p.panel, borderColor: p.grid, textStyle: { color: p.textStrong, fontSize: 11 } },
    legend: { right: 6, top: 0, textStyle: { color: p.text, fontSize: 10 }, itemWidth: 10, itemHeight: 2 },
    xAxis: {
      type: "category",
      data: experiments.map((e, i) => `#${i + 1}`),
      axisLine: { lineStyle: { color: p.axis } },
      axisLabel: { color: p.text, fontSize: 9, hideOverlap: true },
      axisTick: { show: false },
    },
    yAxis: {
      type: "value", scale: true, min: baseline ? Math.floor((Math.min(baseline, ...experiments.map((e) => e.candidate_score || 1)) - 0.05) * 10) / 10 : undefined,
      splitLine: { lineStyle: { color: p.grid } },
      axisLabel: { color: p.text, fontSize: 9 },
    },
    series: [
      {
        name: "候选 macro-F1", type: "line", data: experiments.map((e) => e.candidate_score),
        symbol: "circle", symbolSize: 5, lineStyle: { color: p.blue, width: 1.4 }, itemStyle: { color: p.blue },
        areaStyle: { color: p.blue, opacity: 0.05 },
      },
      {
        name: "历史最优", type: "line", step: "end", data: bestSeries.map((e) => e.best),
        symbol: "none", lineStyle: { color: p.teal, width: 2 }, itemStyle: { color: p.teal },
      },
      ...(baseline !== null ? [{
        name: "基线", type: "line" as const, data: experiments.map(() => baseline), symbol: "none",
        lineStyle: { color: p.amber, width: 1, type: "dashed" as const }, itemStyle: { color: p.amber },
      }] : []),
    ],
  }), [experiments, bestSeries, baseline, p]);

  if (q.isLoading) return <div className="page"><Spinner label="正在加载控制台" /></div>;
  if (q.error) return <div className="page"><ErrorBox error={q.error} /></div>;
  const data = q.data!;
  const gpu = data.resources.gpu;
  const best = active?.best_score;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">研究控制台</div>
          <h1>{active ? active.name : "暂无研究项目"}</h1>
          <p className="lede">
            {active?.goal || "创建项目以定义研究目标、受保护评估器与预算。"}
          </p>
          <div className="row gap wrap mt12">
            {active && <StatePill state={active.state} />}
            {active && <Pill tone="muted"><Icon name="projects" size={12} /> {phaseLabel(active.phase)}</Pill>}
            {data.projects.active && <span className="muted small">更新于 {fmt.ago(active?.last_event_at)}</span>}
          </div>
        </div>
        <div className="row gap wrap">
          {controlButton}
          <Button variant="subtle" icon="activity" onClick={() => openPanel("activity")}>实时动态</Button>
        </div>
      </div>

      <div className="metric-grid">
        <Metric label="项目" value={data.projects.total} sub={`${Object.entries(data.projects.states).map(([k, v]) => `${v} 个 ${stateLabel(k)}`).slice(0, 3).join(" · ") || "无"}`} icon="projects" />
        <Metric label="实验" value={data.experiments.total} sub={`${data.experiments.accepted} 个接受 · ${Math.max(0, data.experiments.total - data.experiments.accepted)} 个拒绝`} icon="experiments" />
        <Metric label="最佳开发集" value={fmt.score(best)} tone="teal" sub={baseline !== null ? `基线 ${fmt.score(baseline)} · Δ ${fmt.score((best || 0) - baseline)}` : "等待基线测量"} icon="zap" />
        <Metric label="留出验证" value={active?.holdout_verified ? fmt.score(active.verified_score) : "—"} tone={active?.holdout_verified ? "teal" : ""} sub={active?.holdout_verified ? "冻结后已验证一次" : "尚未执行"} icon="shield" />
        <Metric label="待处理任务" value={data.tasks.open} sub={`${data.usage.calls} 条用量记录 · ${data.usage.observed ? "已观测 Token" : "Token 未知"}`} icon="agents" />
        <Metric label="GPU" value={gpu?.available ? `${Math.round(gpu.mem_used_mib || 0)} MiB` : "不可用"} sub={gpu?.available ? `${gpu.util_pct}% 利用率 · CPU ${fmt.pct(data.resources.cpu_pct, 0)}` : "GPU 遥测不可用"} icon="gpu" />
      </div>

      <div className="grid two-one">
        <Card title="优化轨迹" subtitle="每个点都是开发集上的真实测量 · 受保护评估器"
          action={<Pill tone="info">真实数据</Pill>}>
          {experiments.length ? <Chart option={chartOption} height={300} /> : (
            <Empty title="还没有实验" hint="启动确定性 Demo 后即可生成真实测量点。" icon="experiments" />
          )}
          <div className="chart-foot">
            <span><i className="legend-dot" style={{ background: "var(--blue)" }} /> 候选方案</span>
            <span><i className="legend-dot" style={{ background: "var(--accent)" }} /> 历史最优</span>
            <span><i className="legend-dot" style={{ background: "var(--amber)" }} /> 基线</span>
          </div>
        </Card>

        <Card title="算力与 Harness" subtitle="实测数据，非估算">
          <div className="compute-row">
            <Gauge value={gpu?.available ? gpu.mem_used_mib : null} max={gpu?.available ? gpu.mem_total_mib : 100}
              label="显存 MiB" sub={gpu?.available ? `${gpu.temp_c}°C · ${Math.round(gpu.power_w || 0)}W` : "遥测不可用"} />
            <div className="compute-side">
              <div className="kv"><span>GPU 利用率</span><strong>{gpu?.available ? `${gpu.util_pct}%` : "—"}</strong></div>
              <div className="kv"><span>CPU</span><strong>{fmt.pct(data.resources.cpu_pct, 0)}</strong></div>
              <div className="kv"><span>内存</span><strong>{fmt.pct(data.resources.ram_pct, 0)}</strong></div>
              <div className="kv"><span>磁盘可用</span><strong>{fmt.num(data.resources.disk_free_gb)} GB</strong></div>
            </div>
          </div>
          <div className="harness-mini">
            {data.harness.map((h) => (
              <div key={h.provider} className="harness-mini-row">
                <span className={`dot ${h.process_running ? "ok" : "muted"}`} />
                <div className="harness-mini-name">{h.display_name}<span>v{h.version || "?"}</span></div>
                <Pill tone={h.process_running ? "ok" : "muted"}>{h.process_running ? "运行中" : "离线"}</Pill>
              </div>
            ))}
            <button className="link-btn" onClick={() => navigate("/agents")}>打开智能体中心 <Icon name="chevron" size={12} /></button>
          </div>
        </Card>
      </div>

      <div className="grid two-one">
        <Card title="实验明细" subtitle="全实验室最近的实测实验"
          action={<Button size="sm" variant="ghost" onClick={() => navigate("/experiments")}>查看全部</Button>} flush>
          {experiments.length ? (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>实验</th><th>基线</th><th>候选</th><th>Δ</th><th>p</th><th>决策</th><th>时间</th></tr></thead>
                <tbody>
                  {[...experiments].reverse().slice(0, 8).map((e) => (
                    <tr key={e.ts + e.name} className="clickable" onClick={() => e.project_id && navigate(`/projects/${e.project_id}?tab=experiments`)}>
                      <td><span className="mono small">{experimentName(e.name).slice(0, 42)}</span></td>
                      <td className="mono">{fmt.score(e.baseline_score)}</td>
                      <td className="mono strong">{fmt.score(e.candidate_score)}</td>
                      <td className={`mono ${e.improvement > 0 ? "pos" : "neg"}`}>{e.improvement > 0 ? "+" : ""}{fmt.score(e.improvement)}</td>
                      <td className="mono muted">{fmt.score(e.statistical_confidence, 2)}</td>
                      <td><DecisionPill decision={e.decision} /></td>
                      <td className="muted small">{fmt.ago(e.ts)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <div className="pad"><Empty title="暂无实验记录" hint="实验会带着真实指标和决策出现在这里。" icon="experiments" /></div>}
        </Card>

        <Card title="最新发现" subtitle="带证据引用与状态"
          action={<Button size="sm" variant="ghost" onClick={() => navigate("/memory")}>记忆库</Button>}>
          {data.findings.length ? (
            <div className="finding-list">
              {data.findings.map((f) => (
                <div key={f.id} className="finding-item">
                  <div className="finding-head">
                    <Pill tone={f.status === "verified" ? "ok" : f.status === "refuted" ? "bad" : "warn"}>{findingStatusLabel(f.status)}</Pill>
                    <span className="muted small">{f.project_name}</span>
                  </div>
                  <div className="finding-title">{experimentName(f.title)}</div>
                  <div className="finding-text">{f.statement}</div>
                </div>
              ))}
            </div>
          ) : <Empty title="还没有发现" hint="被接受的假设和已验证的留出结果会记录在这里。" icon="spark" />}
        </Card>
      </div>

      <Card title="研究流水线" subtitle="状态迁移持久化并经过校验，不靠聊天声称进度">
        <div className="pipeline">
          {pipeline.map((s, i) => (
            <div key={s} className={`pipeline-step ${i === currentIdx ? "active" : i < currentIdx ? "done" : ""}`}>
              <span className="pipeline-idx">{String(i + 1).padStart(2, "0")}</span>
              <span>{stateLabel(s)}</span>
            </div>
          ))}
          <div className="pipeline-state">
            <span className="muted small">当前</span>
            <StatePill state={active?.state || "READY"} />
          </div>
        </div>
      </Card>

      {projects.data?.projects?.length > 1 && (
        <Card title="项目组合" subtitle="每个分支保留自己的预算、假设与证据">
          <div className="project-mini-grid">
            {projects.data.projects.map((pj: ProjectSummary) => (
              <button key={pj.id} className="project-mini" onClick={() => navigate(`/projects/${pj.id}`)}>
                <div className="row between">
                  <StatePill state={pj.state} />
                  <Icon name="chevron" size={14} />
                </div>
                <div className="project-mini-name">{pj.name}</div>
                <div className="project-mini-metrics">
                  <span>最佳 <b className="mono">{fmt.score(pj.best_score)}</b></span>
                  <span>{pj.counts.experiments} exp</span>
                </div>
                <ProgressBar value={pj.best_score || 0} max={1} />
              </button>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}






