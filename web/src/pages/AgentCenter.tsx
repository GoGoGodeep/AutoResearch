import React, { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, fmt, post } from "../api";
import { capabilityLabel, capabilityStatusLabel, roleLabel, stateLabel } from "../i18n";
import type { Harness, Task } from "../types";
import { Icon } from "../components/Icon";
import { Button, Card, CopyButton, Empty, ErrorBox, Modal, Pill, Spinner, StatePill, useToast } from "../components/ui";

const capTone: Record<string, string> = { verified: "ok", unverified: "warn", unsupported: "muted", blocked: "bad" };
const MODE_LABELS: Record<string, string> = {
  "discover": "自动探测",
  "file/mcp pull (candidate)": "文件 / MCP 领取（候选）",
  "mcp pull / file handoff (candidate)": "MCP 领取 / 文件交接（候选）",
  "file handoff / task mode (candidate)": "文件交接 / 任务模式（候选）",
};

export function AgentCenterPage() {
  const qc = useQueryClient();
  const toast = useToast();
  const [testProvider, setTestProvider] = useState<string | null>(null);
  const [importTask, setImportTask] = useState<Task | null>(null);
  const [filter, setFilter] = useState("all");
  const harnesses = useQuery({ queryKey: ["harnesses"], queryFn: () => api<any>("/api/harnesses") });
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: () => api<any>("/api/tasks?limit=200") });
  const bridge = useQuery({ queryKey: ["bridge"], queryFn: () => api<any>("/api/bridge/status") });
  const discover = useMutation({
    mutationFn: () => post<any>("/api/harnesses/discover"),
    onSuccess: () => { toast.push("Harness discovery refreshed", "ok"); qc.invalidateQueries(); },
    onError: (e) => toast.push(e instanceof Error ? e.message : "discovery failed", "bad"),
  });
  const cancel = useMutation({
    mutationFn: (id: string) => post(`/api/tasks/${id}/cancel`),
    onSuccess: () => { toast.push("Task cancelled locally; external work may continue", "info"); qc.invalidateQueries(); },
  });

  if (harnesses.isLoading) return <div className="page"><Spinner label="正在加载 Harness 注册表" /></div>;
  if (harnesses.error) return <div className="page"><ErrorBox error={harnesses.error} /></div>;
  const hs: Harness[] = harnesses.data?.harnesses || [];
  const taskRows: Task[] = (tasks.data?.tasks || []).filter((t: Task) => filter === "all" || t.state === filter);
  const caps = Object.keys(hs[0]?.capabilities?.capabilities || {});

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">三端 Harness 控制</div>
          <h1>智能体中心</h1>
          <p className="lede">安装事实已实测；MCP 领取以真实往返为准，自动触发与 Token 计量在验证前保持未验证。</p>
        </div>
        <div className="row gap">
          <Button icon="refresh" loading={discover.isPending} onClick={() => discover.mutate()}>重新探测</Button>
          <Pill tone="warn" dot>尚无已验证自动触发</Pill>
        </div>
      </div>

      <div className="harness-grid">
        {hs.map((h) => {
          const c = h.capabilities?.capabilities || {};
          return (
            <div key={h.provider} className="harness-card">
              <div className="harness-head">
                <div className="harness-badge"><Icon name="agents" size={20} /></div>
                <div>
                  <h3>{h.display_name}</h3>
                  <div className="muted small mono">{h.provider} · v{h.version || "?"}</div>
                </div>
                <Pill tone={h.process_running ? "ok" : "muted"} dot>{h.process_running ? "运行中" : "离线"}</Pill>
              </div>
              <div className="harness-body">
                <div className="kv"><span>模式</span><strong className="small">{MODE_LABELS[h.mode] || h.mode}</strong></div>
                <div className="kv"><span>安装位置</span><span className="mono tiny truncate" title={h.install_path || ""}>{h.install_path || "未找到"}</span></div>
                <div className="kv"><span>桥接服务</span><Pill tone="ok">在线</Pill></div>
                <div className="kv"><span>外部触发</span><Pill tone="warn">未验证</Pill></div>
                <div className="kv"><span>MCP 领取</span><Pill tone={c.mcp_pull?.status === "verified" ? "ok" : "warn"}>{c.mcp_pull?.status === "verified" ? "已验证" : "未验证"}</Pill></div>
                <div className="harness-caps">
                  {Object.entries(c).slice(0, 6).map(([k, v]: any) => (
                    <span key={k} className={`cap ${capTone[v.status] || "muted"}`} title={v.evidence}>{capabilityLabel(k)}</span>
                  ))}
                </div>
                <div className="harness-tasks">
                  {Object.entries(h.task_counts || {}).length ? Object.entries(h.task_counts).map(([k, v]) => <span key={k} className="small muted">{stateLabel(k)} <b className="mono">{v}</b></span>) : <span className="small muted">暂无任务</span>}
                </div>
              </div>
              <div className="harness-foot">
                <Button size="sm" icon="zap" onClick={() => setTestProvider(h.provider)}>测试往返</Button>
                <span className="muted tiny">最近 {h.last_event ? fmt.ago(h.last_event.ts) : "从未"}</span>
              </div>
            </div>
          );
        })}
      </div>

      <div className="grid two-one">
        <Card title="能力矩阵" subtitle="已验证 = 本机直接执行过 · 未验证 = 默认禁用" flush>
          <div className="table-wrap">
            <table className="table capability-table">
              <thead><tr><th>能力</th>{hs.map((h) => <th key={h.provider}>{h.display_name}</th>)}</tr></thead>
              <tbody>
                {caps.map((cap) => (
                  <tr key={cap}>
                    <td className="small">{capabilityLabel(cap)}</td>
                    {hs.map((h) => {
                      const v = h.capabilities?.capabilities?.[cap];
                      return <td key={h.provider}><Pill tone={capTone[v?.status] || "muted"}>{capabilityStatusLabel(v?.status)}</Pill></td>;
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
        <Card title="桥接状态" subtitle="MCP 领取 + 文件交接，独立于管理 API">
          <div className="kv-list">
            {(bridge.data?.bridge || []).map((b: any) => (
              <div className="kv" key={b.project_id}><span className="truncate">{b.name}</span><strong className="mono small">收件 {b.inbox} · 发件 {b.outbox}</strong></div>
            ))}
            {!bridge.data?.bridge?.length && <div className="muted small">没有项目。</div>}
          </div>
          <div className="notice mt16"><Icon name="terminal" size={15} />
            <div>
              <div className="strong">MCP stdio</div>
              <div className="mono tiny">python -m auto_research.bridge.mcp_stdio</div>
              <div className="muted small mt6">先创建 Worker Token，再把 <code>integrations/&lt;provider&gt;/mcp_config.example.json</code> 导入客户端。</div>
            </div>
          </div>
          <div className="row gap mt12"><CopyButton text={"python -m auto_research.bridge.mcp_stdio"} label="复制命令" /></div>
        </Card>
      </div>

      <Card title="任务队列" subtitle="在真实领取并建立租约前，任务不会显示为运行中"
        action={<select value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="all">全部状态</option>
          {["QUEUED", "WAITING_FOR_HARNESS", "CLAIMED", "COMPLETED", "FAILED", "CANCELLED", "NEEDS_REVIEW"].map((s) => <option key={s} value={s}>{stateLabel(s)}</option>)}
        </select>} flush>
        {taskRows.length ? (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>任务</th><th>端</th><th>角色</th><th>状态</th><th>尝试</th><th>目标</th><th>创建时间</th><th /></tr></thead>
              <tbody>
                {taskRows.map((t) => (
                  <tr key={t.id}>
                    <td className="mono small">{t.id}</td>
                    <td className="small">{t.assigned_worker_id}</td>
                    <td className="small">{roleLabel(t.role)}</td>
                    <td><TaskPill state={t.state} /></td>
                    <td className="mono">{t.attempts}</td>
                    <td className="truncate small" style={{ maxWidth: 340 }}>{t.objective}</td>
                    <td className="muted small">{fmt.ago(t.created_at)}</td>
                    <td>
                      <div className="row gap">
                        {["WAITING_FOR_HARNESS", "QUEUED", "CLAIMED"].includes(t.state) && <Button size="sm" variant="ghost" icon="download" onClick={() => setImportTask(t)}>导入</Button>}
                        {!["COMPLETED", "CANCELLED", "FAILED"].includes(t.state) && <Button size="sm" variant="ghost" icon="x" onClick={() => cancel.mutate(t.id)}>取消</Button>}
                        {t.state === "COMPLETED" && <span className="ok small">完成</span>}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <div className="pad"><Empty title="没有任务" hint="创建一个测试往返任务来验证 Harness，或等待项目请求工作。" icon="agents" /></div>}
      </Card>

      <Card title="接入说明" subtitle="桌面端必须由用户自行配置；本实验室不会向客户端注入内容">
        <div className="grid three">
          {hs.map((h) => (
            <div key={h.provider} className="conn-note">
              <div className="row between"><strong>{h.display_name}</strong><Pill tone={h.capabilities?.capabilities?.mcp_pull?.status === "verified" ? "ok" : "warn"}>{h.capabilities?.capabilities?.mcp_pull?.status === "verified" ? "MCP 已验证" : "待验证"}</Pill></div>
              <p className="small muted">1. 为 <code>{h.provider}</code> 创建 Worker Token。<br />2. 导入 MCP 配置或打开桥接工作区。<br />3. 执行一次测试往返；只有 nonce 匹配才会标记为已验证。</p>
            </div>
          ))}
        </div>
      </Card>

      {testProvider && <TestTaskModal provider={testProvider} onClose={() => setTestProvider(null)} />}
      {importTask && <ImportResultModal task={importTask} onClose={() => setImportTask(null)} />}
    </div>
  );
}

function TaskPill({ state }: { state: string }) {
  const tone = state === "COMPLETED" ? "ok" : state === "FAILED" ? "bad" : state === "CANCELLED" ? "muted" : "warn";
  return <Pill tone={tone}>{stateLabel(state)}</Pill>;
}

function TestTaskModal({ provider, onClose }: { provider: string; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [created, setCreated] = useState<any>(null);
  const [resultText, setResultText] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [verification, setVerification] = useState<any>(null);
  const create = useMutation({
    mutationFn: () => post<any>(`/api/harnesses/${provider}/test-task`, { mode: "manual" }),
    onSuccess: (res) => { setCreated(res); qc.invalidateQueries(); },
    onError: (e) => setError(e),
  });
  const submit = async () => {
    try {
      const parsed = JSON.parse(resultText);
      const res = await post<any>(`/api/tasks/${created.task_id}/import-result`, { result: parsed });
      setVerification({ ...res, expected: created.nonce, got: parsed.structured_result?.nonce });
      toast.push("Result imported", "ok");
      qc.invalidateQueries();
    } catch (e) { setError(e); }
  };
  return (
    <Modal open onClose={onClose} title={`Test round-trip · ${provider}`} wide
      footer={<><Button variant="ghost" onClick={onClose}>关闭</Button>
        {!created ? <Button variant="primary" icon="zap" loading={create.isPending} onClick={() => { setError(null); create.mutate(); }}>创建测试任务</Button> :
          <Button variant="primary" icon="send" disabled={!resultText.trim()} onClick={submit}>导入结果</Button>}</>}>
      <div className="stack">
        <div className="notice"><Icon name="shield" size={15} />
          <div>这会创建一个真实任务。只有返回的 <code>structured_result.nonce</code> 与生成值一致才算通过；仅仅操作了客户端界面不算通过。</div>
        </div>
        {!created && <div className="empty"><div className="empty-icon"><Icon name="terminal" size={24} /></div><div className="empty-title">创建最小连通性自检</div><div className="empty-hint">任务只要求桌面智能体返回一个 nonce 后退出：不做研究、不调用工具、不循环。</div></div>}
        {created && (
          <>
            <div className="metric-grid compact">
              <div className="metric"><div className="metric-top"><span>任务</span></div><div className="metric-value mono small">{created.task_id}</div></div>
              <div className="metric"><div className="metric-top"><span>期望 NONCE</span></div><div className="metric-value mono small accent">{created.nonce}</div></div>
              <div className="metric"><div className="metric-top"><span>状态</span></div><div className="metric-value"><Pill tone="warn">{created.state}</Pill></div></div>
            </div>
            <div className="notice"><Icon name="file" size={15} /><div>交接文件：<code>{created.handoff}</code></div></div>
            <div>
              <div className="row between"><h4 className="section-title">Worker 提示词</h4><CopyButton text={created.worker_prompt} /></div>
              <pre className="json-block prompt-block">{created.worker_prompt}</pre>
            </div>
            <div>
              <h4 className="section-title">导入客户端结果 JSON</h4>
              <textarea className="code-input" rows={10} value={resultText} onChange={(e) => setResultText(e.target.value)}
                placeholder='{"task_id":"...","status":"completed","summary":"...","structured_result":{"nonce":"...","echo":"ok"}}' />
            </div>
          </>
        )}
        {verification && (
          <div className={`notice ${verification.expected === verification.got ? "" : "bad"}`}>
            <Icon name={verification.expected === verification.got ? "check" : "alert"} size={16} />
            <div>{verification.expected === verification.got
              ? `通过 · nonce 匹配（${verification.got}）`
              : `待验证/失败 · 期望 ${verification.expected}，实际 ${verification.got ?? "缺失"}`}</div>
          </div>
        )}
        {error ? <ErrorBox error={error} /> : null}
      </div>
    </Modal>
  );
}

function ImportResultModal({ task, onClose }: { task: Task; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [text, setText] = useState("");
  const [error, setError] = useState<unknown>(null);
  const submit = async () => {
    try {
      await post(`/api/tasks/${task.id}/import-result`, { result: JSON.parse(text) });
      toast.push("Result imported", "ok");
      qc.invalidateQueries();
      onClose();
    } catch (e) { setError(e); }
  };
  return (
    <Modal open onClose={onClose} title="导入 Worker 结果" wide
      footer={<><Button variant="ghost" onClick={onClose}>取消</Button><Button variant="primary" icon="send" onClick={submit}>导入</Button></>}>
      <div className="stack">
        <div className="notice"><Icon name="file" size={15} /><div>任务 <code>{task.id}</code> · 端 {task.assigned_worker_id}。结果会按 <code>worker_result.v1</code> 校验；禁止访问留出集。</div></div>
        <textarea className="code-input" rows={16} value={text} onChange={(e) => setText(e.target.value)}
          placeholder='{"task_id":"...","status":"completed","summary":"...","structured_result":{},"evidence":[]}' />
        {error ? <ErrorBox error={error} /> : null}
      </div>
    </Modal>
  );
}




