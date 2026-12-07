import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, del, fmt, post } from "../api";
import type { ProjectSummary } from "../types";
import { Icon } from "../components/Icon";
import { Button, Card, Empty, ErrorBox, Pill, ProgressBar, Spinner, StatePill } from "../components/ui";

const TYPE_LABEL: Record<string, string> = {
  algorithm_optimization: "算法优化",
  prompt_agent_optimization: "Prompt / Agent",
  exploratory_research: "探索性研究",
  paper_reproduction: "论文复现",
  model_optimization: "模型优化",
  custom: "自定义研究",
};

export function ProjectsPage() {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [showArchived, setShowArchived] = useState(false);
  const projects = useQuery({
    queryKey: ["projects", showArchived],
    queryFn: () => api<any>(`/api/projects?include_archived=${showArchived ? 1 : 0}`),
  });

  if (projects.isLoading) return <div className="page"><Spinner label="正在加载项目" /></div>;
  if (projects.error) return <div className="page"><ErrorBox error={projects.error} /></div>;
  const rows: ProjectSummary[] = projects.data?.projects || [];

  const removeProject = async (p: ProjectSummary) => {
    if (!window.confirm(`删除研究项目「${p.name}」？\n\n项目将移入回收站，实验、证据和文档不会被永久删除，可随时恢复。`)) return;
    try {
      await del(`/api/projects/${p.id}`);
      await qc.invalidateQueries({ queryKey: ["projects"] });
      await qc.invalidateQueries({ queryKey: ["overview"] });
    } catch (e) {
      window.alert(e instanceof Error ? e.message : String(e));
    }
  };

  const restoreProject = async (p: ProjectSummary) => {
    try {
      await post(`/api/projects/${p.id}/restore`);
      await qc.invalidateQueries({ queryKey: ["projects"] });
      await qc.invalidateQueries({ queryKey: ["overview"] });
    } catch (e) {
      window.alert(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">{showArchived ? "回收站" : "研究项目集"}</div>
          <h1>{showArchived ? "已删除项目" : "研究项目"}</h1>
          <p className="lede">
            {showArchived
              ? "删除的项目与全部证据仍保留在数据库中；恢复后会重新出现在研究项目列表。"
              : "从研究问题出发构建协议、资源与评估，冻结后进入受保护的研究闭环。所有项目拥有独立预算、分支与不可篡改的证据链。"}
          </p>
        </div>
        <div className="row gap wrap">
          <Button variant="ghost" icon={showArchived ? "arrow-left" : "trash"}
            onClick={() => setShowArchived((v) => !v)}>
            {showArchived ? "返回项目" : "回收站"}
          </Button>
          {!showArchived && <Button variant="primary" icon="spark" onClick={() => navigate("/quickstart")}>一键研究</Button>}
          {!showArchived && <Button variant="ghost" icon="plus" onClick={() => navigate("/projects/new")}>新建研究项目</Button>}
          {!showArchived && <Button variant="ghost" icon="download" onClick={() => navigate("/projects/new")}>高级导入</Button>}
        </div>
      </div>

      {rows.length ? (
        <div className="project-grid">
          {rows.map((p) => {
            const builder = p.creation_mode && p.creation_mode !== "legacy";
            return (
              <div key={p.id} className={`project-card ${p.archived ? "is-archived" : ""}`} role="button" tabIndex={0}
                onClick={() => navigate(`/projects/${p.id}`)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    navigate(`/projects/${p.id}`);
                  }
                }}>
                <div className="project-card-top">
                  <div className="row gap wrap">
                    <StatePill state={p.state} />
                    <span className="muted small">{fmt.ago(p.updated_at)}</span>
                  </div>
                  {p.archived ? (
                    <Pill tone="warn">已删除</Pill>
                  ) : (
                    <button className="icon-btn project-delete" title="删除项目" aria-label="删除项目"
                      onClick={(e) => { e.stopPropagation(); void removeProject(p); }}>
                      <Icon name="trash" size={15} />
                    </button>
                  )}
                </div>
                <h3>{p.name}</h3>
                <p>{p.description || p.goal}</p>
                <div className="row gap wrap project-tags">
                  {builder && <Pill tone="info">{TYPE_LABEL[p.research_type || ""] || p.research_type}</Pill>}
                  {builder && p.primary_metric && <Pill tone="muted">{p.primary_metric}</Pill>}
                  {builder && <Pill tone={p.protocol_frozen ? "ok" : "warn"}>{p.protocol_frozen ? `协议 v${p.protocol_version} 已冻结` : "协议草案"}</Pill>}
                  {builder && <Pill tone={p.preflight_passed ? "ok" : "muted"}>{p.preflight_passed ? "预检通过" : "未预检"}</Pill>}
                </div>
                <div className="project-stats">
                  <div><span>最佳</span><strong className="mono">{fmt.score(p.best_score)}</strong></div>
                  <div><span>基线</span><strong className="mono">{fmt.score(p.baseline_score)}</strong></div>
                  <div><span>已接受</span><strong className="mono">{p.counts.accepted}/{p.counts.experiments}</strong></div>
                  <div><span>留出验证</span><strong className={p.holdout_verified ? "pos" : "muted"}>{p.holdout_verified ? fmt.score(p.verified_score) : "—"}</strong></div>
                </div>
                <div className="project-progress">
                  <div className="row between small muted"><span>实验预算</span><span>已记录 {p.counts.experiments} 个</span></div>
                  <ProgressBar value={p.counts.experiments} max={Math.max(12, p.counts.experiments)} />
                </div>
                <div className="project-card-foot">
                  <span><Icon name="experiments" size={13} /> {p.counts.experiments} 个实验</span>
                  <span><Icon name="spark" size={13} /> {p.counts.findings} 条发现</span>
                  {p.archived ? (
                    <Button size="sm" variant="subtle" icon="refresh" onClick={(e) => { e.stopPropagation(); void restoreProject(p); }}>恢复</Button>
                  ) : (
                    <span className="row gap"><Icon name="chevron" size={13} /></span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <Card>
          <Empty
            title={showArchived ? "回收站为空" : "还没有项目"}
            hint={showArchived ? "删除的项目会先进入回收站，证据不会被永久删除。" : "从自然语言需求、专家配置或已有研究资料开始构建研究协议。"}
            icon={showArchived ? "trash" : "projects"}
          />
        </Card>
      )}
    </div>
  );
}