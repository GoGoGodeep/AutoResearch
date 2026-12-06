import React, { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, fmt } from "../api";
import { experimentName } from "../i18n";
import { Button, Card, DecisionPill, Empty, ErrorBox, Pill, Spinner } from "../components/ui";
import { ExperimentModal } from "./ProjectDetail";

export function ExperimentsPage() {
  const q = useQuery({ queryKey: ["all-experiments"], queryFn: () => api<any>("/api/experiments?limit=300") });
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api<any>("/api/projects") });
  const [search, setSearch] = useState("");
  const [decision, setDecision] = useState("all");
  const [project, setProject] = useState("all");
  const [selected, setSelected] = useState<string | null>(null);
  const navigate = useNavigate();

  const rows = useMemo(() => {
    let list = q.data?.experiments || [];
    if (search) list = list.filter((e: any) => `${e.name} ${e.id} ${e.project_name || ""}`.toLowerCase().includes(search.toLowerCase()));
    if (decision !== "all") list = list.filter((e: any) => e.decision === decision);
    if (project !== "all") list = list.filter((e: any) => e.project_id === project);
    return list;
  }, [q.data, search, decision, project]);

  if (q.isLoading) return <div className="page"><Spinner label="正在加载实验记录" /></div>;
  if (q.error) return <div className="page"><ErrorBox error={q.error} /></div>;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">实验记录</div>
          <h1>实验记录</h1>
          <p className="lede">每个候选都由受保护评估器实测。被拒绝的工作也会保留，不会被隐藏。</p>
        </div>
      </div>

      <Card flush>
        <div className="toolbar">
          <input className="search" placeholder="搜索实验…" value={search} onChange={(e) => setSearch(e.target.value)} />
          <select value={project} onChange={(e) => setProject(e.target.value)}>
            <option value="all">全部项目</option>
            {projects.data?.projects?.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <select value={decision} onChange={(e) => setDecision(e.target.value)}>
            <option value="all">全部决策</option>
            <option value="accept_provisional">临时接受</option>
            <option value="reject">拒绝</option>
            <option value="investigate">继续调查</option>
            <option value="retry">重试</option>
          </select>
          <span className="toolbar-count">{rows.length} 条记录</span>
        </div>
        {rows.length ? (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>ID</th><th>项目</th><th>名称</th><th>基线</th><th>候选</th><th>Δ</th><th>p 值</th><th>决策</th><th>提交</th><th>时间</th></tr></thead>
              <tbody>
                {rows.map((e: any) => (
                  <tr key={e.id} className="clickable" onClick={() => setSelected(e.id)}>
                    <td className="mono small">{e.id.replace("exp_", "")}</td>
                    <td><button className="link-btn" onClick={(ev) => { ev.stopPropagation(); navigate(`/projects/${e.project_id}`); }}>{e.project_name}</button></td>
                    <td className="truncate" style={{ maxWidth: 320 }}>{experimentName(e.name)}</td>
                    <td className="mono">{fmt.score(e.baseline_score)}</td>
                    <td className="mono strong">{fmt.score(e.candidate_score)}</td>
                    <td className={`mono ${(e.improvement || 0) > 0 ? "pos" : "neg"}`}>{e.improvement != null ? `${e.improvement > 0 ? "+" : ""}${fmt.score(e.improvement)}` : "—"}</td>
                    <td className="mono muted">{fmt.score(e.statistical_confidence, 2)}</td>
                    <td><DecisionPill decision={e.decision} /></td>
                    <td className="mono small muted">{(e.commit_ref || "").slice(0, 8) || "—"}</td>
                    <td className="muted small">{fmt.ago(e.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <div className="pad"><Empty title="没有符合条件的实验" hint="调整筛选条件，或启动一个研究项目。" icon="experiments" /></div>}
      </Card>
      {selected && <ExperimentModal id={selected} onClose={() => setSelected(null)} />}
    </div>
  );
}
