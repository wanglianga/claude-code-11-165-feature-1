"""维护分支修复办理：端到端演示脚本（通过 HTTP 驱动，本地模拟仓库，不读真实 Git）。

用法（独立演示库 + 关闭/放慢后台节拍，用手动 tick 确定性驱动）：
  APP_DB_PATH=/workspace/165/data/demo_maint.db APP_TICK_SECONDS=1000000 \
    python -m uvicorn app.main:app --port 8000
  python scripts/demo_maintenance.py

覆盖：
1. 维护线目录/接口声明/依赖集合预览，同一 F 在两线的不同适配号
2. 最小集合 P/F：2 份组合适配证明 + 3 项回归 = 10 分钟，客户收到 2 项
3. 完整组 P/F/Q/R：凭组记录免取证，但 6 项回归 = 12 分钟，客户收到 4 项（非零测试）
4. 漏 P 拒回移；2.2 线 Q 与冻结接口互斥 → 完整组不适用并列出缺口
5. 组记录撤回 → 完整组失效；回移中基线升级 → 在途申请阻断、重提才可构建
6. 重复提交同一集合判重；旧线安装回执迟到，回执前报告保持等待
7. 新故障按真实包含改动的维护构建追溯；放弃支持后未安装申请关闭、报告保留未修解释
8. 逐线看板分清：哪条线真正获得修复、哪条仍在等待；主线通过不能代旧线通过
"""
from __future__ import annotations

import os
import sys
import time

import httpx

BASE = os.environ.get("DEMO_BASE", "http://127.0.0.1:8000")
L23, L22, GROUP_ID = 1, 2, 1


class Client:
    def __init__(self, name: str):
        self.name = name
        self.h = {"X-User-Name": name}

    def call(self, method: str, path: str, **kw):
        r = httpx.request(method, BASE + path, headers=self.h, timeout=20, **kw)
        if r.status_code >= 400:
            raise AssertionError(f"{self.name} {method} {path} -> {r.status_code} {r.text}")
        return r.json()

    def get(self, p): return self.call("GET", p)
    def post(self, p, body=None): return self.call("POST", p, json=body or {})


def must_4xx(c: Client, method: str, path: str, body, needle: str):
    r = httpx.request(method, BASE + path, headers=c.h, json=body, timeout=20)
    assert r.status_code in (400, 403, 404), f"期望 4xx，实际 {r.status_code}: {r.text}"
    assert needle in r.text, f"错误信息未包含「{needle}」：{r.text}"
    print(f"    ✓ 被拒({r.status_code})：{r.json()['detail'][:70]}")


def tick(c: Client, minutes: int):
    return c.post("/api/clock/tick", {"minutes": minutes})["sim_minute"]


def section(t: str):
    print("\n" + "=" * 76 + f"\n{t}\n" + "=" * 76)


def backport(c: Client, line_id: int, kind: str, *, changes=None, group_id=None, defect_id=1):
    body = {"line_id": line_id, "target_change_ref": "F", "delivery_kind": kind,
            "defect_id": defect_id}
    if changes is not None:
        body["requested_changes"] = changes
    if group_id is not None:
        body["group_id"] = group_id
    return c.post("/api/maintenance/backports", body)


def build(c: Client, request_id: int):
    return c.post("/api/maintenance/builds", {"request_id": request_id})


def qa_then_approve(quinn: Client, rita: Client, build_id: int, minutes: int):
    run = quinn.post("/api/maintenance/qa-runs", {"build_id": build_id})
    tick(quinn, minutes)
    run = next(x for x in quinn.get("/api/maintenance/qa-runs") if x["id"] == run["id"])
    assert run["state"] == "passed", run
    print(f"    独立 QA {run['run_no']}：{len(run['items'])} 条目 / "
          f"{run['total_minutes']} 模拟分钟，全部通过")
    rita.post(f"/api/maintenance/builds/{build_id}/approve", {"note": "维护线独立 QA 通过"})


def main() -> None:
    devlin, quinn, rita, sam, mara = (
        Client("devlin"), Client("quinn"), Client("rita"),
        Client("sam"), Client("mara"))
    alice = Client("alice")

    section("0. 主线缺陷（主线稍后会关闭，但旧维护版不会自动安全）")
    d = alice.post("/api/defects", {
        "product_id": 1, "title": "导出报表在移动端崩溃",
        "affected_versions": ["2.2.0", "2.3.0", "2.4.0"], "config": "iOS 18 Safari",
        "repro_steps": "1.打开报表 2.点导出 PDF",
        "expected_result": "正常下载 PDF", "actual_result": "白屏崩溃"})
    print(f"    {d['key']} 受影响版本={d['affected_versions']}")

    section("1. 维护线目录、接口声明与依赖集合预览（同一 F，不同适配号）")
    for line in devlin.get("/api/maintenance/lines"):
        print(f"    维护线 {line['key']}（{line['name']}）版本 {line['version']} "
              f"状态 {line['state']} 当前基线 seq={line['baseline_seq']}")
    repo = devlin.get("/api/maintenance/repo")
    print("    模拟仓库改动：", {c["change_ref"]: c["requires"] for c in repo["changes"]})
    pv23 = devlin.post("/api/maintenance/preview",
                       {"line_id": L23, "target_change_ref": "F"})
    pv22 = devlin.post("/api/maintenance/preview",
                       {"line_id": L22, "target_change_ref": "F"})
    a23 = {x["change_ref"]: x["adaptation_no"] for x in pv23["minimum_set_detail"]}
    a22 = {x["change_ref"]: x["adaptation_no"] for x in pv22["minimum_set_detail"]}
    print(f"    F 依赖闭包（最小集合）={pv23['minimum_set']}")
    print(f"    2.3 适配号 {a23} ｜ 2.2 适配号 {a22}（同一 F 适配号不同）")
    assert a23["F"] == "2.3-F1" and a22["F"] == "2.2-F7"

    section("2. 最小集合 P/F（2.3）：证明+回归工作清单，客户只收 2 项")
    req_min = backport(devlin, L23, "minimum")
    plan = req_min["work_plan"]
    print(f"    {req_min['req_no']} 状态={req_min['state']} 集合={req_min['requested_changes']}")
    print(f"    组合适配证明 {plan['combination_proof_items']} 项/{plan['combination_proof_minutes']} 分钟"
          f" + 指定回归 {plan['regression_items']} 项/{plan['regression_minutes']} 分钟"
          f" = 共 {plan['total_qa_minutes']} 分钟；客户实际收到 {plan['customer_receives_count']} 项")
    assert (plan["combination_proof_items"], plan["regression_items"],
            plan["total_qa_minutes"], plan["customer_receives_count"]) == (2, 3, 10, 2)
    b_min = build(devlin, req_min["id"])
    print(f"    构建清单 {b_min['build_no']}："
          f"{[e['change_ref'] + '→' + e['adaptation_no'] for e in b_min['manifest']['entries']]}")

    section("3. 主线/其他构建通过不能代旧线：无本线 QA 时批准被拒、客服回告被拒")
    must_4xx(rita, "POST", f"/api/maintenance/builds/{b_min['id']}/approve",
             {"note": ""}, "独立 QA")
    must_4xx(sam, "POST",
             f"/api/maintenance/support-report?line_id={L23}&defect_id={d['id']}",
             None, "尚无真实装入")

    section("4. 2.3 最小集合独立 QA（10 分钟）→ 批准 → 真实安装 → 客服可回告")
    qa_then_approve(quinn, rita, b_min["id"], minutes=10)
    inst = rita.post("/api/maintenance/installations",
                     {"build_id": b_min["id"], "target_customer": "Acme"})
    print(f"    {inst['install_no']} 状态={inst['state']} 匹配={inst['matched']} "
          f"目标={inst['target_customer']}@{inst['target_version']}")
    print("    客服回告：", sam.post(
        f"/api/maintenance/support-report?line_id={L23}&defect_id={d['id']}"))

    section("5. 完整补丁组 P/F/Q/R（2.3）：免组合取证，但 6 项回归=12 分钟，客户收 4 项")
    req_full = backport(devlin, L23, "full_group", group_id=GROUP_ID)
    plan = req_full["work_plan"]
    print(f"    {req_full['req_no']} 状态={req_full['state']} 集合={req_full['requested_changes']}")
    print(f"    组记录={plan['group_record_used']['record_id']} 免证明；"
          f"回归 {plan['regression_items']} 项/{plan['regression_minutes']} 分钟；"
          f"客户收到 {plan['customer_receives_count']} 项（含 Q/R 界面改进）")
    assert (plan["regression_items"], plan["total_qa_minutes"],
            plan["customer_receives_count"]) == (6, 12, 4)
    b_full = build(devlin, req_full["id"])
    qa_then_approve(quinn, rita, b_full["id"], minutes=12)

    section("6. 漏 P 拒回移；2.2 线 Q 与冻结接口互斥 → 完整组不适用")
    bad = backport(devlin, L23, "minimum", changes=["F"])
    print(f"    只提 F：{bad['state']}；缺口="
          f"{[x['message'] for x in bad['missing_dependencies']]}")
    assert bad["state"] == "rejected"
    conflict = backport(devlin, L22, "full_group", group_id=GROUP_ID)
    print(f"    2.2 完整组：{conflict['state']}")
    for x in conflict["conflicts"]:
        print(f"      - [{x['type']}] {x['message']}")
    must_4xx(devlin, "POST", "/api/maintenance/builds",
             {"request_id": conflict["id"]}, "不能生成构建")

    section("7. 2.2 改办合规最小集合（适配号不同）；重复提交同一集合判重")
    req22 = backport(devlin, L22, "minimum")
    b22 = build(devlin, req22["id"])
    print(f"    {b22['build_no']} 适配号={b22['adaptation_nos']}")
    qa_then_approve(quinn, rita, b22["id"], minutes=10)
    dup = backport(devlin, L22, "minimum")
    print(f"    重复申请 {dup['req_no']} 状态={dup['state']}，"
          f"指向 {dup['decision_note'][:40]}")
    assert dup["state"] == "duplicate"

    section("8. 组记录撤回 → 完整组在 2.3 不再适用（历史构建事实保留）")
    rec_id = devlin.get("/api/maintenance/repo")["group_records"][0]["id"]
    mara.post("/api/maintenance/group-records/withdraw",
              {"record_id": rec_id, "reason": "兼容环境复核发现界面回归"})
    after = backport(devlin, L23, "full_group", group_id=GROUP_ID)
    print(f"    撤回后完整组申请：{after['state']}；"
          f"{[x['message'] for x in after['conflicts']][0][:60]}")
    assert after["state"] == "rejected"

    section("9. 回移中基线升级：旧快照申请被阻断，按新基线重提后才可构建")
    # BR-1（第 2 节受理）快照停留在 seq=1；办理期间负责人把基线升级到 seq=2
    inflight = req_min
    mara.post("/api/maintenance/baseline-upgrade", {
        "line_id": L23, "new_included_changes": ["X-SEC"],
        "component_summary": {"core": "2.3.0-core.10"}, "reason": "安全补丁并入"})
    must_4xx(devlin, "POST", "/api/maintenance/builds",
             {"request_id": inflight["id"]}, "基线已升级")
    resub = backport(devlin, L23, "minimum")
    print(f"    重提申请基线 seq={resub['baseline_seq']}（原 seq={inflight['baseline_seq']}），"
          f"状态={resub['state']}（新基线同集合不算重复）")
    assert resub["state"] == "accepted" and resub["baseline_seq"] == 2
    b_re = build(devlin, resub["id"])
    print(f"    新基线构建 {b_re['build_no']} 基线 seq={b_re['baseline_seq']}")

    section("10. 旧线安装回执迟到：回执到达前该目标保持等待，不提前回告")
    late = rita.post("/api/maintenance/installations",
                     {"build_id": b_min["id"], "target_customer": "Globex",
                      "delay_minutes": 6})
    print(f"    {late['install_no']} 状态={late['state']} 回执时间={late['receipt_at']}"
          "（pending 期间不得把 Globex 旧版当作已修）")
    assert late["state"] == "pending" and late["receipt_at"] is None
    before = rita.get(f"/api/maintenance/lines/{L23}/board")
    waiting = next(i for i in before["installations"] if i["install_id"] == late["id"])
    print(f"    看板中该目标状态={waiting['state']}，说明：{waiting['note'][:46]}")
    tick(rita, 6)
    board23 = rita.get(f"/api/maintenance/lines/{L23}/board")
    got = next(i for i in board23["installations"] if i["install_id"] == late["id"])
    print(f"    迟到回执到达：状态={got['state']} 申请 t={got['requested_at']} → "
          f"回执 t={got['receipt_at']}")
    assert got["state"] == "success" and got["receipt_at"] - got["requested_at"] >= 6

    section("11. 新故障追溯：按真实包含改动的维护构建与已安装目标，不按版本名猜")
    quinn.post("/api/maintenance/faults",
               {"build_id": b_min["id"], "note": "补丁引入导出二次崩溃 NT-1"})
    trace = quinn.get("/api/maintenance/trace/F")
    for hit in trace["contained_in"]:
        print(f"    {hit['line_key']} 构建 {hit['build_no']}（适配 {hit['adaptation_no']}）"
              f"故障={[f['fault_ref'] for f in hit['faults']]} "
              f"已装目标={[t['install_no'] for t in hit['installed_targets']]}")
    assert {h["build_no"] for h in trace["contained_in"]} >= {b_min["build_no"], b22["build_no"]}

    section("12. 2.2 放弃支持：未安装申请关闭，既有用户报告保留未修解释")
    pending = rita.post("/api/maintenance/installations",
                        {"build_id": b22["id"], "target_customer": "Globex",
                         "delay_minutes": 8})
    print(f"    撤线前 {pending['install_no']} 状态={pending['state']}")
    rita.post("/api/maintenance/lines/abandon",
              {"line_id": L22, "reason": "2.2.x 停止维护，不再出补丁"})
    board22 = rita.get(f"/api/maintenance/lines/{L22}/board")
    closed = next(i for i in board22["installations"] if i["install_id"] == pending["id"])
    print(f"    撤线后该申请状态={closed['state']}；说明：{closed['note'][:50]}")
    must_4xx(sam, "POST",
             f"/api/maintenance/support-report?line_id={L22}&defect_id={d['id']}",
             None, "未修")

    section("13. 逐线看板：原报告分清哪条线真正修复、哪条仍在等待/未修")
    for line_id in (L23, L22):
        b = rita.get(f"/api/maintenance/lines/{line_id}/board?defect_id={d['id']}")
        print(f"    {b['line']['key']}（{b['line']['state']}）：{b['defect_status']['explanation']}；"
              f"匹配安装={b['defect_status']['matched_installations']}；"
              f"构建数={len(b['builds'])} 安装数={len(b['installations'])}")
    assert board23["defect_status"]["fixed"] is True
    assert board22["defect_status"]["fixed"] is False

    print("\n全部维护分支演示场景通过。\n")


if __name__ == "__main__":
    for _ in range(20):
        try:
            httpx.get(BASE + "/api/clock", headers={"X-User-Name": "quinn"}, timeout=3)
            break
        except Exception:
            time.sleep(0.5)
    main()
