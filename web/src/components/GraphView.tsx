import React, { useMemo } from "react";
import ReactFlow, { Background, Controls, MiniMap, Handle, Position, NodeProps } from "reactflow";
import "reactflow/dist/style.css";
import { usePalette } from "./Charts";
import { decisionLabel, experimentName, stateLabel } from "../i18n";

type GraphNode = { id: string; type: string; label: string; meta?: any };
type GraphEdge = { id: string; source: string; target: string; type: string };

const NODE_TYPE_LABEL: Record<string, string> = { goal: "目标", hypothesis: "假设", experiment: "实验", finding: "发现" };
const EDGE_TYPE_LABEL: Record<string, string> = { derived_from: "派生", tests: "检验", supports: "支持", refutes: "反驳", improves: "改进", depends_on: "依赖", merged_into: "合并" };

const NODE_TONE: Record<string, string> = {
  goal: "goal",
  hypothesis: "hypothesis",
  experiment: "experiment",
  finding: "finding",
};

function ResearchNode({ data }: NodeProps<{ label: string; kind: string; meta: any }>) {
  const tone = NODE_TONE[data.kind] || "muted";
  const meta = data.meta || {};
  return (
    <div className={`rf-node rf-${tone}`}>
      <Handle type="target" position={Position.Left} />
      <div className="rf-kind">{NODE_TYPE_LABEL[data.kind] || data.kind}</div>
      <div className="rf-label">{experimentName(data.label)}</div>
      {meta.decision && <div className={`rf-meta decision-${meta.decision}`}>{decisionLabel(meta.decision)}</div>}
      {!meta.decision && meta.status && <div className="rf-meta">{stateLabel(meta.status)}</div>}
      {typeof meta.score === "number" && <div className="rf-score">{meta.score.toFixed(4)}</div>}
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

const nodeTypes = { research: ResearchNode };

export function focusGraph(nodes: GraphNode[], edges: GraphEdge[], limit = 6) {
  const exps = nodes.filter((n) => n.type === "experiment").slice(-limit);
  if (!exps.length) return { nodes, edges };
  const keep = new Set<string>(exps.map((n) => n.id));
  for (const e of edges) {
    if (keep.has(e.source) || keep.has(e.target)) {
      const src = nodes.find((n) => n.id === e.source);
      const dst = nodes.find((n) => n.id === e.target);
      if (src && (src.type === "hypothesis" || src.type === "goal")) keep.add(src.id);
      if (dst && (dst.type === "finding" || dst.type === "hypothesis")) keep.add(dst.id);
    }
  }
  nodes.forEach((n) => { if (n.type === "goal") keep.add(n.id); });
  return {
    nodes: nodes.filter((n) => keep.has(n.id)),
    edges: edges.filter((e) => keep.has(e.source) && keep.has(e.target)),
  };
}

export function GraphView({ nodes, edges, onSelect, height = 560 }:
  { nodes: GraphNode[]; edges: GraphEdge[]; onSelect?: (id: string, kind: string) => void; height?: number }) {
  const p = usePalette();
  const flow = useMemo(() => {
    const byType: Record<string, GraphNode[]> = {};
    nodes.forEach((n) => { (byType[n.type] ||= []).push(n); });
    const order = ["goal", "hypothesis", "experiment", "finding"];
    const xFor: Record<string, number> = { goal: 30, hypothesis: 330, experiment: 640, finding: 950 };
    const rfNodes: any[] = [];
    for (const kind of order) {
      const list = byType[kind] || [];
      list.forEach((n, i) => {
        rfNodes.push({
          id: n.id,
          type: "research",
          position: { x: xFor[kind] || 0, y: 40 + i * (kind === "experiment" ? 112 : 116) },
          data: { label: n.label, kind: n.type, meta: n.meta },
          draggable: true,
        });
      });
    }
    const tone: Record<string, string> = {
      derived_from: p.faint, tests: p.blue, supports: p.teal, refutes: p.rose,
      improves: p.violet, depends_on: p.faint, merged_into: p.amber,
    };
    const rfEdges: any[] = edges.map((e) => ({
      id: e.id,
      source: e.source,
      target: e.target,
      label: EDGE_TYPE_LABEL[e.type] || e.type,
      type: "smoothstep",
      animated: e.type === "tests",
      style: { stroke: tone[e.type] || p.faint, strokeWidth: 1.2, opacity: 0.8 },
      labelStyle: { fill: p.text, fontSize: 9 },
      labelBgStyle: { fill: p.panel, fillOpacity: 0.7 },
      markerEnd: { type: "arrowclosed" as const, color: tone[e.type] || p.faint, width: 12, height: 12 },
    }));
    return { rfNodes, rfEdges };
  }, [nodes, edges, p]);

  return (
    <div className="graph-wrap" style={{ height }}>
      <ReactFlow
        nodes={flow.rfNodes}
        edges={flow.rfEdges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.12, minZoom: 0.45, maxZoom: 0.95 }}
        minZoom={0.2}
        maxZoom={1.6}
        proOptions={{ hideAttribution: true }}
        onNodeClick={(_, n) => onSelect?.(n.id, String((n.data as any).kind))}
      >
        <Background gap={22} size={1} color={p.grid} />
        <Controls showInteractive={false} />
        <MiniMap pannable zoomable nodeColor={(n) => {
          const k = (n.data as any)?.kind;
          return k === "goal" ? "var(--violet)" : k === "hypothesis" ? "var(--blue)" : k === "experiment" ? "var(--accent)" : "var(--amber)";
        }} maskColor={p.dark ? "rgba(5,9,14,0.7)" : "rgba(240,245,250,0.7)"} />
      </ReactFlow>
    </div>
  );
}



