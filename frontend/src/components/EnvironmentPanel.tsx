import { PlatformData } from "../store";
import { Badge, Card } from "../ui";

export function EnvironmentPanel({ data }: { data: PlatformData }) {
  const { slots, runs, protocol } = data;
  const activeRuns = runs.filter((r) =>
    ["queued", "running", "timeout_pending"].includes(r.state));

  return (
    <div className="grid">
      <Card title="环境槽位（共享环境串行协议：每候选独占一槽）">
        <div className="grid three">
          {slots.map((s) => (
            <div key={s.id} className={`slot ${s.state}`}>
              <div className="row" style={{ alignItems: "center" }}>
                <strong>{s.name}</strong>
                <Badge value={s.state === "free" ? "free" : "occupied"} />
              </div>
              <div className="small muted" style={{ marginTop: 8 }}>
                {s.state === "free"
                  ? "空闲，可立即承接新候选"
                  : <>占用：{s.run_no} · 数据域 <span className="mono">{s.data_domain}</span>
                      <br />自模拟分钟 {s.occupied_since} 起独占</>}
              </div>
            </div>
          ))}
        </div>
      </Card>

      <Card title="运行与等待（实际时间 / 环境状态 / 排队）">
        {activeRuns.length === 0 && <p className="muted small">当前没有在途或排队的运行。</p>}
        <table>
          <thead>
            <tr><th>运行</th><th>构建</th><th>状态</th><th>槽位/数据域</th>
            <th>开始</th><th>说明/等待</th></tr>
          </thead>
          <tbody>
            {activeRuns.map((r) => (
              <tr key={r.id}>
                <td className="mono">{r.run_no}</td>
                <td className="mono">{r.build_no}</td>
                <td><Badge value={r.state} /></td>
                <td>{r.slot ?? "—"}<br /><span className="mono small">{r.data_domain ?? "未分配"}</span></td>
                <td>{r.started_at ?? "—"}</td>
                <td className="small">{r.queued_note}
                  {r.delay_minutes > 0 && <div>注入迟回：+{r.delay_minutes} 分钟</div>}
                  {r.timeout_config && <div>超时注入配置：{r.timeout_config}</div>}
                  {r.contamination_config && <div>清场污染注入：{r.contamination_config}</div>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Card title="执行协议与取舍（只实现一种运行组织）">
        <p><strong>{protocol.name}</strong></p>
        <ul className="small">
          {protocol.rules.map((x, i) => <li key={i}>{x}</li>)}
        </ul>
        <div className="kv">
          <div className="k">样例规模</div>
          <div>{String(protocol.sample.configs)} 配置 · 清场安装 {String(protocol.sample.install_clear_minutes)} 分 · 测试 {String(protocol.sample.test_minutes)} 分 · {String(protocol.sample.slots)} 槽</div>
          <div className="k">共享串行（已实现）</div>
          <div className="mono">占 1 槽 · 墙钟 18 分 · 总占用 18 槽分钟</div>
          <div className="k">独立并行（对照，未实现）</div>
          <div className="mono">占 3 槽 · 墙钟 6 分 · 总占用 18 槽分钟</div>
          <div className="k">第 0 分钟的单配置候选</div>
          <div className="small">{String(protocol.sample.second_candidate_at_minute_0)}</div>
        </div>
        <p className="small" style={{ color: "var(--warn)" }}>⚠ {protocol.tradeoff}</p>
      </Card>
    </div>
  );
}
