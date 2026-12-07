import { useEffect, useState } from "react";
import {
  api, Attachment, Build, Defect, Message, Product,
} from "../api";
import { PlatformData } from "../store";
import { Badge, Card, Field, Row } from "../ui";
import { DefectQaPanel, DefectReleasePanel } from "./WorkflowPages";

type Ctx = { data: PlatformData; refresh: () => Promise<void>; notify: (m: string) => void };

async function act(ctx: Ctx, fn: () => Promise<unknown>, ok?: string) {
  try {
    await fn();
    if (ok) ctx.notify(ok);
    await ctx.refresh();
  } catch (e) {
    alert((e as Error).message);
  }
}

// ============================ 缺陷列表与报缺 ==================================

export function DefectsPage(ctx: Ctx & { onOpen: (id: number) => void }) {
  const { data } = ctx;
  const [form, setForm] = useState({
    product_id: data.products[0]?.id ?? 1,
    title: "", affected: "2.3.0, 2.4.0", config: "",
    repro: "", expected: "", actual: "",
  });
  const isReporter = data.me.role === "reporter";

  return (
    <div className="grid two">
      <Card title="缺陷报告（产品 / 受影响版本 / 配置 / 复现 / 期待 / 实际）">
        <table>
          <thead><tr><th>单号</th><th>标题</th><th>状态</th><th>受影响版本</th></tr></thead>
          <tbody>
            {data.defects.map((d) => (
              <tr key={d.id} className="clickable" onClick={() => ctx.onOpen(d.id)}>
                <td className="mono">{d.key}</td>
                <td>{d.title}</td>
                <td><Badge value={d.status} /></td>
                <td className="small">{d.affected_versions.join(", ") || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      {isReporter && (
        <Card title="报告人提交缺陷">
          <Field label="产品">
            <select value={form.product_id}
              onChange={(e) => setForm({ ...form, product_id: Number(e.target.value) })}>
              {data.products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </Field>
          <Field label="标题"><input value={form.title}
            onChange={(e) => setForm({ ...form, title: e.target.value })} /></Field>
          <Field label="受影响版本（逗号分隔）"><input value={form.affected}
            onChange={(e) => setForm({ ...form, affected: e.target.value })} /></Field>
          <Field label="环境配置"><input value={form.config}
            onChange={(e) => setForm({ ...form, config: e.target.value })}
            placeholder="如 iOS 18 Safari" /></Field>
          <Field label="复现步骤"><textarea value={form.repro}
            onChange={(e) => setForm({ ...form, repro: e.target.value })} /></Field>
          <Row>
            <Field label="期待结果"><textarea value={form.expected}
              onChange={(e) => setForm({ ...form, expected: e.target.value })} /></Field>
            <Field label="实际结果"><textarea value={form.actual}
              onChange={(e) => setForm({ ...form, actual: e.target.value })} /></Field>
          </Row>
          <button onClick={() => act(ctx, async () => api.post("/api/defects", {
            product_id: form.product_id, title: form.title,
            affected_versions: form.affected.split(",").map((s) => s.trim()).filter(Boolean),
            config: form.config, repro_steps: form.repro,
            expected_result: form.expected, actual_result: form.actual,
          }), "缺陷已提交")}>提交缺陷</button>
        </Card>
      )}
    </div>
  );
}

// ============================ 缺陷详情 ========================================

export function DefectDetailPage(ctx: Ctx & { defect: Defect; onBack: () => void }) {
  const { data, defect } = ctx;
  const [tab, setTab] = useState<"repro" | "discussion" | "attachment" | "qa" | "release">("repro");
  const product = data.products.find((p) => p.id === defect.product_id) as Product;
  const changes = data.builds; // builds carry defect_id
  const defectBuilds = data.builds.filter((b) => b.defect_id === defect.id);

  return (
    <div className="grid">
      <Card title={`${defect.key} · ${defect.title}`}
        extra={<><Badge value={defect.status} />
          <button className="secondary" onClick={ctx.onBack}>返回列表</button></>}>
        <div className="kv">
          <div className="k">产品</div><div>{defect.product_name}</div>
          <div className="k">受影响版本</div>
          <div>{defect.affected_versions.map((v) => {
            const cov = defect.coverage.find((c) => c.version === v);
            return <span key={v} className={`config-chip ${cov?.covered ? "good" : "block"}`}>
              {v} {cov?.covered ? "✓已有匹配安装" : "仍受影响"}</span>;
          })}</div>
          <div className="k">配置</div><div>{defect.config || "—"}</div>
          <div className="k">复现步骤</div><div style={{ whiteSpace: "pre-wrap" }}>{defect.repro_steps}</div>
          <div className="k">期待结果</div><div>{defect.expected_result}</div>
          <div className="k">实际结果</div><div>{defect.actual_result}</div>
          {defect.close_note && <><div className="k">关闭说明</div><div>{defect.close_note}</div></>}
        </div>
        <div className="tabs" style={{ margin: "12px 0 0" }}>
          {(["repro", "discussion", "attachment", "qa", "release"] as const).map((t) => (
            <button key={t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>
              { { repro: "复现分诊", discussion: "讨论/回复", attachment: "附件授权",
                  qa: "QA 与构建", release: "安装与回告" }[t] }
            </button>
          ))}
        </div>
      </Card>

      {tab === "repro" && <ReproPanel ctx={ctx} defect={defect} />}
      {tab === "discussion" && <DiscussionPanel ctx={ctx} defect={defect} />}
      {tab === "attachment" && <AttachmentPanel ctx={ctx} defect={defect} />}
      {tab === "qa" && <DefectQaPanel ctx={ctx} defect={defect} product={product} builds={defectBuilds} />}
      {tab === "release" && <DefectReleasePanel ctx={ctx} defect={defect} builds={defectBuilds} />}
    </div>
  );
}

function ReproPanel({ ctx, defect }: { ctx: Ctx; defect: Defect }) {
  const [note, setNote] = useState("");
  const canTriage = ["qa", "developer"].includes(ctx.data.me.role);
  return (
    <Card title="复现分诊（失败 → 待补资料，不当误报）">
      <table>
        <thead><tr><th>结论</th><th>备注</th><th>时间</th><th>分诊人</th></tr></thead>
        <tbody>
          {defect.repro_attempts.map((a) => (
            <tr key={a.id}><td><Badge value={a.verdict} /></td><td>{a.note}</td>
              <td>{a.created_at}</td><td>—</td></tr>
          ))}
        </tbody>
      </table>
      {canTriage && (
        <div className="row" style={{ marginTop: 12 }}>
          <input placeholder="分诊备注" value={note} onChange={(e) => setNote(e.target.value)} />
          <button onClick={() => act(ctx, () => api.post(`/api/defects/${defect.id}/repro`,
            { verdict: "reproduced", note }), "已标记复现成功")}>复现成功</button>
          <button className="secondary" onClick={() => act(ctx, () => api.post(
            `/api/defects/${defect.id}/repro`,
            { verdict: "failed_pending_info", note }), "已标记待补资料（非误报）")}>
            复现失败·待补资料</button>
        </div>
      )}
    </Card>
  );
}

function DiscussionPanel({ ctx, defect }: { ctx: Ctx; defect: Defect }) {
  const { data } = ctx;
  const [body, setBody] = useState("");
  const [list, setList] = useState<Message[] | null>(null);
  const load = () => api.get<Message[]>(`/api/defects/${defect.id}/messages`).then(setList);
  useEffect(() => { load(); }, [defect.id]);
  const internal = ctx.data.me.customer === null;
  return (
    <Card title="内部技术讨论 与 报告人公开回复（分开）">
      <button className="secondary" onClick={load}>刷新讨论</button>
      <div style={{ margin: "10px 0" }}>
        {(list ?? []).map((m) => (
          <div key={m.id} className={`msg ${m.kind}`}>
            <div className="small muted">{m.kind === "public" ? "公开回复" : "内部讨论"} · {m.author?.display_name} · t={m.created_at}</div>
            <div>{m.body}</div>
          </div>
        ))}
        {list && list.length === 0 && <p className="muted small">无可见消息（报告人看不到内部讨论）。</p>}
      </div>
      <Field label="回复内容"><textarea value={body} onChange={(e) => setBody(e.target.value)} /></Field>
      <div className="row">
        {internal && (
          <button className="secondary" onClick={() => act(ctx, async () => {
            await api.post(`/api/defects/${defect.id}/messages`, { kind: "internal", body });
            setBody(""); load();
          }, "内部讨论已发")}>发内部讨论</button>
        )}
        <button onClick={() => act(ctx, async () => {
          await api.post(`/api/defects/${defect.id}/messages`, { kind: "public", body });
          setBody(""); load();
        }, "公开回复已发")}>发对报告人公开回复</button>
      </div>
    </Card>
  );
}

function AttachmentPanel({ ctx, defect }: { ctx: Ctx; defect: Defect }) {
  const [atts, setAtts] = useState<Attachment[] | null>(null);
  const [form, setForm] = useState({ filename: "", content: "", owner_customer: ctx.data.me.customer ?? "Acme" });
  const load = () => api.get<Attachment[]>(`/api/defects/${defect.id}/attachments`).then(setAtts);
  useEffect(() => { load(); }, [defect.id]);
  const internals = ctx.data.users.filter((u) => u.customer === null);
  return (
    <Card title="跨客户附件（仅授权处理人可见）">
      <button className="secondary" onClick={load}>刷新我可见的附件</button>
      <table>
        <thead><tr><th>文件</th><th>归属客户</th><th>内容</th></tr></thead>
        <tbody>
          {(atts ?? []).map((a) => (
            <tr key={a.id}><td>{a.filename}</td><td>{a.owner_customer}</td>
              <td className="mono small">{a.content ?? "（未授权不可见）"}</td></tr>
          ))}
        </tbody>
      </table>
      <div className="divider" />
      <Row>
        <Field label="文件名"><input value={form.filename}
          onChange={(e) => setForm({ ...form, filename: e.target.value })} /></Field>
        <Field label="归属客户"><input value={form.owner_customer}
          onChange={(e) => setForm({ ...form, owner_customer: e.target.value })} /></Field>
      </Row>
      <Field label="内容"><textarea value={form.content}
        onChange={(e) => setForm({ ...form, content: e.target.value })} /></Field>
      <button onClick={() => act(ctx, async () => {
        await api.post(`/api/defects/${defect.id}/attachments`, form);
        load();
      }, "附件已上传")}>上传附件</button>
      <div className="divider" />
      <Field label="授权给内部处理人（QA/发布/客服可操作）">
        <select id="grant-user">
          {internals.map((u) => <option key={u.id} value={u.id}>{u.display_name}</option>)}
        </select>
      </Field>
      <button className="secondary" onClick={() => act(ctx, async () => {
        const sel = document.getElementById("grant-user") as HTMLSelectElement;
        const attId = atts?.[0]?.id;
        if (!attId) throw new Error("当前没有你可见、可授权的附件");
        await api.post("/api/attachments/grant", {
          attachment_id: attId, user_id: Number(sel.value),
        });
        load();
      }, "授权已登记")}>对首个可见附件授权</button>
    </Card>
  );
}
