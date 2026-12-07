import React from "react";
import type { MetricSpec } from "../../types";
import { Card, Pill } from "../ui";
import { Icon } from "../Icon";
import { asText, clone, clientValidation, lines, num, type StepProps } from "./shared";

export interface ProtocolStepProps extends StepProps {
  onBack: () => void;
  onNext: () => void;
  onSave: () => Promise<void>;
}

const STAT_METHODS = ["paired_bootstrap", "bootstrap", "ci", "wilcoxon", "none"];
const DIRECTIONS = [
  { value: "maximize", label: "最大化 ↑" },
  { value: "minimize", label: "最小化 ↓" },
];
const ROLES = [
  { value: "primary", label: "主指标" },
  { value: "secondary", label: "次指标" },
];

function newMetric(): MetricSpec {
  return {
    name: `metric_${Date.now().toString(36).slice(-4)}`,
    description: "",
    unit: "score",
    range: [0, 1],
    direction: "maximize",
    role: "secondary",
    weight: 0.5,
    minimum_improvement: 0,
    improvement_type: "absolute",
    hard_constraint: false,
    statistical_method: "paired_bootstrap",
    constraint: null,
  };
}

export function ProtocolStep({ data, protocol, resources, setProtocol, saving, onBack, onNext, onSave }: ProtocolStepProps) {
  const client = clientValidation(protocol, resources);
  const issues = [...(data.validation?.errors || []), ...client.errors];
  const warnings = [...(data.validation?.warnings || []), ...client.warnings];
  const evaluation = protocol.research.evaluation;
  const evaluator = evaluation.evaluator;
  const isExploratory = protocol.research_type === "exploratory_research";
  const requiresBaseline = protocol.research_type !== "exploratory_research";
  const setResearch = (fn: (r: any) => void) => {
    const next = clone(protocol);
    fn(next.research);
    setProtocol(next);
  };
  const setEval = (fn: (e: any) => void) => setResearch((r) => fn(r.evaluation));
  const setMetric = (i: number, patch: Partial<MetricSpec>) => setEval((e) => {
    e.metrics[i] = { ...e.metrics[i], ...patch };
  });
  const setPrimary = (i: number) => {
    const next = clone(protocol);
    next.research.evaluation.metrics = next.research.evaluation.metrics.map((m: MetricSpec, j: number) => ({ ...m, role: j === i ? "primary" : "secondary" }));
    const m = next.research.evaluation.metrics[i];
    next.research.optimization = {
      ...next.research.optimization,
      primary_metric: m.name,
      direction: m.direction,
      minimum_improvement: m.minimum_improvement,
      improvement_type: m.improvement_type,
    };
    setProtocol(next);
  };
  const removeMetric = (i: number) => setEval((e) => {
    e.metrics.splice(i, 1);
  });
  const addMetric = () => setEval((e) => {
    e.metrics.push(newMetric());
  });
  const evaluatorOptions = data.capabilities?.evaluators || [];
  const currentEvaluator = evaluatorOptions.find((x) => x.kind === evaluator.kind);

  return (
    <div className="builder-step">
      <div className="builder-section-head">
        <div>
          <h2>研究协议</h2>
          <p className="muted">定义可证伪假设、数据、基线、评估器与统计验证。冻结后这些字段只读。</p>
        </div>
        <div className="row gap">
          <Pill tone={issues.length ? "bad" : "ok"}>{issues.length ? `${issues.length} 个结构错误` : "结构有效"}</Pill>
          <Pill tone="muted">{evaluation.metrics.length} 个指标</Pill>
        </div>
      </div>

      {!!issues.length && (
        <div className="notice bad"><Icon name="alert" size={16} />
          <div>
            <strong>需要修正：</strong>
            <ul className="tight-list">{issues.slice(0, 8).map((x, i) => <li key={i}><code>{x.path}</code> {x.message}</li>)}</ul>
          </div>
        </div>
      )}

      <div className="builder-two">
        <Card title="研究假设" subtitle="每个假设必须有可证伪标准。" action={<button className="btn btn-ghost btn-sm" onClick={() => setResearch((r) => r.hypotheses.push({ statement: "", rationale: "", falsification: "" }))}><Icon name="plus" size={14} /> 添加</button>}>
          {protocol.research.hypotheses.length ? (
            <div className="repeat-list">
              {protocol.research.hypotheses.map((h, i) => (
                <div key={i} className="repeat-card">
                  <div className="row between">
                    <span className="repeat-index">H{i + 1}</span>
                    <button className="icon-btn" onClick={() => setResearch((r) => r.hypotheses.splice(i, 1))} aria-label="删除"><Icon name="trash" size={14} /></button>
                  </div>
                  <label>假设陈述<textarea rows={2} value={h.statement} onChange={(e) => setResearch((r) => { r.hypotheses[i].statement = e.target.value; })} /></label>
                  <label>动机<textarea rows={2} value={h.rationale || ""} onChange={(e) => setResearch((r) => { r.hypotheses[i].rationale = e.target.value; })} /></label>
                  <label>可证伪标准<textarea rows={2} value={h.falsification || ""} onChange={(e) => setResearch((r) => { r.hypotheses[i].falsification = e.target.value; })} /></label>
                </div>
              ))}
            </div>
          ) : <div className="empty-inline">探索性研究可以先留空，但在进入正式优化前必须补全。</div>}
        </Card>

        <Card title="研究路线" subtitle="候选路线、风险与验证顺序。" action={<button className="btn btn-ghost btn-sm" onClick={() => setResearch((r) => r.routes.push({ name: "", description: "", risk: "" }))}><Icon name="plus" size={14} /> 添加</button>}>
          {protocol.research.routes.length ? (
            <div className="repeat-list">
              {protocol.research.routes.map((x, i) => (
                <div key={i} className="repeat-card">
                  <div className="row between">
                    <span className="repeat-index">R{i + 1}</span>
                    <button className="icon-btn" onClick={() => setResearch((r) => r.routes.splice(i, 1))} aria-label="删除"><Icon name="trash" size={14} /></button>
                  </div>
                  <label>路线名称<input value={x.name} onChange={(e) => setResearch((r) => { r.routes[i].name = e.target.value; })} /></label>
                  <label>说明<textarea rows={2} value={x.description || ""} onChange={(e) => setResearch((r) => { r.routes[i].description = e.target.value; })} /></label>
                  <label>风险<input value={x.risk || ""} onChange={(e) => setResearch((r) => { r.routes[i].risk = e.target.value; })} /></label>
                </div>
              ))}
            </div>
          ) : <div className="empty-inline">至少需要一条研究路线。</div>}
        </Card>
      </div>

      <Card title="数据集" subtitle="数据集必须可校验；公开数据不会自动下载。">
        <div className="form grid-form">
          <label>名称<input value={protocol.research.dataset.name} onChange={(e) => setResearch((r) => { r.dataset.name = e.target.value; })} /></label>
          <label>类型
            <select value={protocol.research.dataset.kind} onChange={(e) => setResearch((r) => { r.dataset.kind = e.target.value; })}>
              <option value="builtin">内置受保护数据集</option>
              <option value="synthetic">合成数据</option>
              <option value="local">本地已下载数据</option>
              <option value="public">公开数据（已授权下载）</option>
            </select>
          </label>
          {protocol.research.dataset.kind !== "builtin" && (
            <label className="span2">路径<input value={protocol.research.dataset.path || ""} onChange={(e) => setResearch((r) => { r.dataset.path = e.target.value; })} placeholder="项目目录或 runs/ 内的相对/绝对路径" /></label>
          )}
          <label>SHA-256<input value={protocol.research.dataset.sha256 || ""} onChange={(e) => setResearch((r) => { r.dataset.sha256 = e.target.value; })} placeholder="准备阶段会校验；内置数据集会自动计算" /></label>
          <label>许可<input value={protocol.research.dataset.license || ""} onChange={(e) => setResearch((r) => { r.dataset.license = e.target.value; })} placeholder="例如 CC-BY-4.0；公开数据必填" /></label>
          <label>Dev 样本数<input type="number" min={1} value={num(protocol.research.dataset.split?.dev, 0)} onChange={(e) => setResearch((r) => { r.dataset.split = { ...(r.dataset.split || {}), dev: num(e.target.value) }; })} /></label>
          <label>Holdout 样本数<input type="number" min={0} value={num(protocol.research.dataset.split?.holdout, 0)} onChange={(e) => setResearch((r) => { r.dataset.split = { ...(r.dataset.split || {}), holdout: num(e.target.value) }; })} /></label>
          <label className="span2">备注<textarea rows={2} value={protocol.research.dataset.notes || ""} onChange={(e) => setResearch((r) => { r.dataset.notes = e.target.value; })} /></label>
          {protocol.research.dataset.kind === "synthetic" && (
            <label className="span2">合成数据生成命令（预检会执行）
              <input value={protocol.research.dataset.generator || ""} onChange={(e) => setResearch((r) => { r.dataset.generator = e.target.value; })} placeholder="例如：python scripts/build_dataset.py --out data/dev.jsonl" />
            </label>
          )}
        </div>
      </Card>

      {requiresBaseline && (
        <Card title="Baseline" subtitle={isExploratory ? "探索性研究可暂不定义，但正式优化前需要。" : "预检会真实执行内置 Baseline 或声明的自检命令。"}>
          <div className="form grid-form">
            <label>名称<input value={protocol.research.baseline.name} onChange={(e) => setResearch((r) => { r.baseline.name = e.target.value; })} /></label>
            <label>类型
              <select value={protocol.research.baseline.kind} onChange={(e) => setResearch((r) => { r.baseline.kind = e.target.value; })}>
                <option value="builtin">内置 Baseline</option>
                <option value="command">命令</option>
                <option value="script">脚本</option>
                <option value="repo">仓库</option>
                <option value="none">暂不定义</option>
              </select>
            </label>
            <label>引用 / 路径<input value={protocol.research.baseline.ref || protocol.research.baseline.path || ""} onChange={(e) => setResearch((r) => { r.baseline.ref = e.target.value; })} placeholder="内置：rule_router_v0" /></label>
            <label>说明<input value={protocol.research.baseline.description || ""} onChange={(e) => setResearch((r) => { r.baseline.description = e.target.value; })} /></label>
            {(protocol.research.baseline.kind === "command" || protocol.research.baseline.kind === "script") && (
              <>
                <label>执行命令<input value={protocol.research.baseline.command || ""} onChange={(e) => setResearch((r) => { r.baseline.command = e.target.value; })} /></label>
                <label>预检自检命令<input value={protocol.research.baseline.self_test_command || ""} onChange={(e) => setResearch((r) => { r.baseline.self_test_command = e.target.value; })} /></label>
                <label className="check-line span2">
                  <input type="checkbox" checked={Boolean(protocol.research.baseline.allow_command_execution)} onChange={(e) => setResearch((r) => { r.baseline.allow_command_execution = e.target.checked; })} />
                  授权预检在项目工作区执行该命令（不执行候选代码）
                </label>
              </>
            )}
          </div>
        </Card>
      )}

      <Card title="评估协议" subtitle="评估器、指标和多目标策略在冻结后不可修改。"
        action={<Pill tone={evaluation.evaluator.protected ? "ok" : "bad"}>{evaluation.evaluator.protected ? "受保护" : "未保护"}</Pill>}>
        <div className="form grid-form">
          <label>Evaluator
            <select value={evaluator.kind} onChange={(e) => setEval((ev) => { ev.evaluator.kind = e.target.value; ev.evaluator.profile = e.target.value === "builtin.rule_router" ? "fixed_rule_router_evaluator_v1" : "research_evaluator_v1"; })}>
              {evaluatorOptions.map((x) => <option key={x.kind} value={x.kind}>{x.label} · {x.availability}</option>)}
            </select>
          </label>
          <label>评估模式
            <select value={evaluation.mode} onChange={(e) => setEval((ev) => { ev.mode = e.target.value; })}>
              <option value="single">单主指标</option>
              <option value="weighted">加权综合指标</option>
              <option value="pareto">多目标 / Pareto</option>
            </select>
          </label>
          <label className="span2">Evaluator 说明
            <input value={currentEvaluator?.description || evaluator.notes || ""} readOnly />
          </label>
          {evaluator.kind === "command.custom" && (
            <>
              <label className="span2">评估命令<input value={evaluator.command || ""} onChange={(e) => setEval((ev) => { ev.evaluator.command = e.target.value; })} placeholder='python evaluate.py --labels "$AR_LABELS" --predictions "$AR_PREDICTIONS" --out "$AR_OUT"' /></label>
              <label className="span2">或 evaluate.py 路径<input value={evaluator.evaluate_py || ""} onChange={(e) => setEval((ev) => { ev.evaluator.evaluate_py = e.target.value; })} /></label>
              <label className="check-line span2">
                <input type="checkbox" checked={Boolean(evaluator.allow_command_execution)} onChange={(e) => setEval((ev) => { ev.evaluator.allow_command_execution = e.target.checked; })} />
                授权预检在隔离工作区执行该命令（输出 metrics.json）
              </label>
            </>
          )}
          {(evaluator.kind === "llm_judge" || evaluator.kind === "human" || evaluator.kind === "hybrid") && (
            <div className="notice warn span2"><Icon name="alert" size={15} />
              <div>该评审通道尚未完成能力验证。协议可保存，但 Preflight 会阻塞正式运行；平台不会伪造评审分数。</div>
            </div>
          )}
        </div>

        <div className="metric-head">
          <div>
            <h4>指标配置</h4>
            <p className="muted small">主指标用于决策；次指标用于约束、综合评分或 Pareto 前沿。</p>
          </div>
          <button className="btn btn-ghost btn-sm" onClick={addMetric}><Icon name="plus" size={14} /> 添加指标</button>
        </div>
        <div className="metric-table-wrap">
          <table className="metric-table">
            <thead>
              <tr>
                <th>指标</th><th>角色</th><th>方向</th><th>权重</th><th>值域</th><th>最小改进</th><th>统计</th><th>硬约束</th><th />
              </tr>
            </thead>
            <tbody>
              {evaluation.metrics.map((m, i) => (
                <tr key={i} className={m.role === "primary" ? "primary-row" : ""}>
                  <td>
                    <input className="cell-input wide" value={m.name} onChange={(e) => setMetric(i, { name: e.target.value })} />
                    <input className="cell-input wide" value={m.description} placeholder="说明" onChange={(e) => setMetric(i, { description: e.target.value })} />
                  </td>
                  <td>
                    <select className="cell-input" value={m.role} onChange={(e) => {
                      if (e.target.value === "primary") setPrimary(i); else setMetric(i, { role: "secondary" });
                    }}>
                      {ROLES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
                    </select>
                  </td>
                  <td>
                    <select className="cell-input" value={m.direction} onChange={(e) => {
                      const next = clone(protocol);
                      const direction = e.target.value as "maximize" | "minimize";
                      next.research.evaluation.metrics[i] = { ...next.research.evaluation.metrics[i], direction };
                      if (next.research.evaluation.metrics[i].role === "primary") next.research.optimization.direction = direction;
                      setProtocol(next);
                    }}>
                      {DIRECTIONS.map((d) => <option key={d.value} value={d.value}>{d.label}</option>)}
                    </select>
                  </td>
                  <td><input className="cell-input narrow" type="number" step="0.1" min="0" max="10" value={m.weight} onChange={(e) => setMetric(i, { weight: num(e.target.value) })} /></td>
                  <td className="range-cell">
                    <input className="cell-input narrow" type="number" value={num(m.range?.[0])} onChange={(e) => setMetric(i, { range: [num(e.target.value), num(m.range?.[1], 1)] })} />
                    <span>..</span>
                    <input className="cell-input narrow" type="number" value={num(m.range?.[1], 1)} onChange={(e) => setMetric(i, { range: [num(m.range?.[0]), num(e.target.value, 1)] })} />
                  </td>
                  <td>
                    <input className="cell-input narrow" type="number" step="0.001" min="0" value={m.minimum_improvement} onChange={(e) => setMetric(i, { minimum_improvement: num(e.target.value) })} />
                    <select className="cell-input" value={m.improvement_type} onChange={(e) => setMetric(i, { improvement_type: e.target.value as "absolute" | "relative" })}>
                      <option value="absolute">绝对</option><option value="relative">相对</option>
                    </select>
                  </td>
                  <td>
                    <select className="cell-input" value={m.statistical_method} onChange={(e) => setMetric(i, { statistical_method: e.target.value })}>
                      {STAT_METHODS.map((s) => <option key={s} value={s}>{s}</option>)}
                    </select>
                  </td>
                  <td>
                    <label className="check-line compact">
                      <input type="checkbox" checked={m.hard_constraint} onChange={(e) => setMetric(i, { hard_constraint: e.target.checked, constraint: e.target.checked ? (m.constraint || { op: "<=", value: 0 }) : null })} />
                    </label>
                    {m.hard_constraint && (
                      <div className="range-cell">
                        <select className="cell-input" value={m.constraint?.op || "<="} onChange={(e) => setMetric(i, { constraint: { op: e.target.value, value: num(m.constraint?.value) } })}>
                          {["<=", "<", ">=", ">", "=="].map((op) => <option key={op} value={op}>{op}</option>)}
                        </select>
                        <input className="cell-input narrow" type="number" value={num(m.constraint?.value)} onChange={(e) => setMetric(i, { constraint: { op: m.constraint?.op || "<=", value: num(e.target.value) } })} />
                      </div>
                    )}
                  </td>
                  <td><button className="icon-btn" onClick={() => removeMetric(i)} aria-label="删除指标"><Icon name="trash" size={14} /></button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="form grid-form mt12">
          <label>验证方法
            <select value={evaluation.validation.method} onChange={(e) => setEval((ev) => { ev.validation.method = e.target.value; })}>
              {STAT_METHODS.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
          <label>Bootstrap 轮数<input type="number" min={20} max={2000} value={evaluation.validation.rounds} onChange={(e) => setEval((ev) => { ev.validation.rounds = num(e.target.value, 20); })} /></label>
          <label>置信度<input type="number" step="0.01" min={0.5} max={0.999} value={evaluation.validation.confidence} onChange={(e) => setEval((ev) => { ev.validation.confidence = num(e.target.value, 0.9); })} /></label>
          <label>验证种子（逗号分隔）<input value={(evaluation.validation.seeds || []).join(",")} onChange={(e) => setEval((ev) => { ev.validation.seeds = e.target.value.split(",").map((x) => num(x.trim(), 11)).filter((x) => x > 0); })} /></label>
          <label className="check-line"><input type="checkbox" checked={evaluation.holdout.enabled} onChange={(e) => setEval((ev) => { ev.holdout.enabled = e.target.checked; })} /> 启用 Holdout</label>
          <label className="check-line"><input type="checkbox" checked={evaluation.holdout.once} disabled={!evaluation.holdout.enabled} onChange={(e) => setEval((ev) => { ev.holdout.once = e.target.checked; })} /> 只评估一次</label>
          <label>Holdout 保管人<input value={evaluation.holdout.custodian} readOnly /></label>
          <label>Holdout 划分名<input value={evaluation.holdout.split} onChange={(e) => setEval((ev) => { ev.holdout.split = e.target.value; })} /></label>
        </div>
      </Card>

      <Card title="优化目标与约束" subtitle="最小改进阈值、硬约束与停止条件共同决定候选是否可接受。">
        <div className="form grid-form">
          <label>主指标
            <select value={protocol.research.optimization.primary_metric} onChange={(e) => {
              const metric = evaluation.metrics.find((m) => m.name === e.target.value);
              setResearch((r) => {
                r.optimization.primary_metric = e.target.value;
                if (metric) {
                  r.optimization.direction = metric.direction;
                  r.optimization.minimum_improvement = metric.minimum_improvement;
                  r.optimization.improvement_type = metric.improvement_type;
                }
              });
            }}>
              {evaluation.metrics.map((m) => <option key={m.name} value={m.name}>{m.name}</option>)}
            </select>
          </label>
          <label>方向
            <select value={protocol.research.optimization.direction} onChange={(e) => setResearch((r) => { r.optimization.direction = e.target.value; })}>
              {DIRECTIONS.map((d) => <option key={d.value} value={d.value}>{d.label}</option>)}
            </select>
          </label>
          <label>最小改进<input type="number" step="0.001" min="0" value={protocol.research.optimization.minimum_improvement} onChange={(e) => setResearch((r) => { r.optimization.minimum_improvement = num(e.target.value); })} /></label>
          <label>改进类型
            <select value={protocol.research.optimization.improvement_type} onChange={(e) => setResearch((r) => { r.optimization.improvement_type = e.target.value; })}>
              <option value="absolute">绝对</option><option value="relative">相对</option>
            </select>
          </label>
          <label className="span2">研究策略说明<textarea rows={2} value={protocol.research.strategy.notes || ""} onChange={(e) => setResearch((r) => { r.strategy.notes = e.target.value; })} placeholder="候选如何生成、如何避免过拟合、如何记录负结果。" /></label>
          <label>探索比例<input type="number" step="0.05" min="0" max="1" value={protocol.research.strategy.exploration_ratio} onChange={(e) => setResearch((r) => { r.strategy.exploration_ratio = num(e.target.value); })} /></label>
          <label>最大候选数<input type="number" min="1" max="200" value={protocol.research.strategy.max_candidates} onChange={(e) => setResearch((r) => { r.strategy.max_candidates = num(e.target.value, 1); })} /></label>
        </div>
      </Card>

      <details className="adv">
        <summary><Icon name="layers" size={15} /> 高级：风险、假设、不确定性与权限</summary>
        <div className="form grid-form mt12">
          <label>假设（每行一个）<textarea rows={3} value={asText(protocol.research.assumptions)} onChange={(e) => setResearch((r) => { r.assumptions = lines(e.target.value); })} /></label>
          <label>不确定性（每行一个）<textarea rows={3} value={asText(protocol.research.uncertainties)} onChange={(e) => setResearch((r) => { r.uncertainties = lines(e.target.value); })} /></label>
          <label className="span2">风险（每行一条；格式：风险 | 影响 | 缓解）<textarea rows={3} value={(protocol.research.risks || []).map((r) => `${r.risk} | ${r.impact || ""} | ${r.mitigation || ""}`).join("\n")} onChange={(e) => setResearch((r) => {
            r.risks = lines(e.target.value).map((line) => {
              const [risk, impact, mitigation] = line.split("|").map((x) => x.trim());
              return { risk, impact, mitigation };
            });
          })} /></label>
          <div className="span2 permission-box">
            <div className="strong">权限边界（不可放宽）</div>
            <div className="row gap wrap mt12">
              <Pill tone="ok"><Icon name="lock" size={12} /> 研究 Agent 不得修改 Evaluator</Pill>
              <Pill tone="ok"><Icon name="lock" size={12} /> 研究 Agent 不得读取 Holdout</Pill>
              <Pill tone="ok"><Icon name="lock" size={12} /> 准备阶段上下文隔离</Pill>
            </div>
          </div>
        </div>
      </details>

      {!!warnings.length && (
        <div className="notice warn"><Icon name="alert" size={16} />
          <div><strong>{warnings.length} 个提示：</strong><ul className="tight-list">{warnings.slice(0, 6).map((x, i) => <li key={i}>{x.message}</li>)}</ul></div>
        </div>
      )}

      <div className="builder-foot">
        <button className="btn btn-ghost" onClick={onBack}><Icon name="arrow-left" size={15} /> 上一步</button>
        <div className="row gap">
          <button className="btn btn-ghost" disabled={saving} onClick={onSave}>{saving ? <span className="spin small" /> : null}保存草稿</button>
          <button className="btn btn-primary" disabled={saving} onClick={onNext}>下一步：资源预算 <Icon name="chevron" size={15} /></button>
        </div>
      </div>
    </div>
  );
}