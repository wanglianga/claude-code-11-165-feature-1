import { useState } from "react";
import {
  api, DependencyPreview, LineBoard,
} from "../api";
import { PlatformData } from "../store";
import { Badge, Card, Field, Row, useRefreshable } from "../ui";

type Ctx = { data: PlatformData; refresh: () => Promise<void>; notify: (m: string) => void };

async function act(ctx: Ctx, fn: () => Promise<unknown>, ok?: string,
                   after?: () => void) {
  try {
    await fn();
    if (ok) ctx.notify(ok);
    await ctx.refresh();
    after?.();
  } catch (e) {
    alert((e as Error).message);
  }
}

export function MaintenancePage({ ctx }: { ctx: Ctx }) {
  const lines = ctx.data.maintLines;
  const [lineId, setLineId] = useState(lines[0]?.id ?? 1);
  const [defectId, setDefectId] = useState<number | "">("");
  const query = defectId === "" ? "" : `?defect_id=${defectId}`;
  const { data: board, refresh: refreshBoard } = useRefreshable<LineBoard>(
    () => api.get<LineBoard>(`/api/maintenance/lines/${lineId}/board${query}`),
    [lineId, defectId]);

  const reload = async () => { await ctx.refresh(); await refreshBoard(); };
  const localCtx: Ctx = { ...ctx, refresh: reload };

  return (
    <div className="grid">
      <Card title="维护分支修复办理（本地模拟仓库，不读真实 Git）"
        extra={
          <div className="row">
            <select value={lineId} onChange={(e) => setLineId(Number(e.target.value))}>
              {lines.map((l) => <option key={l.id} value={l.id}>
                {l.key} · {l.name} · {l.state}</option>)}
            </select>
            <Field label="按缺陷过滤看板">
              <input type="number" style={{ width: 90 }} value={defectId}
                placeholder="缺陷 id"
                onChange={(e) => setDefectId(e.target.value === "" ? "" : Number(e.target.value))} />
            </Field>
            <button className="secondary" onClick={reload}>刷新</button>
          </div>
        }>
        <p className="small muted">
          主线已关闭 ≠ 旧维护版安全。每条维护线有独立不可变基线、接口允许变更、自己的构建/QA/安装；
          任何通过都必须落在该维护线自己的构建上。两种交付粒度由开发者决定，系统不自动挑最优。
        </p>
      </Card>

      {!board ? <Card><p className="muted">加载维护线看板…</p></Card> : (
        <>
          <LineCatalogCard ctx={localCtx} board={board} />
          <RepoAndPreviewCard ctx={localCtx} lineId={lineId} />
          <BackportCard ctx={localCtx} board={board} />
          <BuildQaCard ctx={localCtx} board={board} />
          <InstallationCard ctx={localCtx} board={board} />
          <TraceCard ctx={localCtx} />
        </>
      )}
    </div>
  );
}

// --- 维护线目录 / 基线 / 接口 ---------------------------------------------------

function LineCatalogCard({ ctx, board }: { ctx: Ctx; board: LineBoard }) {
  const me = ctx.data.me;
  const canManage = ["maintainer", "release", "qa"].includes(me.role);
  const [addChg, setAddChg] = useState("X-SEC");
  const [reason, setReason] = useState("安全补丁并入，基线升级");
  const [abandonReason, setAbandonReason] = useState("该旧版本停止维护");

  return (
    <Card title={`① 维护线 ${board.line.key} · 不可变基线 / 接口声明 / 适配号`}>
      <div className="kv">
        <div className="k">维护线状态</div>
        <div><Badge value={board.line.state} /> <span className="small muted">
          版本 {board.line.version}{board.line.abandon_reason ? ` · ${board.line.abandon_reason}` : ""}</span></div>
        <div className="k">当前基线</div>
        <div>seq={board.baseline.seq}；已并入改动
          <span className="mono"> [{board.baseline.included_changes.join(", ") || "空"}]</span>
          <div className="small muted">{board.baseline.reason}</div></div>
      </div>
      <Row>
        <div style={{ flex: 1 }}>
          <h4>负责人声明的接口与允许变更</h4>
          <table>
            <thead><tr><th>接口</th><th>名称</th><th>允许变更</th></tr></thead>
            <tbody>
              {board.interfaces.map((i) => (
                <tr key={i.iface_ref}>
                  <td className="mono small">{i.iface_ref}</td><td className="small">{i.name}</td>
                  <td className="small">{i.allowed_changes.join(", ")}</td>
                </tr>))}
            </tbody>
          </table>
        </div>
        <div style={{ flex: 1 }}>
          <h4>各改动在本线的维护适配号</h4>
          <table>
            <thead><tr><th>改动</th><th>适配号</th><th>适配结论</th></tr></thead>
            <tbody>
              {board.compatibilities.map((c) => (
                <tr key={c.change_ref}>
                  <td className="mono">{c.change_ref}</td>
                  <td className="mono small">{c.adaptation_no}</td>
                  <td><Badge value={c.state === "compatible" ? "success" : "failed"} />
                    {c.note && <span className="small muted"> {c.note}</span>}</td>
                </tr>))}
            </tbody>
          </table>
        </div>
      </Row>

      {canManage && board.line.state === "active" && (
        <>
          <div className="divider" />
          <Row>
            <Field label="基线升级：新并入改动（逗号分隔）">
              <input value={addChg} onChange={(e) => setAddChg(e.target.value)} /></Field>
            <Field label="原因"><input value={reason}
              onChange={(e) => setReason(e.target.value)} /></Field>
            <button className="secondary" onClick={() => act(ctx, () => api.post(
              "/api/maintenance/baseline-upgrade", {
                line_id: board.line.id,
                new_included_changes: addChg.split(",").map((s) => s.trim()).filter(Boolean),
                reason,
              }), "基线已产生新不可变修订（在途申请旧快照将被阻断）")}>
              升级基线
            </button>
          </Row>
          <Row>
            <Field label="放弃支持原因"><input value={abandonReason}
              onChange={(e) => setAbandonReason(e.target.value)} /></Field>
            <button className="danger" onClick={() => act(ctx, () => api.post(
              "/api/maintenance/lines/abandon",
              { line_id: board.line.id, reason: abandonReason }),
              "维护线已放弃；未安装申请关闭，报告保留未修解释")}>
              放弃该维护线
            </button>
          </Row>
        </>
      )}
    </Card>
  );
}

// --- 模拟仓库目录 + 组记录撤回 + 依赖预览 ---------------------------------------

function RepoAndPreviewCard({ ctx, lineId }: { ctx: Ctx; lineId: number }) {
  const me = ctx.data.me;
  const [target, setTarget] = useState("F");
  const [preview, setPreview] = useState<DependencyPreview | null>(null);
  const records = ctx.data.maintRepo.group_records.filter((r) => r.line_id === lineId);

  return (
    <Card title="② 本地模拟仓库 / 补丁组记录 / 依赖集合预览">
      <Row>
        <div style={{ flex: 1 }}>
          <h4>改动号目录（含前置依赖与互斥）</h4>
          <table>
            <thead><tr><th>改动</th><th>类型</th><th>必需前置</th><th>互斥接口</th></tr></thead>
            <tbody>
              {ctx.data.maintRepo.changes.map((c) => (
                <tr key={c.change_ref}>
                  <td className="mono">{c.change_ref}</td><td className="small">{c.kind}</td>
                  <td className="mono small">{c.requires.join(", ") || "—"}</td>
                  <td className="mono small">{c.conflicts_with.join(", ") || "—"}</td>
                </tr>))}
            </tbody>
          </table>
        </div>
        <div style={{ flex: 1 }}>
          <h4>完整补丁组与组兼容记录</h4>
          {ctx.data.maintRepo.groups.map((g) => (
            <div key={g.id} className="msg">
              <strong className="mono">{g.group_ref}</strong> = [{g.members.join(", ")}]
            </div>
          ))}
          <table>
            <thead><tr><th>记录#</th><th>线</th><th>状态</th><th>撤回（负责人）</th></tr></thead>
            <tbody>
              {records.map((r) => (
                <tr key={r.id}>
                  <td>#{r.id}</td>
                  <td className="small">{ctx.data.maintLines.find((l) => l.id === r.line_id)?.key}</td>
                  <td><Badge value={r.state === "valid" ? "success" : "failed"} />
                    {r.withdrawn_reason && <div className="small muted">{r.withdrawn_reason}</div>}</td>
                  <td>{r.state === "valid" && ["maintainer", "release", "qa"].includes(me.role) && (
                    <button className="danger" onClick={() => act(ctx, () => api.post(
                      "/api/maintenance/group-records/withdraw",
                      { record_id: r.id, reason: "兼容环境复核未通过" }),
                      "组记录已撤回，完整组在该线不再适用")}>撤回</button>)}</td>
                </tr>))}
              {records.length === 0 && <tr><td colSpan={4} className="muted small">本线无组兼容记录（完整组不适用）</td></tr>}
            </tbody>
          </table>
        </div>
      </Row>

      <div className="divider" />
      <Row>
        <Field label="预览目标改动">
          <select value={target} onChange={(e) => setTarget(e.target.value)}>
            {ctx.data.maintRepo.changes.map((c) => <option key={c.change_ref}
              value={c.change_ref}>{c.change_ref} · {c.title}</option>)}
          </select>
        </Field>
        <button onClick={() => act(ctx, async () => {
          setPreview(await api.post<DependencyPreview>("/api/maintenance/preview",
            { line_id: lineId, target_change_ref: target }));
        }, "依赖集合已预览")}>预览依赖闭包与适配号</button>
      </Row>
      {preview && (
        <div className="msg">
          <div>最小集合（含传递前置）：<strong className="mono">[{preview.minimum_set.join(", ")}]</strong>
            ；基线 seq={preview.baseline_seq}</div>
          <table>
            <thead><tr><th>改动</th><th>前置</th><th>本线适配号</th><th>允许接口</th><th>已在基线</th></tr></thead>
            <tbody>
              {preview.minimum_set_detail.map((d) => (
                <tr key={d.change_ref}>
                  <td className="mono">{d.change_ref}</td>
                  <td className="mono small">{d.requires.join(", ") || "—"}</td>
                  <td className="mono small">{d.adaptation_no ?? "未声明"}</td>
                  <td className="small">{d.allowed_interfaces.join(", ") || "（无→不兼容）"}</td>
                  <td>{d.already_in_baseline ? "是" : "否"}</td>
                </tr>))}
            </tbody>
          </table>
          <div className="small muted">候选完整组：
            {preview.candidate_groups.map((g) => g.group_ref).join(", ") || "无"}</div>
        </div>
      )}
    </Card>
  );
}

// --- 回移申请 ------------------------------------------------------------------

function BackportCard({ ctx, board }: { ctx: Ctx; board: LineBoard }) {
  const me = ctx.data.me;
  const [kind, setKind] = useState<"minimum" | "full_group">("minimum");
  const [groupId, setGroupId] = useState<number>(ctx.data.maintRepo.groups[0]?.id ?? 1);
  const [changes, setChanges] = useState("");
  const [defectId, setDefectId] = useState<number | "">("");

  return (
    <Card title="③ 开发者回移申请（三项检查 + 两种交付粒度工作清单）">
      {me.role === "developer" && board.line.state === "active" && (
        <Row>
          <Field label="交付粒度">
            <select value={kind} onChange={(e) => setKind(e.target.value as "minimum" | "full_group")}>
              <option value="minimum">minimum 最小集合（修复+必需前置，带组合证明，回归小）</option>
              <option value="full_group">full_group 完整补丁组（免取证，回归大，带更多改动）</option>
            </select>
          </Field>
          {kind === "full_group" && (
            <Field label="补丁组">
              <select value={groupId} onChange={(e) => setGroupId(Number(e.target.value))}>
                {ctx.data.maintRepo.groups.map((g) => <option key={g.id} value={g.id}>
                  {g.group_ref} [{g.members.join(",")}]</option>)}
              </select>
            </Field>
          )}
          <Field label="最小集合改动（留空=自动闭包；可故意漏 P 演示拒绝）">
            <input value={changes} onChange={(e) => setChanges(e.target.value)} placeholder="如 F（漏 P）或 P, F" />
          </Field>
          <Field label="关联缺陷 id"><input type="number" style={{ width: 90 }} value={defectId}
            onChange={(e) => setDefectId(e.target.value === "" ? "" : Number(e.target.value))} /></Field>
          <button onClick={() => act(ctx, () => api.post("/api/maintenance/backports", {
            line_id: board.line.id, target_change_ref: "F", delivery_kind: kind,
            requested_changes: changes ? changes.split(",").map((s) => s.trim()).filter(Boolean) : [],
            group_id: kind === "full_group" ? groupId : null,
            defect_id: defectId === "" ? null : defectId,
          }), "回移申请已提交（见三项检查结论）")}>提出回移集合</button>
        </Row>
      )}
      <table>
        <thead><tr><th>申请</th><th>粒度/集合</th><th>状态</th><th>QA 工作（分钟）/客户收到</th>
          <th>缺口与结论</th><th>操作</th></tr></thead>
        <tbody>
          {[...board.requests].reverse().map((r) => (
            <tr key={r.id}>
              <td className="mono">{r.req_no}<div className="small muted">基线 seq={r.baseline_seq}</div></td>
              <td className="small">{r.delivery_kind}<br /><span className="mono">[{r.requested_changes.join(", ")}]</span></td>
              <td><Badge value={r.state} /></td>
              <td className="small">
                证明 {r.work_plan.combination_proof_items} 项/{r.work_plan.combination_proof_minutes}分
                + 回归 {r.work_plan.regression_items} 项/{r.work_plan.regression_minutes}分
                <div>共 <strong>{r.work_plan.total_qa_minutes}</strong> 分钟；客户收 {r.work_plan.customer_receives_count} 项</div>
              </td>
              <td className="small">
                {[...r.missing_dependencies, ...r.conflicts, ...r.baseline_issues].map((x, i) => (
                  <div key={i} style={{ color: "var(--bad)" }}>• {x.message}</div>))}
                {r.decision_note && <div className="muted">{r.decision_note}</div>}
                {r.duplicate_of_id && <div className="muted">重复于申请 #{r.duplicate_of_id}</div>}
              </td>
              <td>{r.state === "accepted" && me.role === "developer" && (
                <button onClick={() => act(ctx, () => api.post("/api/maintenance/builds",
                  { request_id: r.id }), "维护线自己的不可变构建已生成")}>生成维护构建</button>)}</td>
            </tr>
          ))}
          {board.requests.length === 0 && <tr><td colSpan={6} className="muted">暂无回移申请。</td></tr>}
        </tbody>
      </table>
    </Card>
  );
}

// --- 维护构建清单 + 独立 QA + 批准 ----------------------------------------------

function BuildQaCard({ ctx, board }: { ctx: Ctx; board: LineBoard }) {
  const me = ctx.data.me;
  return (
    <Card title="④ 维护构建清单 · 独立 QA（不引用主线 RUN）· 发布批准">
      {board.builds.length === 0 && <p className="muted small">暂无维护构建。</p>}
      {[...board.builds].reverse().map((b) => (
        <div key={b.build_id} className="msg">
          <div className="row" style={{ alignItems: "center" }}>
            <strong className="mono">{b.build_no}</strong>
            <Badge value={b.candidate_state} />
            <span className="small">
              {b.delivery_kind} · 基线 seq={b.baseline_seq} ·
              改动 [{b.changes.join(", ")}] · 适配 {JSON.stringify(b.adaptation_nos)}
            </span>
            {b.faults.length > 0 && <Badge value="failed" />}
          </div>
          <table>
            <thead><tr><th>独立 QA 运行</th><th>条目进度</th><th>总工时</th><th>状态</th></tr></thead>
            <tbody>
              {b.qa_runs.map((r) => (
                <tr key={r.run_id}>
                  <td className="mono small">{r.run_no}</td>
                  <td>{r.passed_items}/{r.total_items} 条
                    （证明+回归，每条 2 分钟）</td>
                  <td>{r.total_minutes} 模拟分钟</td>
                  <td><Badge value={r.state} /></td>
                </tr>))}
              {b.qa_runs.length === 0 && <tr><td colSpan={4} className="muted small">尚无本构建上的独立 QA（主线通过不可替代）</td></tr>}
            </tbody>
          </table>
          <div className="row">
            {me.role === "qa" && (
              <button className="secondary" onClick={() => act(ctx, () => api.post(
                "/api/maintenance/qa-runs", { build_id: b.build_id }),
                "独立 QA 已入队（用模拟时钟推进，每条目 2 分钟）")}>
                发起独立 QA
              </button>)}
            {me.role === "release" && (
              <button disabled={b.candidate_state === "approved"}
                onClick={() => act(ctx, () => api.post(
                  `/api/maintenance/builds/${b.build_id}/approve`,
                  { note: "维护线独立 QA 全通过" }), "维护构建已批准")}>
                批准为维护候选
              </button>)}
            {me.role === "qa" && (
              <button className="danger" onClick={() => act(ctx, () => api.post(
                "/api/maintenance/faults",
                { build_id: b.build_id, note: "补丁后发现新故障，登记用于追溯" }),
                "新故障已登记到该维护构建")}>登记新故障</button>)}
          </div>
        </div>
      ))}
    </Card>
  );
}

// --- 逐线安装进度 + 客服回告门禁 + 撤线 ------------------------------------------

function InstallationCard({ ctx, board }: { ctx: Ctx; board: LineBoard }) {
  const me = ctx.data.me;
  const approvedBuilds = board.builds.filter((b) => b.candidate_state === "approved");
  const [buildId, setBuildId] = useState<number>(approvedBuilds[0]?.build_id ?? 0);
  const [customer, setCustomer] = useState("Acme");
  const [delay, setDelay] = useState(0);

  return (
    <Card title="⑤ 逐线目标安装进度（真实回执匹配后才回告旧版报告）">
      {me.role === "release" && board.line.state === "active" && (
        <Row>
          <Field label="已批准维护构建">
            <select value={buildId} onChange={(e) => setBuildId(Number(e.target.value))}>
              {approvedBuilds.map((b) => <option key={b.build_id} value={b.build_id}>
                {b.build_no} [{b.changes.join(",")}]</option>)}
            </select>
          </Field>
          <Field label="目标客户"><input value={customer}
            onChange={(e) => setCustomer(e.target.value)} /></Field>
          <Field label="回执迟到分钟（0=即时）"><input type="number" style={{ width: 110 }}
            value={delay} onChange={(e) => setDelay(Number(e.target.value))} /></Field>
          <button onClick={() => act(ctx, () => api.post("/api/maintenance/installations", {
            build_id: buildId, target_customer: customer, delay_minutes: delay,
          }), "安装申请已登记（迟到回执在模拟时钟推进后到达）")}>
            登记目标安装
          </button>
        </Row>
      )}
      <table>
        <thead><tr><th>安装号</th><th>维护构建</th><th>目标</th><th>申请→回执</th>
          <th>状态/匹配</th><th>说明</th></tr></thead>
        <tbody>
          {[...board.installations].reverse().map((i) => (
            <tr key={i.install_id}>
              <td className="mono small">{i.install_no}</td>
              <td className="mono small">{i.build_no}</td>
              <td className="small">{i.customer}@{i.version}</td>
              <td className="small">t={i.requested_at} → {i.receipt_at ?? "等待中"}{i.delay_minutes ? `（迟到${i.delay_minutes}）` : ""}</td>
              <td><Badge value={i.state} /> {i.matched ? "✓" : i.state === "pending" ? "…" : "✗"}</td>
              <td className="small muted">{i.note}</td>
            </tr>))}
          {board.installations.length === 0 && <tr><td colSpan={6} className="muted">暂无安装。</td></tr>}
        </tbody>
      </table>
      <div className="row">
        <span className={`config-chip ${board.defect_status.fixed ? "good" : "block"}`}>
          本线缺陷结论：{board.defect_status.explanation}
        </span>
        {me.role === "support" && (
          <button className="secondary" onClick={() => act(ctx, async () => {
            try {
              const r = await api.post<{ allowed: boolean }>(
                `/api/maintenance/support-report?line_id=${board.line.id}&defect_id=${board.defect_status.defect_id ?? 1}`);
              ctx.notify(`允许回告：${JSON.stringify(r)}`);
            } catch (e) { alert((e as Error).message); }
            await ctx.refresh();
          })}>
            客服尝试就该旧版回告
          </button>)}
      </div>
    </Card>
  );
}

// --- 新故障追溯 ----------------------------------------------------------------

function TraceCard({ ctx }: { ctx: Ctx }) {
  const [ref, setRef] = useState("F");
  const [result, setResult] = useState<{ contained_in: Array<{
    line_key: string; line_state: string; build_no: string; adaptation_no: string;
    changes: string[]; candidate_state: string; faults: unknown[];
    installed_targets: Array<{ install_no: string; customer: string; version: string; state: string }>;
  }> } | null>(null);

  return (
    <Card title="⑥ 新故障追溯（按维护构建真实包含的改动，不按版本名/主线父子关系猜）">
      <Row>
        <Field label="要追溯的改动">
          <select value={ref} onChange={(e) => setRef(e.target.value)}>
            {ctx.data.maintRepo.changes.map((c) => <option key={c.change_ref}
              value={c.change_ref}>{c.change_ref}</option>)}
          </select>
        </Field>
        <button onClick={() => act(ctx, async () => {
          setResult(await api.get(`/api/maintenance/trace/${ref}`));
        }, "追溯完成")}>追溯包含该改动的维护构建</button>
      </Row>
      {result && (
        <table>
          <thead><tr><th>维护线</th><th>维护构建/适配号</th><th>候选</th><th>故障</th><th>已安装目标</th></tr></thead>
          <tbody>
            {result.contained_in.map((h) => (
              <tr key={h.build_no}>
                <td className="small">{h.line_key} <Badge value={h.line_state} /></td>
                <td className="mono small">{h.build_no}<div>{h.adaptation_no}</div></td>
                <td><Badge value={h.candidate_state} /></td>
                <td className="small">{(h.faults as Array<{ fault_ref: string }>).map((f) => f.fault_ref).join(", ") || "—"}</td>
                <td className="small">{h.installed_targets.map((t) =>
                  `${t.install_no}→${t.customer}@${t.version}(${t.state})`).join("；") || "无已安装目标"}</td>
              </tr>))}
            {result.contained_in.length === 0 && <tr><td colSpan={5} className="muted">没有维护构建包含该改动。</td></tr>}
          </tbody>
        </table>
      )}
    </Card>
  );
}
