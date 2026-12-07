import React from "react";
import { Card, Pill } from "../ui";
import { Icon } from "../Icon";
import { clone, num, type StepProps } from "./shared";

export interface ResourcesStepProps extends StepProps {
  onBack: () => void;
  onNext: () => void;
  onSave: () => Promise<void>;
}

const PROFILES = [
  { key: "cpu_only", label: "CPU-only", desc: "确定性本地评估，不占用 GPU；适合规则/算法与证据检查。", icon: "cpu" as const },
  { key: "harness_intensive", label: "Harness 密集型", desc: "由已验证桌面 Harness 提出/实现候选；需要 MCP 或文件交接。", icon: "agents" as const },
  { key: "gpu_intensive", label: "GPU 密集型", desc: "单 GPU 串行，预留 1GiB；预检按实时显存准入。", icon: "gpu" as const },
];

const STOPS = [
  { key: "experiment_budget_exhausted", label: "实验预算耗尽" },
  { key: "no_improvement_window", label: "连续无改进达到阈值" },
  { key: "wall_time_exhausted", label: "墙钟时间耗尽" },
  { key: "user_stop", label: "用户停止" },
  { key: "evaluator_invalid", label: "评估器失效" },
  { key: "constraint_violation", label: "硬约束持续违反" },
];

export function ResourcesStep({ data, protocol, resources, setResources, saving, onBack, onNext, onSave }: ResourcesStepProps) {
  const set = (patch: Partial<typeof resources>) => setResources({ ...clone(resources), ...patch });
  const gpu = data.capabilities?.gpu || {};
  const maxGpu = data.capabilities?.max_gpu_budget_mib || 0;
  const gpuAvailable = Boolean(gpu.available);
  const overGpu = resources.gpu_budget_mib > maxGpu;
  const harnesses = data.capabilities?.harnesses || [];
  const enabled = resources.harnesses.filter((h) => h.enabled);
  const verified = harnesses.filter((h) => h.verified_transports.length > 0);
  const stop = new Set(resources.stop_conditions || []);

  return (
    <div className="builder-step">
      <div className="builder-section-head">
        <div>
          <h2>资源预算</h2>
          <p className="muted">准备预算与正式实验预算分离；Token、任务与墙钟上限由后端预算器强制。</p>
        </div>
        <div className="row gap">
          <Pill tone={resources.execution_profile === "gpu_intensive" ? "bad" : resources.execution_profile === "harness_intensive" ? "warn" : "info"}>
            {resources.execution_profile}
          </Pill>
          <Pill tone={verified.length ? "ok" : "muted"}>{verified.length} 个已验证 Harness</Pill>
        </div>
      </div>

      <Card title="执行方式" subtitle="根据研究类型推荐；仍可手动调整，但预检会按实际能力校验。">
        <div className="profile-grid">
          {PROFILES.map((p) => (
            <button key={p.key} className={`profile-card ${resources.execution_profile === p.key ? "active" : ""}`}
              onClick={() => set({ execution_profile: p.key })}>
              <div className="row gap"><span className="profile-icon"><Icon name={p.icon} size={17} /></span><strong>{p.label}</strong></div>
              <span>{p.desc}</span>
            </button>
          ))}
        </div>
      </Card>

      <Card title="可用 Harness" subtitle="只有完成真实 MCP/文件交接往返的通道才可用于正式执行。">
        <div className="harness-list">
          {harnesses.map((h) => {
            const enabledH = resources.harnesses.find((x) => x.provider === h.provider)?.enabled || false;
            const verifiedH = h.verified_transports.length > 0;
            return (
              <div key={h.provider} className={`harness-row ${enabledH ? "enabled" : ""}`}>
                <label className="check-line">
                  <input type="checkbox" checked={enabledH} onChange={(e) => set({
                    harnesses: resources.harnesses.map((x) => x.provider === h.provider ? { ...x, enabled: e.target.checked } : x),
                  })} />
                  <div>
                    <strong>{h.display_name}</strong>
                    <span className="muted small">{h.process_running ? "客户端进程在线" : "客户端进程未运行"} · {h.version || "版本未知"}</span>
                  </div>
                </label>
                <div className="row gap wrap">
                  {verifiedH ? h.verified_transports.map((t) => <Pill key={t} tone="ok">{t === "mcp_pull" ? "MCP 已验证" : "文件交接已验证"}</Pill>) : <Pill tone="warn">未验证</Pill>}
                  <Pill tone="muted">{h.state}</Pill>
                </div>
              </div>
            );
          })}
        </div>
        {resources.execution_profile !== "cpu_only" && !verified.length && (
          <div className="notice warn"><Icon name="alert" size={16} />
            <div>没有已验证的 Harness，预检会阻塞该协议。草稿与配置会保留；请先在智能体中心完成真实往返自检。</div>
          </div>
        )}
        {resources.execution_profile === "cpu_only" && enabled.length > 0 && (
          <div className="notice"><Icon name="shield" size={16} /><div>CPU-only 协议可启用 Harness 生成假设，但正式评估仍由本机受保护评估器完成。</div></div>
        )}
        <div className="form grid-form mt16">
          <label>Harness 路由策略
            <select value={resources.routing_strategy} onChange={(e) => set({ routing_strategy: e.target.value })}>
              <option value="capability_aware">能力感知（推荐）</option>
              <option value="round_robin">轮询</option>
              <option value="manual">手动</option>
            </select>
          </label>
          <label>最大并发<input type="number" min={1} max={16} value={resources.max_concurrency} onChange={(e) => set({ max_concurrency: num(e.target.value, 1) })} /></label>
        </div>
      </Card>

      <Card title="预算" subtitle="准备阶段不占用正式实验计数。">
        <div className="form grid-form">
          <label>正式实验预算<input type="number" min={1} max={200} value={resources.experiment_budget} onChange={(e) => set({ experiment_budget: num(e.target.value, 1) })} /></label>
          <label>Agent 任务预算<input type="number" min={0} max={5000} value={resources.task_budget} onChange={(e) => set({ task_budget: num(e.target.value) })} /></label>
          <label>Token 预算（留空=不限）<input type="number" min={0} value={resources.token_budget ?? ""} onChange={(e) => set({ token_budget: e.target.value === "" ? null : num(e.target.value) })} /></label>
          <label>墙钟预算（小时）<input type="number" min={0.1} max={720} step={0.5} value={resources.wall_time_hours} onChange={(e) => set({ wall_time_hours: num(e.target.value, 1) })} /></label>
          <label>准备阶段 Planner 次数<input type="number" min={0} max={20} value={resources.preparation_budget.planner_runs} onChange={(e) => set({ preparation_budget: { ...resources.preparation_budget, planner_runs: num(e.target.value) } })} /></label>
          <label>准备阶段实验数<input type="number" min={0} max={20} value={resources.preparation_budget.experiments} onChange={(e) => set({ preparation_budget: { ...resources.preparation_budget, experiments: num(e.target.value) } })} /></label>
          <label>准备阶段墙钟（分钟）<input type="number" min={1} max={1440} value={resources.preparation_budget.wall_time_minutes} onChange={(e) => set({ preparation_budget: { ...resources.preparation_budget, wall_time_minutes: num(e.target.value, 30) } })} /></label>
          <label>付费成本上限（USD）<input type="number" min={0} step={1} value={resources.paid_cost_budget_usd} onChange={(e) => set({ paid_cost_budget_usd: num(e.target.value) })} /></label>
        </div>
      </Card>

      <Card title="资源与超时" subtitle="单 GPU 环境 GPU 任务全局串行。">
        <div className="form grid-form">
          <label>CPU 核心预算<input type="number" min={1} max={data.capabilities?.cpu_count || 64} value={resources.cpu_budget_cores} onChange={(e) => set({ cpu_budget_cores: num(e.target.value, 1) })} /></label>
          <label>内存预算（GB）<input type="number" min={1} max={512} value={resources.memory_budget_gb} onChange={(e) => set({ memory_budget_gb: num(e.target.value, 1) })} /></label>
          <label>GPU 显存预算（MiB）
            <input type="number" min={0} max={Math.max(0, maxGpu)} value={resources.gpu_budget_mib} onChange={(e) => set({ gpu_budget_mib: num(e.target.value) })} />
            <span className="hint">可用上限 {maxGpu} MiB（已扣除 1GiB 预留）；0 表示 CPU-only。</span>
          </label>
          <label>单轮实验超时（秒）<input type="number" min={10} max={86400} value={resources.per_experiment_timeout_s} onChange={(e) => set({ per_experiment_timeout_s: num(e.target.value, 120) })} /></label>
          <label>失败重试次数<input type="number" min={0} max={10} value={resources.max_retries} onChange={(e) => set({ max_retries: num(e.target.value) })} /></label>
          <label>连续无改进阈值<input type="number" min={1} max={50} value={resources.no_progress_threshold} onChange={(e) => set({ no_progress_threshold: num(e.target.value, 4) })} /></label>
        </div>
        <div className="resource-preview">
          <div><span>GPU</span><strong className={gpuAvailable ? "pos" : "neg"}>{gpuAvailable ? `${Math.round(gpu.mem_used_mib)} / ${Math.round(gpu.mem_total_mib)} MiB 已用` : "不可用"}</strong></div>
          <div><span>申请显存</span><strong className={overGpu ? "neg" : ""}>{resources.gpu_budget_mib} MiB</strong></div>
          <div><span>CPU</span><strong>{data.capabilities?.cpu_count || "—"} 核</strong></div>
          <div><span>并发</span><strong>{resources.max_concurrency}</strong></div>
        </div>
        {overGpu && <div className="notice bad"><Icon name="alert" size={16} /><div>GPU 预算超过当前可用显存；预检会失败。请降低预算或释放显存。</div></div>}
        {!gpuAvailable && resources.gpu_budget_mib > 0 && <div className="notice bad"><Icon name="alert" size={16} /><div>当前 GPU 遥测不可用；GPU 协议无法通过预检。</div></div>}
      </Card>

      <Card title="停止条件" subtitle="至少一个；由研究引擎与预算器共同执行。">
        <div className="chip-row">
          {STOPS.map((s) => (
            <button key={s.key} className={`chip toggle ${stop.has(s.key) ? "on" : ""}`} onClick={() => {
              const next = new Set(stop);
              if (next.has(s.key)) next.delete(s.key); else next.add(s.key);
              set({ stop_conditions: Array.from(next) });
            }}>{stop.has(s.key) ? "✓ " : "+ "}{s.label}</button>
          ))}
        </div>
        <div className="form mt12">
          <label>自定义停止条件（每行一个）
            <textarea rows={2} value={(resources.stop_conditions || []).filter((x) => !STOPS.some((s) => s.key === x)).join("\n")}
              onChange={(e) => {
                const custom = e.target.value.split("\n").map((x) => x.trim()).filter(Boolean);
                const base = (resources.stop_conditions || []).filter((x) => STOPS.some((s) => s.key === x));
                set({ stop_conditions: [...base, ...custom] });
              }} />
          </label>
        </div>
      </Card>

      <div className="builder-foot">
        <button className="btn btn-ghost" onClick={onBack}><Icon name="arrow-left" size={15} /> 上一步</button>
        <div className="row gap">
          <button className="btn btn-ghost" disabled={saving} onClick={onSave}>{saving ? <span className="spin small" /> : null}保存草稿</button>
          <button className="btn btn-primary" disabled={saving} onClick={onNext}>下一步：审核与预检 <Icon name="chevron" size={15} /></button>
        </div>
      </div>
    </div>
  );
}