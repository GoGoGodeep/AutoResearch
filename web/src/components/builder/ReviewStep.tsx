import React from "react";
import type { PreflightCheck, PreflightReport } from "../../types";
import { Card, Empty, Pill } from "../ui";
import { Icon } from "../Icon";
import { clientValidation, type StepProps } from "./shared";

export interface ReviewStepProps extends StepProps {
  preflight: PreflightReport;
  preflightBusy: boolean;
  finalizing: boolean;
  onPreflight: () => Promise<void>;
  onFinalize: () => Promise<void>;
  onBack: () => void;
  onSave: () => Promise<void>;
  error: unknown;
  frozen: boolean;
}

const STATUS_TONE: Record<string, "ok" | "warn" | "bad" | "muted"> = {
  pass: "ok", warn: "warn", fail: "bad", skip: "muted",
};
const STATUS_ICON: Record<string, "check" | "alert" | "x" | "clock"> = {
  pass: "check", warn: "alert", fail: "x", skip: "clock",
};

function CheckRow({ check }: { check: PreflightCheck }) {
  return (
    <div className={`check-row status-${check.status}`}>
      <span className={`check-icon ${check.status}`}><Icon name={STATUS_ICON[check.status] || "clock"} size={14} /></span>
      <div className="check-body">
        <div className="row between wrap gap">
          <strong>{check.label}</strong>
          <Pill tone={STATUS_TONE[check.status] || "muted"}>{check.status}</Pill>
        </div>
        <p>{check.detail}</p>
      </div>
    </div>
  );
}

export function ReviewStep({
  data, protocol, resources, preflight, preflightBusy, finalizing,
  onPreflight, onFinalize, onBack, onSave, saving, error, frozen,
}: ReviewStepProps) {
  const client = clientValidation(protocol, resources);
  const errors = client.errors;
  const evaluation = protocol.research.evaluation;
  const primary = protocol.research.optimization.primary_metric;
  const checks = preflight?.checks || [];
  const summary = preflight?.summary;
  const reportPassed = Boolean(preflight?.passed);
  const isBlocked = preflight && preflight.passed === false;

  return (
    <div className="builder-step">
      <div className="builder-section-head">
        <div>
          <h2>审核与预检</h2>
          <p className="muted">冻结前最后确认研究协议、资源预算与权限边界。冻结后协议与评估器只读，并生成 9 类研究工件。</p>
        </div>
        <div className="row gap">
          <Pill tone={errors.length ? "bad" : "ok"}>{errors.length ? `${errors.length} 个错误` : "结构有效"}</Pill>
          {frozen ? <Pill tone="ok"><Icon name="lock" size={12} /> 协议已冻结</Pill> : <Pill tone="warn">尚未冻结</Pill>}
        </div>
      </div>

      {errors.length > 0 && (
        <div className="notice bad"><Icon name="alert" size={16} />
          <div><strong>冻结前必须修正：</strong><ul className="tight-list">{errors.slice(0, 8).map((x, i) => <li key={i}><code>{x.path}</code> {x.message}</li>)}</ul></div>
        </div>
      )}

      <div className="review-grid">
        <Card title="研究定义">
          <div className="kv-list">
            <div><span>项目名称</span><strong>{data.project.name}</strong></div>
            <div><span>研究类型</span><strong>{data.project.research_type}</strong></div>
            <div><span>研究问题</span><p>{protocol.definition.question || "—"}</p></div>
            <div><span>研究目标</span><ul className="tight-list">{(protocol.definition.objectives || []).map((x, i) => <li key={i}>{x}</li>)}</ul></div>
            <div><span>工作区</span><code>{protocol.definition.workspace || data.project.workspace_ref || "自动生成"}</code></div>
            <div><span>创建方式</span><strong>{data.project.creation_mode}</strong></div>
          </div>
        </Card>

        <Card title="协议摘要">
          <div className="kv-list">
            <div><span>研究假设</span><strong>{protocol.research.hypotheses.length} 个</strong></div>
            <div><span>研究路线</span><strong>{protocol.research.routes.length} 条</strong></div>
            <div><span>数据集</span><strong>{protocol.research.dataset.name || "—"}</strong></div>
            <div><span>数据类型</span><strong>{protocol.research.dataset.kind}</strong></div>
            <div><span>Baseline</span><strong>{protocol.research.baseline.name || "—"}</strong></div>
            <div><span>Evaluator</span><strong>{evaluation.evaluator.kind}</strong></div>
            <div><span>评估模式</span><strong>{evaluation.mode}</strong></div>
            <div><span>主指标 / 阈值</span><strong>{primary} · {protocol.research.optimization.minimum_improvement} ({protocol.research.optimization.improvement_type})</strong></div>
            <div><span>Holdout</span><strong>{evaluation.holdout.enabled ? `${evaluation.holdout.split} · 一次性` : "关闭"}</strong></div>
          </div>
        </Card>
      </div>

      <Card title="评估指标" subtitle="冻结后不可修改；正式研究 Agent 无法访问该配置的写入接口。">
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>指标</th><th>角色</th><th>方向</th><th>权重</th><th>值域</th><th>最小改进</th><th>硬约束</th><th>统计</th></tr></thead>
            <tbody>
              {evaluation.metrics.map((m, i) => (
                <tr key={i}>
                  <td className="strong">{m.name}<div className="muted tiny">{m.description}</div></td>
                  <td><Pill tone={m.role === "primary" ? "info" : "muted"}>{m.role === "primary" ? "主指标" : "次指标"}</Pill></td>
                  <td>{m.direction === "minimize" ? "↓ 最小化" : "↑ 最大化"}</td>
                  <td className="mono">{m.weight}</td>
                  <td className="mono">{String(m.range?.[0])}..{String(m.range?.[1])}</td>
                  <td className="mono">{m.minimum_improvement} {m.improvement_type === "relative" ? "相对" : "绝对"}</td>
                  <td>{m.hard_constraint ? `${m.constraint?.op || ""} ${m.constraint?.value ?? ""}` : "—"}</td>
                  <td className="mono">{m.statistical_method}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="review-grid">
        <Card title="资源预算">
          <div className="kv-list">
            <div><span>执行方式</span><strong>{resources.execution_profile}</strong></div>
            <div><span>正式实验</span><strong>{resources.experiment_budget}</strong></div>
            <div><span>Agent 任务</span><strong>{resources.task_budget}</strong></div>
            <div><span>Token 上限</span><strong>{resources.token_budget ?? "未设置"}</strong></div>
            <div><span>墙钟</span><strong>{resources.wall_time_hours} 小时</strong></div>
            <div><span>GPU</span><strong>{resources.gpu_budget_mib} MiB</strong></div>
            <div><span>准备预算</span><strong>{resources.preparation_budget.planner_runs} 次规划 · {resources.preparation_budget.experiments} 个准备实验</strong></div>
            <div><span>停止条件</span><strong>{resources.stop_conditions.length} 个</strong></div>
          </div>
        </Card>
        <Card title="模型与来源" subtitle="平台不会把模板草案伪装成模型输出。">
          <div className="kv-list">
            <div><span>Planner</span><strong>{protocol.provenance?.planner || "not_generated"}</strong></div>
            <div><span>Provider</span><strong>{protocol.provenance?.provider || "local"}</strong></div>
            <div><span>可行性</span><strong>{protocol.provenance?.feasibility?.status || "未评估"}</strong></div>
            <div><span>未明确问题</span><strong>{(protocol.provenance?.gaps || []).length} 个</strong></div>
            <div><span>假设</span><strong>{(protocol.research.assumptions || []).length} 条</strong></div>
            <div><span>不确定性</span><strong>{(protocol.research.uncertainties || []).length} 条</strong></div>
            {data.project.protocol_hash && <div><span>协议哈希</span><code>{data.project.protocol_hash.slice(0, 16)}…</code></div>}
          </div>
        </Card>
      </div>

      <Card title="Preflight Check" subtitle="数据完整性、Baseline、Evaluator、GPU、预算、Harness 能力与权限隔离都必须真实通过。"
        action={<button className="btn btn-subtle" disabled={preflightBusy || finalizing} onClick={onPreflight}>
          {preflightBusy ? <span className="spin small" /> : <Icon name="refresh" size={15} />} 运行预检
        </button>}>
        {!checks.length ? (
          <Empty title="尚未运行预检" hint="预检会真实执行评估器自检与基线检查；失败不会启动研究。" icon="shield" />
        ) : (
          <>
            <div className="preflight-summary">
              <div className="row gap wrap">
                <Pill tone={reportPassed ? "ok" : "bad"}>{reportPassed ? "预检通过" : "预检未通过"}</Pill>
                <span className="muted small">生成于 {preflight.generated_at ? new Date(preflight.generated_at).toLocaleString("zh-CN") : "—"}</span>
              </div>
              <div className="row gap wrap">
                <span className="preflight-count ok">{summary?.pass || 0} 通过</span>
                <span className="preflight-count warn">{summary?.warn || 0} 警告</span>
                <span className="preflight-count bad">{summary?.fail || 0} 失败</span>
                <span className="preflight-count muted">{summary?.skip || 0} 跳过</span>
              </div>
            </div>
            <div className="check-list">
              {checks.map((c) => <CheckRow key={c.id} check={c} />)}
            </div>
            {!!preflight.risks?.length && (
              <details className="adv mt12">
                <summary><Icon name="alert" size={15} /> 风险与不确定性（{preflight.risks.length}）</summary>
                <ul className="tight-list mt12">
                  {preflight.risks.slice(0, 12).map((r, i) => <li key={i}>{r.risk} — {r.mitigation || "未记录缓解措施"}</li>)}
                </ul>
              </details>
            )}
          </>
        )}
      </Card>

      {isBlocked && (
        <div className="notice bad"><Icon name="alert" size={16} />
          <div>
            <strong>预检未通过，项目会以 BLOCKED 状态保留草稿。</strong>
            <ul className="tight-list">{preflight.blocking?.slice(0, 6).map((b, i) => <li key={i}><code>{b.id}</code> {b.detail}</li>)}</ul>
            修复后可重新运行预检；不会启动正式实验。
          </div>
        </div>
      )}

      {error ? <div className="notice bad"><Icon name="alert" size={16} /><div>{error instanceof Error ? error.message : String(error)}</div></div> : null}

      <Card title="冻结与创建" subtitle="冻结会写入协议哈希、版本号与受保护评估器配置，并进入研究准备阶段。">
        <div className="finalize-row">
          <div>
            <div className="row gap wrap">
              <Pill tone={frozen ? "ok" : "warn"}>{frozen ? "已冻结" : "待冻结"}</Pill>
              <span className="muted small">将生成 research.yaml、program.md、research_plan.md、evaluation_spec.yaml、dataset_manifest.json、baseline_spec.md、resource_budget.yaml、research_risks.md、preflight_report.json</span>
            </div>
            {frozen && <p className="muted small mt12">协议已冻结；再次点击会重新执行研究准备与预检，不会修改协议内容。</p>}
          </div>
          <div className="row gap">
            <button className="btn btn-ghost" disabled={saving || finalizing} onClick={onSave}>{saving ? <span className="spin small" /> : null}保存草稿</button>
            <button className="btn btn-primary" disabled={Boolean(errors.length) || finalizing || preflightBusy} onClick={onFinalize}>
              {finalizing ? <span className="spin small" /> : <Icon name="lock" size={15} />}
              {frozen ? "重新准备并预检" : "冻结协议并创建研究项目"}
            </button>
          </div>
        </div>
      </Card>

      <div className="builder-foot">
        <button className="btn btn-ghost" onClick={onBack}><Icon name="arrow-left" size={15} /> 上一步</button>
        <span className="muted small">当前状态：{data.project.state} · {data.project.phase}</span>
      </div>
    </div>
  );
}