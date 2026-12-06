import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, fmt, post } from "../api";
import type { ProjectSummary } from "../types";
import { Icon } from "../components/Icon";
import { Button, Card, Empty, ErrorBox, Modal, Pill, ProgressBar, Spinner, StatePill, useToast } from "../components/ui";

export function ProjectsPage() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({
    name: "新建研究项目",
    description: "",
    objective: "Improve the primary metric under a fixed evaluation protocol.",
    primary_metric: "macro_f1",
    minimum_improvement: 0.01,
    max_experiments: 12,
    max_runtime_hours: 1,
    demo: "rule_router",
  });
  const [error, setError] = useState<unknown>(null);
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api<any>("/api/projects?include_archived=0") });

  const create = useMutation({
    mutationFn: () => post<any>("/api/projects", {
      name: form.name,
      description: form.description,
      goal: {
        objective: form.objective,
        non_goals: ["No unverified external model calls"],
        primary_metric: form.primary_metric,
        success_criteria: `dev ${form.primary_metric} improvement ≥ ${form.minimum_improvement} with stable bootstrap direction`,
        allowed_changes: ["rule weights", "class bias", "tie-break"],
        data_sources: ["deterministic synthetic dataset v1"],
        stop_conditions: ["budget exhausted", "no improvement window", "user stop"],
      },
      config: {
        demo: form.demo,
        evaluation: {
          profile: "fixed_rule_router_evaluator_v1",
          primary_metric: form.primary_metric,
          direction: "maximize",
          minimum_improvement: form.minimum_improvement,
          protect_evaluator: true,
          protect_holdout: true,
          constraints: { max_latency_ms: 5.0 },
        },
        strategy: { name: "coordinate_search", exploration_ratio: 0.3 },
      },
      budget: {
        max_experiments: form.max_experiments,
        max_agent_tasks: 0,
        max_runtime_hours: form.max_runtime_hours,
        max_tokens: null,
        max_additional_paid_cost: 0,
      },
      routing: { mode: "programmatic", providers: [] },
    }),
    onSuccess: (res) => {
      toast.push("项目已创建", "ok");
      setOpen(false);
      qc.invalidateQueries();
      navigate(`/projects/${res.project.id}`);
    },
    onError: (e) => setError(e),
  });

  if (projects.isLoading) return <div className="page"><Spinner label="正在加载项目" /></div>;
  if (projects.error) return <div className="page"><ErrorBox error={projects.error} /></div>;
  const rows: ProjectSummary[] = projects.data?.projects || [];

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">研究项目集</div>
          <h1>研究项目</h1>
          <p className="lede">每个项目拥有独立目标、受保护评估器、预算、分支与不可篡改的证据链。</p>
        </div>
        <Button variant="primary" icon="plus" onClick={() => { setError(null); setOpen(true); }}>新建项目</Button>
      </div>

      {rows.length ? (
        <div className="project-grid">
          {rows.map((p) => {
            const budgetPct = p.counts?.experiments || 0;
            return (
              <button key={p.id} className="project-card" onClick={() => navigate(`/projects/${p.id}`)}>
                <div className="project-card-top">
                  <StatePill state={p.state} />
                  <span className="muted small">{fmt.ago(p.updated_at)}</span>
                </div>
                <h3>{p.name}</h3>
                <p>{p.description || p.goal}</p>
                <div className="project-stats">
                  <div><span>最佳</span><strong className="mono">{fmt.score(p.best_score)}</strong></div>
                  <div><span>基线</span><strong className="mono">{fmt.score(p.baseline_score)}</strong></div>
                  <div><span>已接受</span><strong className="mono">{p.counts.accepted}/{p.counts.experiments}</strong></div>
                  <div><span>留出验证</span><strong className={p.holdout_verified ? "pos" : "muted"}>{p.holdout_verified ? fmt.score(p.verified_score) : "—"}</strong></div>
                </div>
                <div className="project-progress">
                  <div className="row between small muted"><span>实验预算</span><span>已记录 {budgetPct} 个</span></div>
                  <ProgressBar value={p.counts.experiments} max={Math.max(12, p.counts.experiments)} />
                </div>
                <div className="project-card-foot">
                  <span><Icon name="experiments" size={13} /> {p.counts.experiments} 个实验</span>
                  <span><Icon name="spark" size={13} /> {p.counts.findings} 条发现</span>
                  <span className="row gap"><Icon name="chevron" size={13} /></span>
                </div>
              </button>
            );
          })}
        </div>
      ) : (
        <Card><Empty title="还没有项目" hint="创建一个确定性 CPU Demo，体验完整研究闭环。" icon="projects" /></Card>
      )}

      <Modal open={open} onClose={() => setOpen(false)} title="新建研究项目" wide
        footer={<><Button variant="ghost" onClick={() => setOpen(false)}>取消</Button>
          <Button variant="primary" icon="plus" loading={create.isPending} onClick={() => create.mutate()}>创建项目</Button></>}>
        <div className="form grid-form">
          <label>项目名称<input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
          <label>研究类型
            <select value={form.demo} onChange={(e) => setForm({ ...form, demo: e.target.value })}>
              <option value="rule_router">确定性 CPU · 规则路由（可直接运行）</option>
              <option value="prompt_optimization">Prompt / 工作流优化（需要已验证 Harness）</option>
            </select>
          </label>
          <label className="span2">项目描述<input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="给实验室的简短背景说明" /></label>
          <label className="span2">研究目标<textarea rows={3} value={form.objective} onChange={(e) => setForm({ ...form, objective: e.target.value })} /></label>
          <label>主指标
            <select value={form.primary_metric} onChange={(e) => setForm({ ...form, primary_metric: e.target.value })}>
              <option value="macro_f1">macro_f1（宏平均 F1）</option><option value="accuracy">accuracy（准确率）</option>
              <option value="task_success">task_success</option><option value="win_rate">win_rate</option>
            </select>
          </label>
          <label>最小改进阈值
            <input type="number" step="0.005" min="0" max="1" value={form.minimum_improvement} onChange={(e) => setForm({ ...form, minimum_improvement: Number(e.target.value) })} />
          </label>
          <label>最大实验数<input type="number" min="1" max="200" value={form.max_experiments} onChange={(e) => setForm({ ...form, max_experiments: Number(e.target.value) })} /></label>
          <label>最长运行时间（小时）<input type="number" min="0.1" max="720" step="0.5" value={form.max_runtime_hours} onChange={(e) => setForm({ ...form, max_runtime_hours: Number(e.target.value) })} /></label>
        </div>
        {form.demo !== "rule_router" && (
          <div className="notice warn"><Icon name="alert" size={16} />
            <div>Prompt / 工作流项目需要先完成已验证的 Harness 往返。项目会以草稿状态创建，不会编造模型结果。</div>
          </div>
        )}
        <div className="notice"><Icon name="shield" size={16} />
          <div>评估器与留出集默认受保护。预算提高、评估协议修改与权限扩大都需要显式审批。</div>
        </div>
        {error ? <ErrorBox error={error} /> : null}
      </Modal>
    </div>
  );
}




