import { useState } from "react";
import { api, setUser, getUser, User } from "./api";
import { tick, usePlatformData } from "./store";
import { Badge, Card, ErrorBox } from "./ui";
import { EnvironmentPanel } from "./components/EnvironmentPanel";
import { DefectDetailPage, DefectsPage } from "./components/DefectPages";
import { MaintenancePage } from "./components/MaintenancePages";
import {
  EventsPage, InstallationsPage, RunsPage,
} from "./components/WorkflowPages";

const TABS: { key: TabKey; label: string; roles: string[] }[] = [
  { key: "defects", label: "缺陷与公开回复", roles: ["reporter", "developer", "qa", "release", "support"] },
  { key: "maintenance", label: "维护分支修复", roles: ["developer", "qa", "release", "support", "maintainer"] },
  { key: "runs", label: "QA 环境与证据", roles: ["qa", "developer", "release", "support"] },
  { key: "env", label: "环境槽位/协议", roles: ["qa", "developer", "release", "support"] },
  { key: "install", label: "候选与目标安装", roles: ["release", "support", "qa"] },
  { key: "events", label: "事件历史", roles: ["developer", "qa", "release", "support", "maintainer"] },
];

type TabKey = "defects" | "maintenance" | "runs" | "env" | "install" | "events";

export default function App() {
  const [name, setName] = useState(getUser());
  const [loginName, setLoginName] = useState("");
  if (!name) return <Login onPick={(n) => { setUser(n); setName(n); }} loginName={loginName} setLoginName={setLoginName} />;
  return <Shell name={name} onLogout={() => { setUser(""); setName(""); }} />;
}

function Login({ onPick, loginName, setLoginName }: {
  onPick: (n: string) => void; loginName: string; setLoginName: (s: string) => void;
}) {
  const [users, setUsers] = useState<User[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (users === null) {
    api.get<User[]>("/api/users").then(setUsers).catch((e) => setError(e.message));
  }
  return (
    <div className="login-wrap">
      <Card title="选择演示身份（多角色协作平台）">
        <ErrorBox error={error} />
        <div className="grid">
          {(users ?? []).map((u) => (
            <button key={u.id} className="secondary" style={{ textAlign: "left" }}
              onClick={() => onPick(u.name)}>
              <strong>{u.display_name}</strong>
              <div className="small muted">账号 {u.name} · 角色 {u.role}{u.customer ? ` · 客户 ${u.customer}` : ""}</div>
            </button>
          ))}
        </div>
        <div className="divider" />
        <div className="row">
          <input placeholder="或输入账号名，如 quinn" value={loginName}
            onChange={(e) => setLoginName(e.target.value)} />
          <button onClick={() => loginName && onPick(loginName.trim())}>登录</button>
        </div>
      </Card>
    </div>
  );
}

function Shell({ name, onLogout }: { name: string; onLogout: () => void }) {
  const { data, error, refresh } = usePlatformData(name);
  const [tab, setTab] = useState<TabKey>("defects");
  const [openDefect, setOpenDefect] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const notify = (m: string) => { setNotice(m); setTimeout(() => setNotice(null), 2600); };

  if (!data) return <div className="layout"><ErrorBox error={error} /><p className="muted">加载中…</p></div>;

  const visibleTabs = TABS.filter((t) => t.roles.includes(data.me.role));
  const ctx = { data, refresh, notify };

  return (
    <>
      <div className="topbar">
        <h1>缺陷与验收构建协作平台</h1>
        <span className="clock-pill">模拟时钟 t = {data.clock} 分钟</span>
        <span className="small">
          <Badge value={data.me.role} /> {data.me.display_name}
        </span>
        <div className="tabs">
          {visibleTabs.map((t) => (
            <button key={t.key} className={tab === t.key ? "active" : ""}
              onClick={() => { setTab(t.key); setOpenDefect(null); }}>{t.label}</button>
          ))}
          <button className="secondary" onClick={onLogout}>切换身份</button>
        </div>
      </div>

      <div className="layout">
        <ErrorBox error={error} />
        {notice && <div className="ok-box">✓ {notice}</div>}

        <div className="card" style={{ marginBottom: 16 }}>
          <div className="row" style={{ alignItems: "center" }}>
            <strong>模拟时间推进</strong>
            {[1, 2, 6, 18].map((m) => (
              <button key={m} className="secondary"
                onClick={async () => { await tick(m); await refresh(); }}>
                前进 {m} 分钟
              </button>
            ))}
            <span className="small muted">
              共享串行：单候选 3 配置 ×(清场安装2+测试4)=18 分钟；节拍也会自动每秒推进 1 分钟
            </span>
          </div>
        </div>

        {openDefect !== null && tab === "defects" ? (
          <DefectDetailPage {...ctx}
            defect={data.defects.find((d) => d.id === openDefect)!}
            onBack={() => setOpenDefect(null)} />
        ) : tab === "defects" ? (
          <DefectsPage {...ctx} onOpen={setOpenDefect} />
        ) : tab === "maintenance" ? (
          <MaintenancePage ctx={ctx} />
        ) : tab === "runs" ? (
          <RunsPage ctx={ctx} />
        ) : tab === "env" ? (
          <EnvironmentPanel data={data} />
        ) : tab === "install" ? (
          <InstallationsPage ctx={ctx} />
        ) : (
          <EventsPage ctx={ctx} />
        )}
      </div>
    </>
  );
}
