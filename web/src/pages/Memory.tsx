import React from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, fmt } from "../api";
import { capabilityStatusLabel, experimentName, findingKindLabel, findingStatusLabel, memoryKindLabel } from "../i18n";
import { Card, Empty, ErrorBox, Pill, Spinner, StatePill } from "../components/ui";
import { Icon } from "../components/Icon";

const KIND_LABELS: Record<string, string> = { semantic: "语义", failure: "失败", episodic: "事件", strategic: "策略" };

 export function MemoryPage() {
  const [params, setParams] = useSearchParams();
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api<any>("/api/projects") });
  const selected = params.get("project") || projects.data?.projects?.[0]?.id || "";
  const project = projects.data?.projects?.find((p: any) => p.id === selected);
  const findings = useQuery({ queryKey: ["findings", selected], queryFn: () => api<any>(`/api/projects/${selected}/findings`), enabled: Boolean(selected) });
  const memory = useQuery({ queryKey: ["memory", selected], queryFn: () => api<any>(`/api/projects/${selected}/memory`), enabled: Boolean(selected) });
  const overview = useQuery({ queryKey: ["overview"], queryFn: () => api<any>("/api/overview") });

  if (projects.isLoading) return <div className="page"><Spinner label="正在加载知识库" /></div>;
  if (projects.error) return <div className="page"><ErrorBox error={projects.error} /></div>;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">研究记忆</div>
          <h1>发现与文献</h1>
          <p className="lede">事实、假设、失败与策略经验按状态区分，并关联证据。</p>
        </div>
        <div className="row gap">
          <select value={selected} onChange={(e) => setParams({ project: e.target.value })}>
            {projects.data?.projects?.map((p: any) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          {project && <StatePill state={project.state} />}
        </div>
      </div>

      <div className="grid two-one">
        <Card title="研究发现" subtitle="临时结果不会被呈现为已验证事实">
          {findings.isLoading ? <Spinner /> : findings.data?.findings?.length ? (
            <div className="timeline">
              {findings.data.findings.map((f: any) => (
                <div key={f.id} className="timeline-item">
                  <div className={`timeline-dot ${f.status === "verified" ? "ok" : f.status === "refuted" ? "bad" : "warn"}`} />
                  <div className="timeline-body">
                    <div className="row between">
                      <div className="row gap"><Pill tone={f.status === "verified" ? "ok" : f.status === "refuted" ? "bad" : "warn"}>{findingStatusLabel(f.status)}</Pill><span className="muted small">{findingKindLabel(f.kind)}</span></div>
                      <span className="muted small">{fmt.time(f.created_at)}</span>
                    </div>
                    <h3>{experimentName(f.title)}</h3>
                    <p>{f.statement}</p>
                    <div className="row gap wrap small muted">
                      <span className="mono">置信度 {fmt.score(f.confidence, 2)}</span>
                      {(f.evidence_refs || []).map((r: string) => <span key={r} className="mono">ref:{r}</span>)}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : <Empty title="该项目暂无发现" hint="候选被接受或留出集验证通过时，引擎会记录发现。" icon="spark" />}
        </Card>
        <div className="stack">
          <Card title="记忆类型" subtitle="事件 · 语义 · 失败 · 策略 · 工件">
            <div className="memory-types">
              {[
                ["semantic", "有证据支持的结论", (memory.data?.memory || []).filter((m: any) => m.kind === "semantic").length],
                ["failure", "被拒绝 / 失败的尝试", (memory.data?.memory || []).filter((m: any) => m.kind === "failure").length],
                ["episodic", "每轮事件", (memory.data?.memory || []).filter((m: any) => m.kind === "episodic").length],
                ["strategic", "搜索 / 路由经验", (memory.data?.memory || []).filter((m: any) => m.kind === "strategic").length],
              ].map(([k, label, n]: any) => (
                <div key={k} className="kv"><span>{k}</span><strong className="mono">{n} <span className="muted small">{label}</span></strong></div>
              ))}
            </div>
          </Card>
          <Card title="实验室最新发现" subtitle="跨项目">
            {overview.data?.findings?.length ? overview.data.findings.map((f: any) => (
              <div key={f.id} className="finding-item">
                <div className="row between"><Pill tone={f.status === "verified" ? "ok" : "warn"}>{findingStatusLabel(f.status)}</Pill><span className="muted small">{f.project_name}</span></div>
                <div className="finding-title">{experimentName(f.title)}</div>
              </div>
            )) : <Empty title="暂无发现" icon="spark" />}
          </Card>
        </div>
      </div>

      <div className="grid two">
        <Card title="工作记忆" subtitle="语义、失败与策略经验">
          {memory.data?.memory?.length ? memory.data.memory.map((m: any) => (
            <div key={m.id} className="memory-item">
              <div className="row between"><Pill tone={m.kind === "failure" ? "bad" : m.kind === "semantic" ? "ok" : "info"}>{memoryKindLabel(m.kind)}</Pill><span className="muted small">置信度 {fmt.score(m.confidence, 2)}</span></div>
              <div className="memory-title">{m.title}</div>
              <div className="memory-content">{m.content}</div>
            </div>
          )) : <Empty title="记忆为空" hint="运行项目后会积累语义与失败记忆。" icon="memory" />}
        </Card>
        <Card title="文献" subtitle="可信度与验证状态显式标注">
          {memory.data?.literature?.length ? memory.data.literature.map((l: any) => (
            <div key={l.id} className="memory-item">
              <div className="row between"><Pill tone={l.verified ? "ok" : "warn"}>{capabilityStatusLabel(l.credibility)}</Pill><span className="muted small">{l.source_type}</span></div>
              <div className="memory-title">{l.title}</div>
              <div className="small muted">{l.url}</div>
            </div>
          )) : (
            <Empty title="尚未关联文献" hint="在已验证 Harness 能检索并引用来源前，文献研究处于阻塞状态。不会编造引用。" icon="file" />
          )}
        </Card>
      </div>
    </div>
  );
}

