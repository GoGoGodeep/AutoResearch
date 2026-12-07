import React, { useEffect, useMemo, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, fmt, post } from "../api";
import { eventLabel, roleName, stateLabel } from "../i18n";
import { useAuth } from "../auth";
import type { EventRow, Overview, ProjectSummary } from "../types";
import { Icon, IconName } from "./Icon";
import { Button, Empty, Pill, Spinner, useToast } from "./ui";

const NAV: { section: string; items: { to: string; label: string; icon: IconName }[] }[] = [
  {
    section: "研究",
    items: [
      { to: "/", label: "总览", icon: "overview" },
      { to: "/quickstart", label: "一键研究", icon: "spark" },
      { to: "/projects", label: "研究项目", icon: "projects" },
      { to: "/experiments", label: "实验记录", icon: "experiments" },
      { to: "/graph", label: "研究图谱", icon: "graph" },
    ],
  },
  {
    section: "智能",
    items: [
      { to: "/agents", label: "智能体中心", icon: "agents" },
      { to: "/memory", label: "记忆与文献", icon: "memory" },
    ],
  },
  {
    section: "系统",
    items: [
      { to: "/resources", label: "资源监控", icon: "resources" },
      { to: "/settings", label: "设置", icon: "settings" },
    ],
  },
];

function useTheme() {
  const [theme, setTheme] = useState(() => localStorage.getItem("arl-theme") || "dark");
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("arl-theme", theme);
  }, [theme]);
  return { theme, toggle: () => setTheme((t) => (t === "dark" ? "light" : "dark")) };
}

function useLiveEvents() {
  const [events, setEvents] = useState<EventRow[]>([]);
  const [connected, setConnected] = useState(false);
  const qc = useQueryClient();
  const lastInvalidate = useRef(0);
  useEffect(() => {
    const es = new EventSource("/api/events/stream");
    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);
    es.onmessage = (e) => {
      try {
        const ev = JSON.parse(e.data) as EventRow;
        setEvents((prev) => [ev, ...prev].slice(0, 120));
        const now = Date.now();
        if (now - lastInvalidate.current > 1500) {
          lastInvalidate.current = now;
          qc.invalidateQueries();
        }
      } catch { /* ignore malformed event */ }
    };
    return () => es.close();
  }, [qc]);
  return { events, connected };
}

function Panel({ open, onClose, tab, setTab, events, projectId }:
  { open: boolean; onClose: () => void; tab: string; setTab: (t: string) => void; events: EventRow[]; projectId?: string }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<any[]>([]);
  const approvals = useQuery({ queryKey: ["approvals", "pending"], queryFn: () => api<any>("/api/approvals?state=pending") });
  const chat = useQuery({
    queryKey: ["chat", projectId],
    queryFn: () => api<any>(`/api/projects/${projectId}/chat`),
    enabled: Boolean(projectId && open && tab === "chat"),
  });
  useEffect(() => {
    if (chat.data?.messages) setMessages(chat.data.messages);
  }, [chat.data]);

  const send = async () => {
    if (!question.trim() || !projectId) return;
    const q = question;
    setQuestion("");
    setMessages((prev) => [...prev, { id: `local-${Date.now()}`, role: "user", content: q, created_at: new Date().toISOString() }]);
    try {
      const res = await post<any>(`/api/projects/${projectId}/chat`, { question: q });
      setMessages((prev) => [...prev, { id: `a-${Date.now()}`, role: "assistant", content: res.answer, created_at: new Date().toISOString() }]);
    } catch (e) {
      toast.push(e instanceof Error ? e.message : "问答失败", "bad");
    }
  };

  const decide = async (id: string, decision: string) => {
    try {
      await post(`/api/approvals/${id}/decide`, { decision });
      toast.push(`审批已${decision === "approve" ? "通过" : "拒绝"}`, "ok");
      qc.invalidateQueries();
    } catch (e) {
      toast.push(e instanceof Error ? e.message : "操作失败", "bad");
    }
  };

  if (!open) return null;
  return (
    <aside className="right-panel">
      <header className="panel-head">
        <div className="panel-tabs">
          {[["activity", "动态"], ["approvals", "审批"], ["chat", "研究问答"]].map(([k, label]) => (
            <button key={k} className={`panel-tab ${tab === k ? "active" : ""}`} onClick={() => setTab(k)}>
              {label}
              {k === "approvals" && Boolean(approvals.data?.approvals?.length) && <span className="tab-count">{approvals.data.approvals.length}</span>}
            </button>
          ))}
        </div>
        <button className="icon-btn" onClick={onClose} aria-label="关闭面板"><Icon name="x" size={17} /></button>
      </header>
      <div className="panel-body">
        {tab === "activity" && (
          events.length ? (
            <div className="event-list">
              {events.map((e) => (
                <div key={e.seq} className="event-row">
                  <span className={`event-dot sev-${e.severity}`} />
                  <div>
                    <div className="event-type">{eventLabel(e.type)}</div>
                    {e.payload?.message && <div className="event-msg">{String(e.payload.message)}</div>}
                    <div className="event-time">{fmt.time(e.ts)}</div>
                  </div>
                </div>
              ))}
            </div>
          ) : <Empty title="等待事件" hint="事件流已连接，新的研究事件会实时出现在这里。" icon="activity" />
        )}
        {tab === "approvals" && (
          approvals.isLoading ? <Spinner /> : approvals.data?.approvals?.length ? (
            <div className="approval-list">
              {approvals.data.approvals.map((a: any) => (
                <div key={a.id} className="approval-item">
                  <div className="approval-title">{a.title}</div>
                  <div className="muted small">{a.kind} · {fmt.time(a.created_at)}</div>
                  <pre className="preview">{JSON.stringify(a.detail, null, 2).slice(0, 600)}</pre>
                  <div className="row gap">
                    <Button size="sm" variant="primary" icon="check" onClick={() => decide(a.id, "approve")}>通过</Button>
                    <Button size="sm" variant="danger" icon="x" onClick={() => decide(a.id, "reject")}>拒绝</Button>
                  </div>
                </div>
              ))}
            </div>
          ) : <Empty title="没有待审批事项" hint="预算增加和工作进程的实验申请会出现在这里。" icon="shield" />
        )}
        {tab === "chat" && (
          <div className="chat-panel">
            <div className="chat-note"><Icon name="shield" size={13} /> 只读结构化助手 · 不调用模型</div>
            {!projectId ? <Empty title="请选择项目" hint="打开一个项目后即可查询其真实研究数据。" icon="projects" /> : (
              <>
                <div className="chat-messages">
                  {messages.length ? messages.map((m) => (
                    <div key={m.id} className={`chat-msg ${m.role}`}>
                      <div className="chat-role">{m.role === "user" ? "你" : "实验室"}</div>
                      <div className="chat-text">{m.content}</div>
                    </div>
                  )) : <Empty title="询问这个项目" hint="可以试试：当前最优方案、失败原因、预算、评估可靠性、下一步。" icon="message" />}
                </div>
                <div className="chat-input">
                  <textarea value={question} onChange={(e) => setQuestion(e.target.value)} rows={2}
                    onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
                    placeholder="询问进度、最优结果、失败原因、预算…" />
                  <Button variant="primary" icon="send" onClick={send}>发送</Button>
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </aside>
  );
}

export function Layout() {
  const { user, logout } = useAuth();
  const { theme, toggle } = useTheme();
  const location = useLocation();
  const navigate = useNavigate();
  const [panelOpen, setPanelOpen] = useState(false);
  const [panelTab, setPanelTab] = useState("activity");
  const [mobileNav, setMobileNav] = useState(false);
  const { events, connected } = useLiveEvents();
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api<any>("/api/projects") });
  const overview = useQuery({ queryKey: ["overview"], queryFn: () => api<Overview>("/api/overview"), refetchInterval: 15000 });
  const approvals = useQuery({ queryKey: ["approvals", "pending"], queryFn: () => api<any>("/api/approvals?state=pending") });

  const currentProjectId = useMemo(() => {
    const m = location.pathname.match(/^\/projects\/([^/]+)/);
    return m?.[1] || overview.data?.projects.active?.id;
  }, [location.pathname, overview.data]);

  const currentProject = projects.data?.projects?.find((p: ProjectSummary) => p.id === currentProjectId);
  const gpu = overview.data?.resources?.gpu;

  const openPanel = (tab: string) => { setPanelTab(tab); setPanelOpen(true); };

  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileNav ? "mobile-open" : ""}`}>
        <div className="brand" onClick={() => navigate("/")}>
          <div className="brand-mark"><span>A</span><em>R</em></div>
          <div>
            <div className="brand-name">自动研究实验室</div>
            <div className="brand-sub">AUTO RESEARCH LAB · v0.1</div>
          </div>
        </div>
        <nav className="nav">
          {NAV.map((group) => (
            <div key={group.section} className="nav-group">
              <div className="nav-section">{group.section}</div>
              {group.items.map((it) => (
                <NavLink key={it.to} to={it.to} end={it.to === "/"} onClick={() => setMobileNav(false)}
                  className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}>
                  <Icon name={it.icon} size={17} />
                  <span>{it.label}</span>
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className={`status-line ${connected ? "ok" : "warn"}`}>
            <span className="live-dot" /> {connected ? "事件流已连接" : "事件流重连中"}
          </div>
          <div className={`status-line ${overview.data ? (overview.data ? "ok" : "warn") : "muted"}`}>
            <Icon name="cpu" size={13} />
            {overview.data ? `工作进程${overview.data.projects.active ? "运行中" : "空闲"}` : "连接中…"}
          </div>
          <div className="user-chip">
            <div className="avatar">{(user?.username || "?").slice(0, 1).toUpperCase()}</div>
            <div className="user-meta">
              <strong>{user?.username}</strong>
              <span>{roleName(user?.role)}</span>
            </div>
            <button className="icon-btn" onClick={logout} title="退出登录"><Icon name="external" size={15} /></button>
          </div>
        </div>
      </aside>
      {mobileNav && <div className="nav-scrim" onClick={() => setMobileNav(false)} />}

      <div className="main">
        <header className="topbar">
          <div className="topbar-left">
            <button className="icon-btn mobile-only" onClick={() => setMobileNav(true)} aria-label="菜单"><Icon name="layers" size={18} /></button>
            <div className="crumbs">
              <span className="crumb-root">实验室</span>
              <Icon name="chevron" size={12} />
              <span>{currentProject?.name || "总览"}</span>
            </div>
          </div>
          <div className="topbar-right">
            <select className="project-select" value={currentProjectId || ""} onChange={(e) => e.target.value && navigate(`/projects/${e.target.value}`)}>
              <option value="">全部项目</option>
              {projects.data?.projects?.map((p: ProjectSummary) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <button className="chip chip-gpu" onClick={() => navigate("/resources")}>
              <Icon name="gpu" size={14} />
              <span>{gpu?.available ? `${Math.round(gpu.mem_used_mib)} / ${Math.round(gpu.mem_total_mib)} MiB` : "GPU 不可用"}</span>
            </button>
            <button className={`chip ${connected ? "chip-live" : "chip-warn"}`} onClick={() => openPanel("activity")}>
              <span className={`live-dot ${connected ? "" : "off"}`} /> 实时
            </button>
            <button className="icon-btn badge-btn" onClick={() => openPanel("approvals")} aria-label="审批">
              <Icon name="shield" size={18} />
              {Boolean(approvals.data?.approvals?.length) && <span className="badge">{approvals.data.approvals.length}</span>}
            </button>
            <button className="icon-btn" onClick={() => openPanel("chat")} aria-label="研究问答"><Icon name="message" size={18} /></button>
            <button className="icon-btn" onClick={toggle} aria-label="切换主题"><Icon name={theme === "dark" ? "sun" : "moon"} size={18} /></button>
          </div>
        </header>
        <main className="content">
          <Outlet context={{ openPanel }} />
        </main>
      </div>

      <Panel open={panelOpen} onClose={() => setPanelOpen(false)} tab={panelTab} setTab={setPanelTab}
        events={events} projectId={currentProjectId} />
    </div>
  );
}

