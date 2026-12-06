import React, { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, fmt, post } from "../api";
import { useAuth } from "../auth";
import { Icon } from "../components/Icon";
import { Button, Card, Empty, ErrorBox, Pill, Spinner, StatePill, useToast } from "../components/ui";

const APPROVAL_KIND: Record<string, string> = { budget_increase: "预算提高", experiment_request: "实验申请", permission_change: "权限变更" };
const APPROVAL_STATE: Record<string, string> = { pending: "待审批", approved: "已通过", rejected: "已拒绝" };
const AUDIT_TARGETS: Record<string, string> = { auth: "认证", user: "用户" };
const AUDIT_LABELS: Record<string, string> = {
  login: "登录", login_failed: "登录失败", login_rate_limited: "登录限流", logout: "退出登录",
  setup_admin: "创建管理员", password_changed: "修改密码",
  project_created: "创建项目", project_updated: "更新项目", project_start: "开始项目",
  project_pause: "暂停项目", project_resume: "恢复项目", project_stop: "停止项目", project_archive: "归档项目",
  budget_updated: "更新预算", budget_approval_requested: "申请预算审批", approval_approve: "通过审批", approval_reject: "拒绝审批",
  task_result_imported: "导入任务结果", task_cancel: "取消任务", harness_discover: "重新探测 Harness", harness_test_task: "创建连通性测试",
  worker_token_created: "创建 Worker Token", gpu_smoke: "GPU 冒烟测试", gpu_oom_probe: "GPU OOM 探测", experiment_reproduce: "复现实验",
};
const SANDBOX_LABEL: Record<string, string> = { process_isolation_data_only: "进程隔离 + 仅数据候选", auto_detect_verified: "自动检测（需验证）" };

 export function SettingsPage() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const toast = useToast();
  const info = useQuery({ queryKey: ["system-info"], queryFn: () => api<any>("/api/system/info") });
  const tokens = useQuery({ queryKey: ["tokens"], queryFn: () => api<any>("/api/tokens") });
  const approvals = useQuery({ queryKey: ["approvals", "all"], queryFn: () => api<any>("/api/approvals") });
  const audit = useQuery({ queryKey: ["audit"], queryFn: () => api<any>("/api/audit?limit=40") });
  const settings = useQuery({ queryKey: ["settings"], queryFn: () => api<any>("/api/settings") });
  const [pw, setPw] = useState({ current_password: "", new_password: "" });
  const [tokenName, setTokenName] = useState("workbuddy-worker");
  const [provider, setProvider] = useState("workbuddy");
  const [newToken, setNewToken] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  const changePw = async () => {
    try {
      await post("/api/auth/password", pw);
      toast.push("Password updated", "ok");
      setPw({ current_password: "", new_password: "" });
    } catch (e) { toast.push(e instanceof Error ? e.message : "failed", "bad"); }
  };
  const createToken = async () => {
    setError(null);
    try {
      const res = await post<any>("/api/tokens", { name: tokenName, worker_provider: provider });
      setNewToken(res.token.token);
      toast.push("Worker token created", "ok");
      qc.invalidateQueries({ queryKey: ["tokens"] });
    } catch (e) { setError(e); }
  };
  const decide = async (id: string, decision: string) => {
    try {
      await post(`/api/approvals/${id}/decide`, { decision });
      toast.push("Approval recorded", "ok");
      qc.invalidateQueries();
    } catch (e) { toast.push(e instanceof Error ? e.message : "failed", "bad"); }
  };
  const approve = (id: string) => decide(id, "approve");
  const reject = (id: string) => decide(id, "reject");

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="eyebrow">系统与访问</div>
          <h1>设置</h1>
          <p className="lede">认证、Worker 凭证、审批与可审计控制。</p>
        </div>
        <Pill tone="ok" dot>{user?.username} · {user?.role === "admin" ? "管理员" : "只读"}</Pill>
      </div>

      <div className="grid two">
        <Card title="账户" subtitle="scrypt 密码哈希 · HttpOnly 会话 · CSRF 头">
          <div className="kv-list">
            <div className="kv"><span>用户名</span><strong>{user?.username}</strong></div>
            <div className="kv"><span>角色</span><Pill tone="info">{user?.role === "admin" ? "管理员" : "只读"}</Pill></div>
            <div className="kv"><span>会话有效期</span><strong>12 小时</strong></div>
          </div>
          <div className="form mt16">
            <label>当前密码<input type="password" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} /></label>
            <label>新密码<input type="password" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></label>
            <Button icon="lock" onClick={changePw} disabled={!pw.current_password || pw.new_password.length < 10}>修改密码</Button>
          </div>
        </Card>

        <Card title="Worker Token" subtitle="最小权限领取凭证；密钥只展示一次">
          {tokens.isLoading ? <Spinner /> : tokens.data?.tokens?.length ? (
            <div className="table-wrap">
              <table className="table">
                <thead><tr><th>名称</th><th>端</th><th>最近使用</th><th>创建时间</th></tr></thead>
                <tbody>{tokens.data.tokens.map((t: any) => (
                  <tr key={t.id}><td>{t.name}</td><td><Pill tone="warn">{t.worker_provider}</Pill></td><td className="muted small">{t.last_used_at ? fmt.ago(t.last_used_at) : "never"}</td><td className="muted small">{fmt.time(t.created_at)}</td></tr>
                ))}</tbody>
              </table>
            </div>
          ) : <Empty title="没有 Worker Token" hint="为每个需要 MCP 领取的端创建一个。" icon="lock" />}
          <div className="toolbar mt16">
            <input value={tokenName} onChange={(e) => setTokenName(e.target.value)} placeholder="Token 名称" />
            <select value={provider} onChange={(e) => setProvider(e.target.value)}>
              <option value="workbuddy">WorkBuddy</option><option value="qwen_work">千问工作</option><option value="doubao_work">豆包工作</option>
            </select>
            <Button icon="plus" onClick={createToken}>创建</Button>
          </div>
          {newToken && <div className="notice mt12"><Icon name="lock" size={15} /><div><div>Token（请立即复制）：</div><code className="token-secret">{newToken}</code></div></div>}
          {error ? <ErrorBox error={error} /> : null}
        </Card>
      </div>

      <Card title="审批" subtitle="预算提高、实验申请与权限变更必须由人决定" flush>
        {approvals.data?.approvals?.length ? (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>类型</th><th>标题</th><th>项目</th><th>状态</th><th>创建时间</th><th /></tr></thead>
              <tbody>{approvals.data.approvals.map((a: any) => (
                <tr key={a.id}>
                  <td><Pill tone="info">{APPROVAL_KIND[a.kind] || a.kind}</Pill></td>
                  <td className="small">{a.title}</td>
                  <td className="small">{a.project_name || "—"}</td>
                  <td><Pill tone={a.state === "pending" ? "warn" : a.state === "approved" ? "ok" : "muted"}>{APPROVAL_STATE[a.state] || a.state}</Pill></td>
                  <td className="muted small">{fmt.ago(a.created_at)}</td>
                  <td>{a.state === "pending" && <div className="row gap"><Button size="sm" variant="primary" icon="check" onClick={() => approve(a.id)}>通过</Button><Button size="sm" variant="danger" icon="x" onClick={() => reject(a.id)}>拒绝</Button></div>}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <div className="pad"><Empty title="没有审批事项" hint="当前没有需要人工决定的事项。" icon="shield" /></div>}
      </Card>

      <div className="grid two">
        <Card title="系统" subtitle="实测环境">
          {info.data ? <div className="kv-list">
            <div className="kv"><span>沙箱</span><strong className="small">{SANDBOX_LABEL[info.data.sandbox_mode] || info.data.sandbox_mode}</strong></div>
            <div className="kv"><span>git</span><strong className="mono small">{info.data.git || "未找到"}</strong></div>
            <div className="kv"><span>python</span><strong className="mono small">{info.data.python}</strong></div>
            <div className="kv"><span>node</span><strong className="mono small">{info.data.node || "—"}</strong></div>
            <div className="kv"><span>数据目录</span><strong className="mono small">{info.data.data_dir}</strong></div>
            <div className="kv"><span>Worker</span><Pill tone={info.data.worker_online ? "ok" : "warn"}>{info.data.worker_online ? "在线" : "离线"}</Pill></div>
            <div className="kv"><span>局域网</span><Pill tone={info.data.lan?.lan_enabled ? "warn" : "muted"}>{info.data.lan?.lan_enabled ? "已启用" : "仅本机"}</Pill></div>
          </div> : <Spinner />}
          <div className="notice mt16"><Icon name="shield" size={15} /><div>系统不提供 Shell 接口。Worker 工件有大小限制并做路径归一化。没有真实沙箱时，禁止任意候选代码执行。</div></div>
        </Card>
        <Card title="审计日志" subtitle="记录控制操作，绝不记录密钥" flush>
          <div className="audit-list">
            {(audit.data?.audit || []).map((a: any) => (
              <div key={a.id} className="audit-row">
                <span className="mono small muted">{fmt.time(a.ts)}</span>
                <span className="small">{AUDIT_LABELS[a.action] || a.action}</span>
                <span className="mono tiny muted">{AUDIT_TARGETS[a.target] || a.target || ""}</span>
              </div>
            ))}
            {!audit.data?.audit?.length && <div className="pad"><Empty title="暂无审计记录" icon="file" /></div>}
          </div>
        </Card>
      </div>
    </div>
  );
}





