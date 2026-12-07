import React, { useRef, useState } from "react";
import type { PlannerRun, ResearchTemplate } from "../../types";
import { Card, Empty, Pill, Spinner } from "../ui";
import { Icon } from "../Icon";
import { asText, errText, issueFrom, lines, type StepProps } from "./shared";

export interface DefinitionStepProps extends StepProps {
  templates: ResearchTemplate[];
  mode: string;
  setMode: (m: string) => void;
  name: string;
  setName: (v: string) => void;
  instructions: string;
  setInstructions: (v: string) => void;
  planRun: PlannerRun | null;
  planning: boolean;
  onGenerate: (mode: "harness" | "deterministic", provider?: string) => Promise<void>;
  onApplyPlan: (runId: string) => Promise<void>;
  importFiles: { filename: string; content: string }[];
  setImportFiles: (files: { filename: string; content: string }[]) => void;
  repoPath: string;
  setRepoPath: (v: string) => void;
  importPreview: any | null;
  importBusy: boolean;
  onImportPreview: () => Promise<void>;
  onImportApply: () => Promise<void>;
  onTypeChange: (type: string) => void;
  onSave: () => Promise<void>;
  onNext: () => Promise<void>;
  error: unknown;
}

const MODES = [
  { key: "ai", label: "AI 辅助", icon: "spark" as const, desc: "用自然语言描述需求，由 Planner 生成研究协议草案。" },
  { key: "expert", label: "专家模式", icon: "settings" as const, desc: "手动配置目标、数据、基线、评估器与资源预算。" },
  { key: "import", label: "导入模式", icon: "download" as const, desc: "导入 program.md、research.yaml、评估规范或已有仓库。" },
];

const RUN_STATE: Record<string, string> = {
  queued: "排队中",
  waiting_for_harness: "等待 Harness 领取",
  completed: "已生成",
  applied: "已应用",
  invalid: "Schema 校验失败",
  blocked: "通道阻塞",
  failed: "失败",
  needs_review: "需人工复核",
};

function PlanPanel({ run, onApply, busy }: { run: PlannerRun; onApply: (id: string) => Promise<void>; busy: boolean }) {
  const plan: any = run.plan || {};
  const metrics: any[] = plan.evaluation?.metrics || [];
  const [applying, setApplying] = useState(false);
  const canApply = run.state === "completed";
  return (
    <div className="plan-panel">
      <div className="row between wrap gap">
        <div className="row gap wrap">
          <Pill tone={run.state === "completed" || run.state === "applied" ? "ok" : run.state === "blocked" || run.state === "invalid" ? "bad" : "warn"}>
            {RUN_STATE[run.state] || run.state}
          </Pill>
          <Pill tone="info">{run.mode === "harness" ? "Harness 真实任务" : "本地规则模板"}</Pill>
          {run.provider && <span className="muted small">{run.provider}</span>}
          {run.task_id && <code className="tiny">{run.task_id}</code>}
        </div>
        {canApply && (
          <button className="btn btn-primary btn-sm" disabled={busy || applying} onClick={async () => {
            setApplying(true);
            try { await onApply(run.id); } finally { setApplying(false); }
          }}>
            {applying ? <span className="spin small" /> : <Icon name="check" size={14} />} 应用研究方案
          </button>
        )}
      </div>
      {run.state === "waiting_for_harness" && (
        <div className="notice"><Icon name="clock" size={15} />
          <div>任务已通过 Harness Broker 入队，等待桌面 Harness 领取并提交真实结果。草稿会保留；不会伪造计划。</div>
        </div>
      )}
      {run.error && <div className="notice bad"><Icon name="alert" size={15} /><div>{run.error}</div></div>}
      {plan.understanding && <p className="plan-understanding">{plan.understanding}</p>}
      {plan.feasibility?.status && (
        <div className="row gap wrap">
          <Pill tone={plan.feasibility.status === "feasible" ? "ok" : plan.feasibility.status === "not_feasible" ? "bad" : "warn"}>
            可行性：{plan.feasibility.status}
          </Pill>
          {plan.feasibility.reasons?.slice(0, 4).map((x: string, i: number) => <span key={i} className="muted small">· {x}</span>)}
        </div>
      )}
      {!!plan.routes?.length && (
        <div className="plan-section">
          <div className="plan-section-title">候选研究路线</div>
          <div className="plan-routes">
            {plan.routes.slice(0, 4).map((r: any, i: number) => (
              <div key={i} className="plan-route">
                <strong>{r.name}</strong>
                <p>{r.description}</p>
                {r.risk && <span className="muted tiny">风险：{r.risk}</span>}
              </div>
            ))}
          </div>
        </div>
      )}
      {!!metrics.length && (
        <div className="plan-section">
          <div className="plan-section-title">评估指标</div>
          <div className="chip-row">
            {metrics.map((m: any, i: number) => (
              <span key={i} className={`chip ${m.role === "primary" ? "chip-primary" : ""}`}>
                {m.name} · {m.direction === "minimize" ? "↓" : "↑"} {m.role === "primary" ? "主指标" : "次指标"}
              </span>
            ))}
            <span className="chip">{plan.evaluation?.evaluator?.kind || "未指定评估器"}</span>
          </div>
        </div>
      )}
      {!!plan.gaps?.length && (
        <div className="plan-section">
          <div className="plan-section-title">尚未明确的问题</div>
          <ul className="tight-list">{plan.gaps.slice(0, 6).map((g: string, i: number) => <li key={i}>{g}</li>)}</ul>
        </div>
      )}
      {run.validation?.issues?.length ? (
        <div className="notice warn"><Icon name="alert" size={15} />
          <div>{run.validation.issues.slice(0, 4).map((x: any) => `${x.path}: ${x.message}`).join("；")}</div>
        </div>
      ) : null}
    </div>
  );
}

export function DefinitionStep(props: DefinitionStepProps) {
  const {
    data, protocol, setProtocol, templates, mode, setMode, name, setName,
    instructions, setInstructions, planRun, planning, onGenerate, onApplyPlan,
    importFiles, setImportFiles, repoPath, setRepoPath, importPreview, importBusy,
    onImportPreview, onImportApply, onTypeChange, saving, onSave, onNext, error,
  } = props;
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [fileError, setFileError] = useState("");
  const definition = protocol.definition;
  const harnesses = data.capabilities.harnesses;
  const verified = harnesses.filter((h) => h.verified_transports.length > 0);
  const [provider, setProvider] = useState<string>(verified[0]?.provider || "");
  const setDef = (patch: Record<string, any>) => setProtocol({ ...protocol, definition: { ...definition, ...patch } });

  const readFiles = async (list: FileList | null) => {
    if (!list) return;
    const next: { filename: string; content: string }[] = [];
    for (const file of Array.from(list)) {
      if (file.size > 1024 * 1024) {
        setFileError(`${file.name} 超过 1MB，未加入预览。`);
        continue;
      }
      const text = await file.text();
      next.push({ filename: file.name, content: text });
    }
    setFileError("");
    setImportFiles([...importFiles, ...next]);
  };

  return (
    <div className="builder-step">
      <Card title="创建方式" subtitle="三种模式共用同一套研究协议、预检与权限边界。">
        <div className="mode-grid">
          {MODES.map((m) => (
            <button key={m.key} className={`mode-card ${mode === m.key ? "active" : ""}`} onClick={() => setMode(m.key)}>
              <span className="mode-icon"><Icon name={m.icon} size={20} /></span>
              <strong>{m.label}</strong>
              <span>{m.desc}</span>
            </button>
          ))}
        </div>
      </Card>

      <Card title="研究类型" subtitle="研究类型决定默认指标、评估器与执行资源；切换后可在下一步继续编辑。">
        <div className="template-grid">
          {templates.map((t) => (
            <button key={t.key} className={`template-card ${protocol.research_type === t.key ? "active" : ""}`}
              onClick={() => onTypeChange(t.key)}>
              <div className="row between">
                <strong>{t.label}</strong>
                <Pill tone={t.execution_profile === "gpu_intensive" ? "bad" : t.execution_profile === "harness_intensive" ? "warn" : "info"}>
                  {t.execution_profile === "gpu_intensive" ? "GPU" : t.execution_profile === "harness_intensive" ? "Harness" : "CPU"}
                </Pill>
              </div>
              <span>{t.short}</span>
              <span className="muted tiny">{t.recommended_harness}</span>
            </button>
          ))}
        </div>
      </Card>

      <Card title="研究定义" subtitle="这些字段会写入 program.md 与研究协议。">
        <div className="form grid-form">
          <label className="span2">项目名称
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="例如：支持工单路由规则优化" />
          </label>
          <label className="span2">研究问题
            <textarea rows={2} value={definition.question} onChange={(e) => setDef({ question: e.target.value })}
              placeholder="要回答的可检验问题，例如：在固定数据划分上，关键词规则变异能否把 macro-F1 提升至少 0.01？" />
          </label>
          <label className="span2">研究背景
            <textarea rows={3} value={definition.background} onChange={(e) => setDef({ background: e.target.value })}
              placeholder="为什么做这项研究、当前系统与痛点、已有约束。" />
          </label>
          <label className="span2">研究目标（每行一个）
            <textarea rows={3} value={asText(definition.objectives)} onChange={(e) => setDef({ objectives: lines(e.target.value) })}
              placeholder={"提升主指标至少 0.01\n保持硬约束不被违反"} />
          </label>
          <label>工作区（相对路径）
            <input value={definition.workspace} onChange={(e) => setDef({ workspace: e.target.value })}
              placeholder="留空则使用 runs/workspaces/<project>/repo" />
          </label>
          <label>预期交付物（每行一个）
            <textarea rows={3} value={asText(definition.deliverables)} onChange={(e) => setDef({ deliverables: lines(e.target.value) })} />
          </label>
        </div>
      </Card>

      {mode === "ai" && (
        <Card title="AI 研究规划" subtitle="Harness 路径会创建真实任务；规则模板路径不调用模型，会在结果中明确标注。">
          <div className="form">
            <label>补充要求（可多轮调整）
              <textarea rows={2} value={instructions} onChange={(e) => setInstructions(e.target.value)}
                placeholder="例如：优先验证低延迟方案；不要使用未授权数据；关注弱类别 F1。" />
            </label>
            <div className="row gap wrap">
              <label className="inline-field">Harness
                <select value={provider} onChange={(e) => setProvider(e.target.value)}>
                  <option value="">自动选择已验证通道</option>
                  {harnesses.map((h) => (
                    <option key={h.provider} value={h.provider} disabled={!h.verified_transports.length}>
                      {h.display_name} {h.verified_transports.length ? `（已验证 ${h.verified_transports.join("/")}）` : "（未验证）"}
                    </option>
                  ))}
                </select>
              </label>
              <button className="btn btn-primary" disabled={planning || !definition.question.trim()} onClick={() => onGenerate("harness", provider || undefined)}>
                {planning ? <span className="spin small" /> : <Icon name="agents" size={15} />} 用已验证 Harness 生成
              </button>
              <button className="btn btn-subtle" disabled={planning || !definition.question.trim()} onClick={() => onGenerate("deterministic")}>
                {planning ? <span className="spin small" /> : <Icon name="spark" size={15} />} 规则模板草案
              </button>
            </div>
            {!verified.length && (
              <div className="notice warn"><Icon name="alert" size={15} />
                <div>当前没有已验证的 Harness 传输通道。你仍可生成规则模板草案；Harness 任务会保留草稿并明确阻塞原因。</div>
              </div>
            )}
            {planRun ? <PlanPanel run={planRun} onApply={onApplyPlan} busy={planning} /> : (
              <Empty title="还没有研究方案" hint="填写研究问题后生成草案；所有假设、指标与资源都可以在下一步手工调整。" icon="spark" />
            )}
          </div>
        </Card>
      )}

      {mode === "import" && (
        <Card title="导入研究资料" subtitle="支持 program.md / research.yaml / evaluation_spec.yaml / dataset_manifest.json / 仓库路径。解析不会执行仓库代码。">
          <div className="form">
            <label className="dropzone" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); readFiles(e.dataTransfer.files); }}>
              <input ref={fileRef} type="file" multiple accept=".md,.markdown,.yaml,.yml,.json,.txt" hidden
                onChange={(e) => readFiles(e.target.files)} />
              <Icon name="download" size={22} />
              <strong>点击选择或拖入文件</strong>
              <span>单个文件 ≤ 1MB，总计 ≤ 4MB；PDF/二进制文件暂不解析。</span>
            </label>
            {fileError && <div className="notice bad"><Icon name="alert" size={15} /><div>{fileError}</div></div>}
            {!!importFiles.length && (
              <div className="chip-row">
                {importFiles.map((f, i) => (
                  <span key={`${f.filename}-${i}`} className="chip">
                    {f.filename}
                    <button className="chip-x" onClick={() => setImportFiles(importFiles.filter((_, j) => j !== i))} aria-label="移除">×</button>
                  </span>
                ))}
              </div>
            )}
            <label>已有代码仓库路径（可选）
              <input value={repoPath} onChange={(e) => setRepoPath(e.target.value)} placeholder="例如：projects/example_cpu" />
            </label>
            <div className="row gap wrap">
              <button className="btn btn-subtle" disabled={!importFiles.length || importBusy} onClick={onImportPreview}>
                {importBusy ? <span className="spin small" /> : <Icon name="search" size={15} />} 解析并预览
              </button>
              {importPreview && (
                <button className="btn btn-primary" disabled={importBusy} onClick={onImportApply}>
                  {importBusy ? <span className="spin small" /> : <Icon name="check" size={15} />} 使用导入配置
                </button>
              )}
            </div>
            {importPreview && (
              <div className="import-preview">
                <div className="row gap wrap">
                  <Pill tone="info">{importPreview.import?.research_type}</Pill>
                  <Pill tone="muted">{importPreview.import?.summary?.files} 个文件</Pill>
                  <Pill tone="muted">{importPreview.import?.summary?.metrics} 个指标</Pill>
                  <Pill tone={importPreview.validation?.valid ? "ok" : "bad"}>{importPreview.validation?.valid ? "结构有效" : "存在结构错误"}</Pill>
                </div>
                {!!importPreview.import?.warnings?.length && (
                  <div className="notice warn"><Icon name="alert" size={15} />
                    <div>{importPreview.import.warnings.slice(0, 5).map((w: string, i: number) => <div key={i}>· {w}</div>)}</div>
                  </div>
                )}
                {!!importPreview.import?.conflicts?.length && (
                  <div className="notice warn"><Icon name="alert" size={15} />
                    <div>{importPreview.import.conflicts.length} 个字段冲突；已按 research.yaml &gt; evaluation_spec.yaml &gt; program.md 的优先级解析。
                      <ul className="tight-list">{importPreview.import.conflicts.slice(0, 5).map((c: any, i: number) => <li key={i}>{c.path}: {String(c.values?.[0])} → {String(c.values?.[1])}</li>)}</ul>
                    </div>
                  </div>
                )}
                {!!importPreview.import?.missing?.length && <div className="muted small">缺失字段：{importPreview.import.missing.join("、")}</div>}
                {importPreview.validation?.errors?.length ? (
                  <div className="notice bad"><Icon name="alert" size={15} />
                    <div>{importPreview.validation.errors.slice(0, 6).map((e: any) => `${e.path}: ${e.message}`).join("；")}</div>
                  </div>
                ) : null}
              </div>
            )}
          </div>
        </Card>
      )}

      {mode === "expert" && (
        <div className="notice"><Icon name="settings" size={15} />
          <div>专家模式跳过 Planner；直接进入协议设计。所有字段与 AI 模式完全一致，最终仍必须通过 Preflight Check。</div>
        </div>
      )}

      {error ? (
        <div className="notice bad"><Icon name="alert" size={16} />
          <div>
            {errText(error)}
            {issueFrom(error).slice(0, 3).map((x, i) => <div key={i} className="tiny">{x.path}: {x.message}</div>)}
          </div>
        </div>
      ) : null}

      <div className="builder-foot">
        <button className="btn btn-ghost" disabled={saving} onClick={onSave}>{saving ? <span className="spin small" /> : null}保存草稿</button>
        <button className="btn btn-primary" disabled={saving} onClick={onNext}>下一步：研究协议 <Icon name="chevron" size={15} /></button>
      </div>
    </div>
  );
}