import React, { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, patch, post } from "../api";
import type { BuilderData, PlannerRun, PreflightReport, ResearchTemplate } from "../types";
import { Button, Card, ErrorBox, Pill, Spinner, StatePill, useToast } from "../components/ui";
import { Icon } from "../components/Icon";
import { DefinitionStep } from "../components/builder/DefinitionStep";
import { ImportWorkbench } from "../components/builder/ImportWorkbench";
import { ProtocolStep } from "../components/builder/ProtocolStep";
import { ResourcesStep } from "../components/builder/ResourcesStep";
import { ReviewStep } from "../components/builder/ReviewStep";
import { errText, issueFrom } from "../components/builder/shared";

const STEPS = [
  { key: 1, label: "研究定义", hint: "问题、目标、创建方式", icon: "projects" as const },
  { key: 2, label: "研究协议", hint: "假设、数据、评估", icon: "layers" as const },
  { key: 3, label: "资源预算", hint: "Harness、预算、停止条件", icon: "resources" as const },
  { key: 4, label: "审核与预检", hint: "冻结、预检、创建", icon: "shield" as const },
];

const MODE_LABEL: Record<string, string> = { ai: "AI 辅助", expert: "专家模式", import: "导入模式" };

function StartScreen({ templates }: { templates: ResearchTemplate[] }) {
  const navigate = useNavigate();
  const toast = useToast();
  const [name, setName] = useState("新建研究项目");
  const [type, setType] = useState("algorithm_optimization");
  const [mode, setMode] = useState<"ai" | "expert" | "import">("ai");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [importFiles, setImportFiles] = useState<{ filename: string; content: string }[]>([]);
  const [transfer, setTransfer] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const readFiles = async (list: FileList | null) => {
    if (!list) return;
    const next: { filename: string; content: string }[] = [];
    for (const file of Array.from(list)) {
      if (!/\.(md|markdown|txt|ya?ml|json)$/i.test(file.name)) {
        toast.push(`${file.name} 不是支持的 Markdown/YAML/JSON 文件`, "bad");
        continue;
      }
      if (file.size > 1024 * 1024) {
        toast.push(`${file.name} 超过 1MB 上限`, "bad");
        continue;
      }
      next.push({ filename: file.name, content: await file.text() });
    }
    setImportFiles(next);
    setError(null);
  };

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      if (mode === "import") {
        if (!importFiles.length) {
          toast.push("请先选择研究协议 Markdown 文件", "bad");
          return;
        }
        const first = importFiles.find((f) => /\.(md|markdown|txt)$/i.test(f.filename)) || importFiles[0];
        const stem = first.filename.replace(/\.[^.]+$/, "").slice(0, 120) || "导入的研究项目";
        const res = await post<any>("/api/builder/drafts", { name: stem, research_type: type, creation_mode: "import" });
        const pid = res.builder.project.id;
        await post(`/api/builder/${pid}/spec-import`, { files: importFiles, allow_external_transfer: transfer });
        navigate(`/projects/new/${pid}`);
        return;
      }
      const res = await post<any>("/api/builder/drafts", { name: name.trim() || "新建研究项目", research_type: type, creation_mode: mode });
      navigate(`/projects/new/${res.builder.project.id}`);
    } catch (e) {
      setError(e);
      toast.push(errText(e), "bad");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="page builder-start">
      <div className="builder-hero">
        <div className="eyebrow">RESEARCH PROJECT BUILDER · V3</div>
        <h1>上传研究协议，自动生成可审核的研究配置</h1>
        <p className="lede">导入模式只要求一份 Markdown。系统解析结构、提取字段、合并配置、校验量纲与资源，再让你只处理真正需要确认的事项。</p>
        <div className="hero-badges">
          <Pill tone="ok"><Icon name="shield" size={12} /> 受保护评估器</Pill>
          <Pill tone="info"><Icon name="spark" size={12} /> Markdown AST 解析</Pill>
          <Pill tone="warn"><Icon name="file" size={12} /> 字段来源行号</Pill>
          <Pill tone="muted"><Icon name="layers" size={12} /> 任意章节结构</Pill>
        </div>
      </div>

      <div className="start-grid">
        <Card title="创建方式" subtitle="可以随时在向导内切换。">
          <div className="mode-grid">
            {[
              { key: "ai", label: "AI 辅助", icon: "spark" as const, desc: "自然语言需求 → Planner 方案草案" },
              { key: "expert", label: "专家模式", icon: "settings" as const, desc: "完全手动配置所有研究参数" },
              { key: "import", label: "导入模式", icon: "download" as const, desc: "Markdown → 自动解析 → 审核确认" },
            ].map((m) => (
              <button key={m.key} className={`mode-card ${mode === m.key ? "active" : ""}`} onClick={() => setMode(m.key as any)}>
                <span className="mode-icon"><Icon name={m.icon} size={20} /></span>
                <strong>{m.label}</strong>
                <span>{m.desc}</span>
              </button>
            ))}
          </div>
        </Card>
        <Card title={mode === "import" ? "上传研究协议" : "开始"} subtitle={mode === "import" ? "导入模式先上传文件；研究名称与研究类型由文档自动识别。" : "先创建草稿，所有步骤都会持久化，随时可以恢复。"}>
          <div className="form">
            {mode === "import" ? (
              <>
                <label className="dropzone" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); void readFiles(e.dataTransfer.files); }}>
                  <input ref={inputRef} type="file" multiple accept=".md,.markdown,.txt,.yaml,.yml,.json" hidden
                    onChange={(e) => void readFiles(e.target.files)} />
                  <Icon name="download" size={22} />
                  <strong>点击选择或拖入 Markdown</strong>
                  <span>可附加 research.yaml / evaluation_spec.yaml / dataset_manifest.json；单文件 ≤ 1MB，总计 ≤ 4MB。</span>
                </label>
                {!!importFiles.length && (
                  <div className="chip-row">
                    {importFiles.map((f) => (
                      <span key={f.filename} className="chip"><Icon name="file" size={12} /> {f.filename}
                        <button className="chip-x" onClick={() => setImportFiles(importFiles.filter((x) => x.filename !== f.filename))} aria-label="移除">×</button>
                      </span>
                    ))}
                  </div>
                )}
                <label className="check-row">
                  <input type="checkbox" checked={transfer} onChange={(e) => setTransfer(e.target.checked)} />
                  <span>允许发送给已验证 Harness 做语义解析（默认关闭）</span>
                </label>
                <div className="notice"><Icon name="shield" size={15} />
                  <div>所有文档按不可信输入处理；不会执行代码块或命令。未审核确认前不会写入研究协议。</div>
                </div>
              </>
            ) : (
              <>
                <label>项目名称<input value={name} onChange={(e) => setName(e.target.value)} /></label>
                <label>研究类型
                  <select value={type} onChange={(e) => setType(e.target.value)}>
                    {templates.map((t) => <option key={t.key} value={t.key}>{t.label} — {t.short}</option>)}
                  </select>
                </label>
                <div className="notice"><Icon name="shield" size={15} />
                  <div>评估器与 Holdout 默认受保护。正式启动前必须通过 Preflight Check；未通过的项目只会保留草稿。</div>
                </div>
              </>
            )}
            {error ? <ErrorBox error={error} /> : null}
            <Button variant="primary" icon={mode === "import" ? "spark" : "play"} loading={busy} onClick={start}>
              {mode === "import" ? "创建并自动解析" : "创建研究草稿"}
            </Button>
          </div>
        </Card>
      </div>
    </div>
  );
}

function StepRail({ current, maxStep, onSelect }: { current: number; maxStep: number; onSelect: (n: number) => void }) {
  return (
    <aside className="step-rail">
      {STEPS.map((s) => {
        const done = s.key < current;
        const active = s.key === current;
        return (
          <button key={s.key} className={`step-item ${active ? "active" : ""} ${done ? "done" : ""} ${s.key > maxStep ? "future" : ""}`}
            onClick={() => onSelect(s.key)}>
            <span className="step-num">{done ? <Icon name="check" size={13} /> : s.key}</span>
            <span className="step-text"><strong>{s.label}</strong><small>{s.hint}</small></span>
          </button>
        );
      })}
      <div className="step-rail-foot">
        <Icon name="lock" size={13} />
        <span>协议冻结后只读</span>
      </div>
    </aside>
  );
}

function BuilderWizard({ id, templates }: { id: string; templates: ResearchTemplate[] }) {
  const navigate = useNavigate();
  const qc = useQueryClient();
  const toast = useToast();
  const query = useQuery({ queryKey: ["builder", id], queryFn: () => api<{ builder: BuilderData }>(`/api/builder/${id}`), refetchOnWindowFocus: false });
  const [protocol, setProtocol] = useState<any>(null);
  const [resources, setResources] = useState<any>(null);
  const [name, setName] = useState("");
  const [mode, setMode] = useState("ai");
  const [step, setStep] = useState(1);
  const [maxStep, setMaxStep] = useState(1);
  const [planRun, setPlanRun] = useState<PlannerRun | null>(null);
  const [planning, setPlanning] = useState(false);
  const [instructions, setInstructions] = useState("");
  const [importFiles, setImportFiles] = useState<{ filename: string; content: string }[]>([]);
  const [repoPath, setRepoPath] = useState("");
  const [importPreview, setImportPreview] = useState<any | null>(null);
  const [importBusy, setImportBusy] = useState(false);
  const [preflight, setPreflight] = useState<PreflightReport>({});
  const [preflightBusy, setPreflightBusy] = useState(false);
  const [finalizing, setFinalizing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const initialized = useRef("");

  const data = query.data?.builder;

  useEffect(() => {
    if (!data || initialized.current === data.project.id) return;
    initialized.current = data.project.id;
    setProtocol(data.protocol);
    setResources(data.resources);
    setName(data.project.name);
    setMode(data.project.creation_mode || data.builder?.mode || "ai");
    const s = Number(data.builder?.step || 1);
    setStep(s >= 1 && s <= 4 ? s : 1);
    setMaxStep(Math.max(1, Math.min(4, Number(data.builder?.step || 1))));
    setPreflight(data.preflight || {});
    const latest = data.planner_runs?.[0];
    if (latest) setPlanRun(latest);
  }, [data]);

  useEffect(() => {
    if (!planRun || !["queued", "waiting_for_harness"].includes(planRun.state)) return;
    const timer = window.setInterval(async () => {
      try {
        const res = await api<{ run: PlannerRun }>(`/api/builder/${id}/planner/${planRun.id}`);
        setPlanRun(res.run);
        if (!["queued", "waiting_for_harness"].includes(res.run.state)) {
          window.clearInterval(timer);
          if (res.run.state === "completed") toast.push("研究方案已生成，可审核并应用", "ok");
          if (res.run.state === "blocked" || res.run.state === "invalid") toast.push(res.run.error || "规划通道不可用", "info");
        }
      } catch {
        window.clearInterval(timer);
      }
    }, 2500);
    return () => window.clearInterval(timer);
  }, [planRun?.id, planRun?.state, id, toast]);

  if (query.isLoading) return <div className="page"><Spinner label="正在加载研究构建器" /></div>;
  if (query.error) return <div className="page"><ErrorBox error={query.error} /></div>;
  if (!data || !protocol || !resources) return <div className="page"><Spinner label="准备构建器" /></div>;

  const frozen = Boolean(data.project.protocol_frozen_at);
  if (frozen) {
    return (
      <div className="page">
        <Card title="研究协议已冻结" subtitle={`版本 v${data.project.protocol_version} · ${data.project.protocol_hash?.slice(0, 16) || ""}…`}>
          <div className="notice"><Icon name="lock" size={16} />
            <div>该项目的协议与评估器已冻结，不能在此继续编辑。研究工件、预检结果与实验记录可在项目工作区查看。</div>
          </div>
          <div className="row gap mt16">
            <Button variant="primary" icon="projects" onClick={() => navigate(`/projects/${id}?tab=protocol`)}>打开项目工作区</Button>
            <Button variant="ghost" icon="arrow-left" onClick={() => navigate("/projects")}>返回项目列表</Button>
          </div>
        </Card>
      </div>
    );
  }
  const save = async (nextStep?: number): Promise<boolean> => {
    setSaving(true);
    setError(null);
    try {
      const res = await patch<any>(`/api/builder/${id}`, {
        name: name.trim() || "未命名研究项目",
        description: data.project.description,
        protocol,
        definition: protocol.definition,
        resources,
        creation_mode: mode,
        builder: { step: nextStep ?? step, mode, updated_at: new Date().toISOString() },
      });
      const next = res.builder as BuilderData;
      setProtocol(next.protocol);
      setResources(next.resources);
      setName(next.project.name);
      setPreflight(next.preflight || {});
      qc.setQueryData(["builder", id], { builder: next });
      qc.invalidateQueries({ queryKey: ["projects"] });
      return true;
    } catch (e) {
      setError(e);
      toast.push(errText(e), "bad");
      return false;
    } finally {
      setSaving(false);
    }
  };

  const goStep = async (n: number) => {
    if (n > step) {
      const ok = await save(n);
      if (!ok) return;
      setMaxStep((m) => Math.max(m, n));
    }
    setStep(n);
  };

  const changeType = async (type: string) => {
    try {
      const res = await api<any>(`/api/research/schema?type=${encodeURIComponent(type)}`);
      const defaults = res.defaults;
      const kept = protocol.definition;
      const next = { ...defaults.protocol, definition: { ...defaults.protocol.definition, ...kept } };
      next.research_type = type;
      setProtocol(next);
      setResources(defaults.resources);
      toast.push("已加载该研究类型的默认协议，请确认指标与资源", "ok");
    } catch (e) {
      toast.push(errText(e), "bad");
    }
  };

  const generate = async (planMode: "harness" | "deterministic", provider?: string) => {
    setPlanning(true);
    setError(null);
    try {
      const saved = await save();
      if (!saved) return;
      const res = await post<any>(`/api/builder/${id}/planner`, {
        mode: planMode, provider: provider || null, instructions,
      });
      setPlanRun(res.run);
      if (res.run?.state === "completed") toast.push("研究方案已生成，可审核并应用", "ok");
      if (res.run?.state === "blocked") toast.push(res.run.error || "Harness 通道不可用，草稿已保留", "info");
    } catch (e) {
      setError(e);
      toast.push(errText(e), "bad");
    } finally {
      setPlanning(false);
    }
  };

  const applyPlan = async (runId: string) => {
    setPlanning(true);
    try {
      const res = await post<any>(`/api/builder/${id}/planner/${runId}/apply`);
      setProtocol(res.builder.protocol);
      setResources(res.builder.resources);
      setPlanRun(res.builder.planner_runs?.[0] || planRun);
      qc.setQueryData(["builder", id], { builder: res.builder });
      setStep(2);
      setMaxStep((m) => Math.max(m, 2));
      toast.push("研究方案已应用到协议草案", "ok");
    } catch (e) {
      setError(e);
      toast.push(errText(e), "bad");
    } finally {
      setPlanning(false);
    }
  };

  const importConfirmed = (next: BuilderData) => {
    setProtocol(next.protocol);
    setResources(next.resources);
    setName(next.project.name);
    setPreflight(next.preflight || {});
    qc.setQueryData(["builder", id], { builder: next });
    qc.invalidateQueries({ queryKey: ["projects"] });
    setStep(2);
    setMaxStep(4);
  };

  const previewImport = async () => {
    setImportBusy(true);
    setError(null);
    try {
      const res = await post<any>(`/api/builder/${id}/import/preview`, {
        files: importFiles, repo_path: repoPath || null, research_type: protocol.research_type,
      });
      setImportPreview(res);
    } catch (e) {
      setError(e);
      toast.push(errText(e), "bad");
    } finally {
      setImportBusy(false);
    }
  };

  const applyImport = async () => {
    setImportBusy(true);
    setError(null);
    try {
      const res = await post<any>(`/api/builder/${id}/import/apply`, {
        files: importFiles, repo_path: repoPath || null, research_type: protocol.research_type, apply_name: true,
      });
      const next = res.builder as BuilderData;
      setProtocol(next.protocol);
      setResources(next.resources);
      setName(next.project.name);
      qc.setQueryData(["builder", id], { builder: next });
      setStep(2);
      setMaxStep((m) => Math.max(m, 2));
      toast.push("导入配置已应用，请审核研究协议", "ok");
    } catch (e) {
      setError(e);
      toast.push(errText(e), "bad");
    } finally {
      setImportBusy(false);
    }
  };

  const runPreflight = async () => {
    setPreflightBusy(true);
    setError(null);
    try {
      const saved = await save();
      if (!saved) return;
      const res = await post<any>(`/api/builder/${id}/preflight`);
      setPreflight(res.report);
      const next = res.builder as BuilderData;
      if (next?.protocol) {
        setProtocol(next.protocol);
        setResources(next.resources);
        setPreflight(next.preflight || res.report);
        qc.setQueryData(["builder", id], { builder: next });
      }
      if (res.report?.passed) toast.push("预检通过，可以冻结协议", "ok");
      else {
        const first = res.report?.blocking?.[0];
        toast.push(`预检未通过${first ? `：${first.detail}` : ""}`, "info");
      }
    } catch (e) {
      setError(e);
      toast.push(errText(e), "bad");
    } finally {
      setPreflightBusy(false);
    }
  };

  const finalize = async () => {
    setFinalizing(true);
    setError(null);
    try {
      const saved = await save();
      if (!saved) return;
      const res = await post<any>(`/api/builder/${id}/finalize`);
      setPreflight(res.result.preflight);
      qc.setQueryData(["builder", id], { builder: res.builder });
      setProtocol(res.builder.protocol);
      setResources(res.builder.resources);
      if (res.result.state === "READY") {
        toast.push("研究协议已冻结，准备完成，可以启动正式研究", "ok");
        navigate(`/projects/${id}?tab=protocol`);
      } else {
        toast.push("预检未通过：项目已以 BLOCKED 状态保留草稿", "info");
        setMaxStep(4);
        setStep(4);
      }
    } catch (e) {
      setError(e);
      const issues = issueFrom(e);
      toast.push(issues[0] ? `${issues[0].path}: ${issues[0].message}` : errText(e), "bad");
    } finally {
      setFinalizing(false);
    }
  };

  const stepProps = { data, protocol, resources, setProtocol, setResources, saving };

  return (
    <div className="page builder-page">
      <div className="builder-topbar">
        <div className="row gap">
          <button className="icon-btn" onClick={() => navigate("/projects")} aria-label="返回项目"><Icon name="arrow-left" size={18} /></button>
          <div>
            <div className="row gap wrap">
              <h1>{name}</h1>
              <StatePill state={data.project.state} />
              <Pill tone="muted">{MODE_LABEL[mode] || mode}</Pill>
              {frozen && <Pill tone="ok"><Icon name="lock" size={12} /> 已冻结</Pill>}
            </div>
            <p className="muted small">草稿会自动保存在数据库；可随时离开并恢复。协议冻结后只读。</p>
          </div>
        </div>
        <div className="row gap">
          {data.project.protocol_hash && <span className="mono tiny muted">{data.project.protocol_hash.slice(0, 12)}…</span>}
          <Button variant="ghost" icon="refresh" onClick={() => query.refetch()}>刷新</Button>
        </div>
      </div>

      <div className="builder-shell">
        <StepRail current={step} maxStep={Math.max(maxStep, step)} onSelect={(n) => setStep(n)} />
        <div className="builder-main">
          {frozen && (
            <div className="notice"><Icon name="lock" size={16} />
              <div>协议已冻结（v{data.project.protocol_version}）。研究工件与预检结果可查看；如需修改，请新建项目或分支。</div>
            </div>
          )}
          {step === 1 && mode === "import" && (
            <div className="builder-step">
              <div className="import-mode-bar">
                <div className="row gap wrap">
                  <Pill tone="info"><Icon name="download" size={12} /> 导入模式</Pill>
                  <span className="small muted">上传 Markdown → 自动解析 → 字段审核 → 确认后填充研究协议</span>
                </div>
                <Button variant="ghost" icon="settings" onClick={() => setMode("expert")}>改用手动配置</Button>
              </div>
              <ImportWorkbench
                projectId={id}
                saving={saving}
                onSave={async () => { await save(); }}
                onConfirmed={importConfirmed}
              />
            </div>
          )}
          {step === 1 && mode !== "import" && (
            <DefinitionStep
              {...stepProps}
              templates={templates}
              mode={mode}
              setMode={setMode}
              name={name}
              setName={setName}
              instructions={instructions}
              setInstructions={setInstructions}
              planRun={planRun}
              planning={planning}
              onGenerate={generate}
              onApplyPlan={applyPlan}
              importFiles={importFiles}
              setImportFiles={setImportFiles}
              repoPath={repoPath}
              setRepoPath={setRepoPath}
              importPreview={importPreview}
              importBusy={importBusy}
              onImportPreview={previewImport}
              onImportApply={applyImport}
              onTypeChange={changeType}
              onSave={async () => { await save(); }}
              onNext={() => goStep(2)}
              error={error}
            />
          )}
          {step === 2 && (
            <ProtocolStep {...stepProps} onBack={() => goStep(1)} onNext={() => goStep(3)} onSave={async () => { await save(); }} />
          )}
          {step === 3 && (
            <ResourcesStep {...stepProps} onBack={() => goStep(2)} onNext={() => goStep(4)} onSave={async () => { await save(); }} />
          )}
          {step === 4 && (
            <ReviewStep
              {...stepProps}
              preflight={preflight}
              preflightBusy={preflightBusy}
              finalizing={finalizing}
              onPreflight={runPreflight}
              onFinalize={finalize}
              onBack={() => goStep(3)}
              onSave={async () => { await save(); }}
              error={error}
              frozen={frozen}
            />
          )}
        </div>
      </div>
    </div>
  );
}

export function ProjectBuilderPage() {
  const { id } = useParams();
  const templates = useQuery({ queryKey: ["research-templates"], queryFn: () => api<any>("/api/research/templates") });
  if (templates.isLoading) return <div className="page"><Spinner label="加载研究模板" /></div>;
  if (templates.error) return <div className="page"><ErrorBox error={templates.error} /></div>;
  if (id) return <BuilderWizard id={id} templates={templates.data?.types || []} />;
  return <StartScreen templates={templates.data?.types || []} />;
}