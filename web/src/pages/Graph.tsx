import React, { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import { Card, Empty, ErrorBox, Pill, Spinner, StatePill } from "../components/ui";
import { GraphView, focusGraph } from "../components/GraphView";
import { ExperimentModal } from "./ProjectDetail";

export function GraphPage() {
  const [params, setParams] = useSearchParams();
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api<any>("/api/projects") });
  const selected = params.get("project") || projects.data?.projects?.[0]?.id || "";
  const project = projects.data?.projects?.find((p: any) => p.id === selected);
  const graph = useQuery({ queryKey: ["graph", selected], queryFn: () => api<any>(`/api/projects/${selected}/graph`), enabled: Boolean(selected) });
  const [exp, setExp] = useState<string | null>(null);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">研究图谱</div>
          <h1>证据图谱</h1>
          <p className="lede">目标、假设、实验与发现构成可交互的有向图。连线表示派生、检验与支持关系。</p>
        </div>
        <div className="row gap">
          <select value={selected} onChange={(e) => setParams({ project: e.target.value })}>
            {projects.data?.projects?.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          {project && <StatePill state={project.state} />}
        </div>
      </div>
      <Card title={project?.name || "请选择项目"} subtitle="点击实验节点可查看差异与证据"
        action={<Pill tone="info">{graph.data?.nodes?.length || 0} 个节点 · {graph.data?.edges?.length || 0} 条连线</Pill>}>
        {graph.isLoading ? <Spinner label="正在构建图谱" /> : graph.error ? <ErrorBox error={graph.error} /> :
          graph.data?.nodes?.length ? <GraphView {...focusGraph(graph.data.nodes, graph.data.edges, 8)} height={700}
            onSelect={(id, kind) => { if (kind === "experiment") setExp(id); }} /> :
          <Empty title="图谱为空" hint="启动项目后会生成假设与实验节点。" icon="graph" />}
      </Card>
      <div className="graph-legend">
        <span><i className="legend-dot" style={{ background: "var(--violet)" }} /> 目标</span>
        <span><i className="legend-dot" style={{ background: "var(--blue)" }} /> 假设</span>
        <span><i className="legend-dot" style={{ background: "var(--accent)" }} /> 实验</span>
        <span><i className="legend-dot" style={{ background: "var(--amber)" }} /> 发现</span>
      </div>
      {exp && <ExperimentModal id={exp} onClose={() => setExp(null)} />}
    </div>
  );
}

