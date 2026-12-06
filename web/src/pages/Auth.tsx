import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth";
import { Button, ErrorBox } from "../components/ui";
import { Icon } from "../components/Icon";

export function AuthShell({ children, mode }: { children: React.ReactNode; mode: "setup" | "login" }) {
  return (
    <div className="auth-page">
      <div className="auth-grid" aria-hidden="true" />
      <div className="auth-brand">
        <div className="brand-mark large"><span>A</span><em>R</em></div>
        <div>
          <h1>自动研究实验室</h1>
          <p>本地优先研究控制台 · 持久化引擎 · 受保护评估</p>
        </div>
      </div>
      <div className="auth-card">
        <div className="auth-card-head">
          <span className="eyebrow">{mode === "setup" ? "首次启动" : "认证控制台"}</span>
          <h2>{mode === "setup" ? "创建管理员" : "登录研究实验室"}</h2>
          <p>{mode === "setup"
            ? "当前实例还没有用户。密码使用 scrypt 本地哈希，会话使用 HttpOnly Cookie。"
            : "所有控制操作都需要认证、CSRF 保护并写入审计日志。"}</p>
        </div>
        {children}
      </div>
      <div className="auth-foot">
        <span><Icon name="shield" size={13} /> 默认仅本机访问</span>
        <span><Icon name="gpu" size={13} /> RTX 5060 Ti · 8 GB</span>
        <span><Icon name="agents" size={13} /> 已检测到 3 个桌面 Harness</span>
      </div>
    </div>
  );
}

export function SetupPage() {
  const { setup } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password !== confirm) { setError(new Error("两次输入的密码不一致")); return; }
    setLoading(true);
    try {
      await setup(username, password);
      navigate("/");
    } catch (err) { setError(err); } finally { setLoading(false); }
  };

  return (
    <AuthShell mode="setup">
      <form onSubmit={submit} className="form">
        <label>管理员用户名<input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" /></label>
        <label>密码 <span className="hint">至少 10 个字符</span>
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
        </label>
        <label>确认密码
          <input type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" />
        </label>
        {error ? <ErrorBox error={error} /> : null}
        <Button variant="primary" type="submit" loading={loading} icon="lock">初始化实验室</Button>
        <p className="form-note">首次初始化入口仅在系统没有任何用户时可用。</p>
      </form>
    </AuthShell>
  );
}

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await login(username, password);
      navigate("/");
    } catch (err) { setError(err); } finally { setLoading(false); }
  };

  return (
    <AuthShell mode="login">
      <form onSubmit={submit} className="form">
        <label>用户名<input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" /></label>
        <label>密码<input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></label>
        {error ? <ErrorBox error={error} /> : null}
        <Button variant="primary" type="submit" loading={loading} icon="lock">登录</Button>
        <p className="form-note">登录尝试按来源地址限流。</p>
      </form>
    </AuthShell>
  );
}

