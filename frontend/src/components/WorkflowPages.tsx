import { useEffect, useState } from "react";
import { api, Build, Change, Defect, Installation, Product, Run, TestCase } from "../api";
import { PlatformData } from "../store";
import { Badge, Card, ErrorBox, Field, Row } from "../ui";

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

// ====================== 缺陷内：QA 与构建面板 ================================

export function DefectQaPanel({ ctx, defect, product, builds }: {
  ctx: Ctx; defect: Defect; product: Product; builds: Build[];
}) {
  const me = ctx.data.me;
  const [changeDesc, setChangeDesc] = useState("");
  const [cases, setCases] = useState<TestCase[]>([]);
  const [caseForm, setCaseForm] = useState({
    config_key: product.current_support_configs[0] ?? "",
    test_input: "", expected_output: "", title: "",
  });

  const loadCases = () => api.get<TestCase[]>(
    `/api/defects/${defect.id}/test-cases?include_archived=true`).then(setCases);
  useEffect(() => { loadCases(); }, [defect.id]);
  const activeCases = cases.filter((c) => !c.archived);

  const [changes, setChanges] = useState<Change[]>([]);
  const loadChanges = () => api.get<Change[]>(
    `/api/defects/${defect.id}/changes`).then((cs) => {
      setChanges(cs);
      if (cs.length) setChangeId(cs[cs.length - 1].id);
    });
  useEffect(() => { loadChanges(); }, [defect.id]);
  const [changeId, setChangeId] = useState<number | "">("");
  const [editionText, setEditionText] = useState("{}");
  const [runInject, setRunInject] = useState({ delay: 0, contamination: "", timeout: "" });
  const [supportKeys, setSupportKeys] = useState(product.current_support_configs.join(", "));
  const [supportReason, setSupportReason] = useState("");

  function fillPassingEdition() {
    const ed: Record<string, Record<string, string>> = {};
    activeCases.forEach((c) => {
      ed[c.config_key] = { [c.test_input]: c.expected_output };
    });
    setEditionText(JSON.stringify(ed, null, 2));
  }

  return (
    <div className="grid two">
      {me.role === "developer" && (
        <Card title="开发者：提交修复改动（明确改动号）">
          <Field label="改动说明"><textarea value={changeDesc}
            onChange={(e) => setChangeDesc(e.target.value)} /></Field>
          <button onClick={() => act(ctx, async () => {
            await api.post<{ id: number }>("/api/changes",
              { defect_id: defect.id, description: changeDesc });
            setChangeDesc("");
            await loadChanges();
          }, "改动已提交")}>提交改动 CHG-n</button>
        </Card>
      )}

      {me.role === "qa" && (
        <Card title="QA：可执行虚构测试步骤与预期（每配置一条）">
          <Field label="配置">
            <select value={caseForm.config_key}
              onChange={(e) => setCaseForm({ ...caseForm, config_key: e.target.value })}>
              {product.configs.map((c) => <option key={c.key} value={c.key}>{c.name}</option>)}
            </select>
          </Field>
          <Row>
            <Field label="用例标题"><input value={caseForm.title}
              onChange={(e) => setCaseForm({ ...caseForm, title: e.target.value })} /></Field>
            <Field label="测试输入"><input value={caseForm.test_input}
              onChange={(e) => setCaseForm({ ...caseForm, test_input: e.target.value })} /></Field>
          </Row>
          <Field label="预期输出"><input value={caseForm.expected_output}
            onChange={(e) => setCaseForm({ ...caseForm, expected_output: e.target.value })} /></Field>
          <button onClick={() => act(ctx, () => api.post("/api/test-cases", {
            defect_id: defect.id, title: caseForm.title || `验收 ${caseForm.config_key}`,
            config_key: caseForm.config_key, test_input: caseForm.test_input,
            expected_output: caseForm.expected_output,
          }).then(loadCases), "测试用例 v1 已创建")}>创建用例</button>

          <div className="divider" />
          <table>
            <thead><tr><th>配置</th><th>版本</th><th>输入 / 预期</th><th>QA 自改预期</th></tr></thead>
            <tbody>
              {activeCases.map((c) => (
                <QaCaseRow key={c.id} c={c} ctx={ctx} reload={loadCases} />
              ))}
            </tbody>
          </table>
          <p className="small muted">修改预期会归档旧版本并新建 v+1，保留 edit_reason 历史。</p>
        </Card>
      )}

      {me.role === "developer" && (
        <Card title="开发者：生成不可变构建（改代码即新构建，不继承 QA）">
          <Field label="基于改动">
            <select value={changeId} onChange={(e) => setChangeId(Number(e.target.value))}>
              <option value="">请选择改动</option>
              {changes.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.change_no} · {c.developer.name} · {c.description}
                </option>
              ))}
            </select>
          </Field>
          <Field label="虚构代码行为 code_edition（按配置/输入→实际输出）">
            <textarea className="mono" rows={6} value={editionText}
              onChange={(e) => setEditionText(e.target.value)} />
          </Field>
          <div className="row">
            <button className="secondary" onClick={fillPassingEdition}>按当前用例生成全通过行为</button>
            <button onClick={() => act(ctx, () => api.post("/api/builds", {
              change_id: changeId,
              code_edition: JSON.parse(editionText),
              config_summary: Object.fromEntries(product.current_support_configs.map(
                (k) => [k, "renderer=1.8.2"])),
            }), "新不可变构建已生成（QA 证据从零开始）")}>生成构建 B-n</button>
          </div>
        </Card>
      )}

      {me.role === "qa" && (
        <Card title="QA：发起验收运行（共享串行；可注入演示条件）">
          <Field label="选择构建">
            <select id="run-build">
              {builds.map((b) => <option key={b.id} value={b.id}>
                {b.build_no} · {b.developer.name} · {b.candidate_state}</option>)}
            </select>
          </Field>
          <Row>
            <Field label="迟回分钟（旧运行迟回）"><input type="number" min={0}
              value={runInject.delay}
              onChange={(e) => setRunInject({ ...runInject, delay: Number(e.target.value) })} /></Field>
            <Field label="清场污染配置"><input placeholder="如 web-safari"
              value={runInject.contamination}
              onChange={(e) => setRunInject({ ...runInject, contamination: e.target.value })} /></Field>
            <Field label="超时配置"><input placeholder="如 web-chrome"
              value={runInject.timeout}
              onChange={(e) => setRunInject({ ...runInject, timeout: e.target.value })} /></Field>
          </Row>
          <button onClick={() => act(ctx, () => api.post("/api/runs", {
            build_id: Number((document.getElementById("run-build") as HTMLSelectElement).value),
            delay_minutes: runInject.delay,
            contamination_config: runInject.contamination || null,
            timeout_config: runInject.timeout || null,
          }), "运行已入队（有空闲槽立即开工）")}>发起运行 RUN-n</button>

          <div className="divider" />
          <Field label="批准前调整支持配置集合（逗号分隔 key）">
            <input value={supportKeys} onChange={(e) => setSupportKeys(e.target.value)} />
          </Field>
          <Field label="变更原因"><input value={supportReason}
            onChange={(e) => setSupportReason(e.target.value)} /></Field>
          <button className="secondary" onClick={() => act(ctx, () => api.post(
            "/api/support-configs", {
              product_id: product.id,
              config_keys: supportKeys.split(",").map((s) => s.trim()).filter(Boolean),
              reason: supportReason,
            }), "支持配置集合已产生新版本化修订")}>提交支持配置修订</button>
        </Card>
      )}

      <Card title="本缺陷构建与当前有效 QA 证据">
        <table>
          <thead><tr><th>构建</th><th>开发者/改动</th><th>必验配置快照</th>
            <th>通过/阻塞</th><th>候选状态</th></tr></thead>
          <tbody>
            {builds.map((b) => (
              <tr key={b.id}>
                <td className="mono">{b.build_no}</td>
                <td>{b.developer.name}<br /><span className="small mono">{b.change_no}</span></td>
                <td className="small">{b.required_configs.join(", ")}</td>
                <td>
                  <div className="pill-list">
                    {b.qa_summary.required_configs.map((k) => (
                      <span key={k} className={`config-chip ${
                        b.qa_summary.passed_configs.includes(k) ? "good" : "block"}`}>
                        {k}: {b.qa_summary.per_config[k]
                          ? String((b.qa_summary.per_config[k] as { state: string }).state)
                          : "缺证据"}</span>
                    ))}
                  </div>
                </td>
                <td><Badge value={b.candidate_state} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}

function QaCaseRow({ c, ctx, reload }: {
  c: TestCase; ctx: Ctx; reload: () => void;
}) {
  const [exp, setExp] = useState(c.expected_output);
  const [reason, setReason] = useState("");
  return (
    <tr>
      <td className="small">{c.config_key}</td>
      <td>v{c.version}</td>
      <td className="small mono">{c.test_input} → {c.expected_output}</td>
      <td>
        <input value={exp} onChange={(e) => setExp(e.target.value)} placeholder="新预期" />
        <input value={reason} onChange={(e) => setReason(e.target.value)}
          placeholder="修改原因" style={{ marginTop: 4 }} />
        <button className="secondary" style={{ marginTop: 4 }}
          onClick={() => act(ctx, () => api.post(`/api/test-cases/${c.id}/edit`, {
            expected_output: exp, edit_reason: reason,
          }).then(reload), "旧版本已归档，新版本生效")}>改预期</button>
      </td>
    </tr>
  );
}

// ====================== 缺陷内：安装与客服回告 ==============================

export function DefectReleasePanel({ ctx, defect, builds }: {
  ctx: Ctx; defect: Defect; builds: Build[];
}) {
  const me = ctx.data.me;
  const [installForm, setInstallForm] = useState({
    build_id: builds[0]?.id ?? 0, target_customer: defect.reporter.customer ?? "Acme",
    target_version: defect.affected_versions[0] ?? "", requested_config: "web-chrome",
    returned_build_no: "", returned_config: "", force_fail: false,
  });
  const defectInstalls = ctx.data.installations.filter((i) =>
    builds.some((b) => b.id === i.build_id));

  return (
    <div className="grid two">
      {me.role === "release" && (
        <Card title="发布员：候选批准门禁">
          <p className="small muted">
            全部必验项对<b>同一构建</b>通过、且构建快照与当前支持配置集合一致，才能批准。
          </p>
          {builds.map((b) => (
            <div key={b.id} className="msg">
              <div className="row" style={{ alignItems: "center" }}>
                <strong className="mono">{b.build_no}</strong>
                <Badge value={b.candidate_state} />
                <span className="small">
                  all_passed={String(b.qa_summary.all_passed)} ·
                  阻塞 {b.qa_summary.blocking_configs.join(",") || "无"} ·
                  缺失 {b.qa_summary.missing_configs.join(",") || "无"}
                </span>
                <button disabled={b.candidate_state === "approved"}
                  onClick={() => act(ctx, () => api.post(`/api/builds/${b.id}/approve`,
                    { note: "发布员确认全配置同构建通过" }), "候选已批准")}>
                  批准为候选</button>
              </div>
            </div>
          ))}
        </Card>
      )}

      {me.role === "release" && (
        <Card title="发布员：模拟目标安装（不碰真实机器）">
          <Field label="已批准构建">
            <select value={installForm.build_id}
              onChange={(e) => setInstallForm({ ...installForm, build_id: Number(e.target.value) })}>
              {builds.map((b) => <option key={b.id} value={b.id}>{b.build_no}（{b.candidate_state}）</option>)}
            </select>
          </Field>
          <Row>
            <Field label="目标客户"><input value={installForm.target_customer}
              onChange={(e) => setInstallForm({ ...installForm, target_customer: e.target.value })} /></Field>
            <Field label="目标版本"><input value={installForm.target_version}
              onChange={(e) => setInstallForm({ ...installForm, target_version: e.target.value })} /></Field>
            <Field label="请求配置"><input value={installForm.requested_config}
              onChange={(e) => setInstallForm({ ...installForm, requested_config: e.target.value })} /></Field>
          </Row>
          <Row>
            <Field label="回传构建号（留空=正确；填错=装错目标）"><input value={installForm.returned_build_no}
              onChange={(e) => setInstallForm({ ...installForm, returned_build_no: e.target.value })} /></Field>
            <Field label="回传配置（留空=正确）"><input value={installForm.returned_config}
              onChange={(e) => setInstallForm({ ...installForm, returned_config: e.target.value })} /></Field>
          </Row>
          <label className="small"><input type="checkbox" style={{ width: "auto" }}
            checked={installForm.force_fail}
            onChange={(e) => setInstallForm({ ...installForm, force_fail: e.target.checked })} />
            {" "}模拟目标机安装失败</label>
          <div style={{ marginTop: 8 }}>
            <button onClick={() => act(ctx, () => api.post("/api/installations", {
              ...installForm,
              returned_build_no: installForm.returned_build_no || null,
              returned_config: installForm.returned_config || null,
            }), "安装事实已登记")}>登记模拟安装</button>
          </div>
        </Card>
      )}

      <Card title="安装事实与版本范围关闭">
        <table>
          <thead><tr><th>安装号</th><th>目标</th><th>请求→回传</th><th>状态</th></tr></thead>
          <tbody>
            {defectInstalls.map((i) => (
              <tr key={i.id}>
                <td className="mono">{i.install_no}</td>
                <td>{i.target_customer}@{i.target_version}</td>
                <td className="small">
                  {i.build_no}/{i.requested_config} → {i.returned_build_no ?? "—"}/{i.returned_config ?? "—"}
                </td>
                <td><Badge value={i.state} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="small muted">只关闭匹配安装覆盖到的目标版本；其他旧版本仍显示受影响。</p>
      </Card>

      {me.role === "support" && (
        <Card title="客服：回告前门禁（无匹配安装不得提前关报告）">
          {defect.coverage.map((c) => (
            <div key={c.version} className="msg">
              <div className="row" style={{ alignItems: "center" }}>
                <strong>版本 {c.version}</strong>
                <Badge value={c.covered ? "success" : "failed"} />
                <span className="small muted">
                  {c.covered ? `安装事实 #${c.installation_id} 已证实` : "尚无匹配安装，禁止对外回告"}
                </span>
                <button className="secondary" onClick={() => act(ctx,
                  () => api.post(
                    `/api/support/close-attempt?defect_id=${defect.id}&version=${encodeURIComponent(c.version)}`),
                  "该版本可对外回告")}>
                  尝试回告/关闭
                </button>
              </div>
            </div>
          ))}
        </Card>
      )}
    </div>
  );
}

// ====================== 运行证据总览页 =======================================

export function RunsPage({ ctx }: { ctx: Ctx }) {
  const runs = [...ctx.data.runs].reverse();
  return (
    <div className="grid">
      {runs.map((r) => <RunCard key={r.id} run={r} ctx={ctx} />)}
      {runs.length === 0 && <Card><p className="muted">暂无运行。</p></Card>}
    </div>
  );
}

function RunCard({ run, ctx }: { run: Run; ctx: Ctx }) {
  return (
    <Card title={`${run.run_no} · 构建 ${run.build_no}`}
      extra={<><Badge value={run.state} />
        <span className="small muted">槽 {run.slot ?? "—"} · 域 <span className="mono">{run.data_domain ?? "—"}</span></span></>}>
      <table>
        <thead><tr><th>#</th><th>配置</th><th>状态</th><th>阶段进入</th>
          <th>实际输出 / 失败原因</th><th>隔离校验与记录</th><th>超时定论</th></tr></thead>
        <tbody>
          {run.config_results.map((x) => (
            <tr key={x.id}>
              <td>{x.seq + 1}</td>
              <td className="small">{x.config_key}</td>
              <td><Badge value={x.state} /></td>
              <td>{x.phase_entered_at ?? "—"}</td>
              <td className="small">
                {x.actual_output && <div className="mono">实际：{x.actual_output}</div>}
                {x.failure_reason && <div style={{ color: "var(--bad)" }}>{x.failure_reason}</div>}
              </td>
              <td className="small">
                {x.isolation_check.clean !== undefined && (
                  <div>清场干净：{x.isolation_check.clean ? "是" : "否（拒收）"}</div>
                )}
                {x.records.length > 0 && <div className="muted">本环境记录 {x.records.length} 条</div>}
              </td>
              <td>
                {x.state === "timeout_pending" && ctx.data.me.role === "qa" && (
                  <div className="row" style={{ flexDirection: "column", gap: 6 }}>
                    <button onClick={() => act(ctx, () => api.post("/api/runs/timeout-resolve",
                      { result_id: x.id, verdict: "passed", note: "原操作查询恢复确认通过" }),
                      "已依据原操作查询定论（未重跑）")}>恢复→通过</button>
                    <button className="danger" onClick={() => act(ctx, () => api.post(
                      "/api/runs/timeout-resolve",
                      { result_id: x.id, verdict: "failed", note: "原操作日志显示异常" }),
                      "已定论失败（保留原失败）")}>恢复→失败</button>
                  </div>
                )}
                {x.resolved_note && <span className="small">{x.resolved_note}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

// ====================== 安装总览页 ===========================================

export function InstallationsPage({ ctx }: { ctx: Ctx }) {
  return (
    <Card title="全部模拟安装事实">
      <table>
        <thead><tr><th>安装号</th><th>构建</th><th>客户/版本</th><th>请求</th>
          <th>目标回传</th><th>匹配</th><th>状态</th><th>说明</th></tr></thead>
        <tbody>
          {[...ctx.data.installations].reverse().map((i: Installation) => (
            <tr key={i.id}>
              <td className="mono">{i.install_no}</td>
              <td className="mono">{i.build_no}</td>
              <td>{i.target_customer}@{i.target_version}</td>
              <td className="small">{i.requested_config}</td>
              <td className="small">{i.returned_build_no ?? "—"}/{i.returned_config ?? "—"}</td>
              <td>{i.matched ? "✓" : "✗"}</td>
              <td><Badge value={i.state} /></td>
              <td className="small muted">{i.note}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

// ====================== 事件历史页 ===========================================

export function EventsPage({ ctx }: { ctx: Ctx }) {
  return (
    <Card title="事件日志（历史解释，只增不改）">
      <div className="timeline">
        {[...ctx.data.events].reverse().map((e) => (
          <div key={e.id} className="ev">
            <div className="small muted">t={e.ts} · {e.category} · {e.actor?.display_name ?? "系统"}</div>
            <div>{e.message}</div>
          </div>
        ))}
      </div>
    </Card>
  );
}
