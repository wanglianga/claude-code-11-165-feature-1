"""端到端演示脚本（通过 HTTP 驱动，不接触真实仓库/生产机器）。

用法（先以独立演示库启动后端，并把节拍调得很慢以免后台干扰）：
  APP_DB_PATH=/workspace/165/data/demo.db APP_TICK_SECONDS=1000000 \
    python -m uvicorn app.main:app --port 8000
  python scripts/demo.py

覆盖场景：报缺与公开回复、复现失败待补、内部讨论隔离、跨客户附件授权、
两个开发者各出构建、QA 自改预期留痕、旧运行迟回、清场污染→隔离失败、
超时待查与恢复（不重跑）、批准前支持配置变化阻断、装错目标不匹配、
客服提前关报告被拒、按版本范围关闭（一处安装不当作全员更新）。
"""
from __future__ import annotations

import os
import sys
import time

import httpx

BASE = os.environ.get("DEMO_BASE", "http://127.0.0.1:8000")
CONFIGS = ["web-chrome", "web-safari", "mobile-ios"]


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
    print(f"    ✓ 被拒({r.status_code})：{r.json()['detail'][:60]}")


def tick(c: Client, minutes: int):
    return c.post("/api/clock/tick", {"minutes": minutes})["sim_minute"]


def section(t: str):
    print("\n" + "=" * 72 + f"\n{t}\n" + "=" * 72)


def main() -> None:
    alice, bob = Client("alice"), Client("bob")
    devlin, devra = Client("devlin"), Client("devra")
    quinn, rita, sam = Client("quinn"), Client("rita"), Client("sam")

    section("1. 报告人报缺（产品/版本/配置/复现/期待/实际）")
    d = alice.post("/api/defects", {
        "product_id": 1, "title": "导出报表在移动端崩溃",
        "affected_versions": ["2.3.0", "2.4.0"], "config": "iOS 18 Safari",
        "repro_steps": "1.打开报表 2.点导出 PDF",
        "expected_result": "正常下载 PDF", "actual_result": "白屏崩溃"})
    defect_id = d["id"]
    print(f"    {d['key']} 状态={d['status']} 受影响版本={d['affected_versions']}")

    section("2. 复现失败→待补资料（不当误报），随后复现成功")
    r = quinn.post(f"/api/defects/{defect_id}/repro",
                   {"verdict": "failed_pending_info", "note": "缺测试账号"})
    print(f"    复现失败后状态={r['status']}（仍未关闭 closed_at={r['closed_at']}）")
    r = quinn.post(f"/api/defects/{defect_id}/repro",
                   {"verdict": "reproduced", "note": "稳定复现"})
    print(f"    复现成功后状态={r['status']}")

    section("3. 内部讨论与公开回复分离；报告人看不到内部讨论")
    devlin.post(f"/api/defects/{defect_id}/messages",
                {"kind": "internal", "body": "根因：渲染器空指针"})
    sam.post(f"/api/defects/{defect_id}/messages",
             {"kind": "public", "body": "已受理，本周给进展"})
    kinds_internal = {m["kind"] for m in devlin.get(f"/api/defects/{defect_id}/messages")}
    kinds_reporter = {m["kind"] for m in alice.get(f"/api/defects/{defect_id}/messages")}
    print(f"    内部视角消息类型={kinds_internal}；报告人视角={kinds_reporter}")
    assert kinds_reporter == {"public"}

    section("4. 跨客户附件：未授权不可见，授权后可见")
    att = bob.post(f"/api/defects/{defect_id}/attachments", {
        "filename": "globex.log", "content": "SECRET", "owner_customer": "Globex"})
    assert alice.get(f"/api/defects/{defect_id}/attachments") == []
    assert devlin.get(f"/api/defects/{defect_id}/attachments") == []
    quinn.post("/api/attachments/grant",
               {"attachment_id": att["id"], "user_id": 3})  # 3 = devlin（内部处理人）
    seen = devlin.get(f"/api/defects/{defect_id}/attachments")
    print(f"    授权后 devlin 可见附件内容={seen[0]['content']}")

    section("5. 两个开发者各出构建（改动号明确；新构建不继承 QA）")
    chg1 = devlin.post("/api/changes",
                       {"defect_id": defect_id, "description": "渲染器空指针修复"})
    chg2 = devra.post("/api/changes",
                      {"defect_id": defect_id, "description": "导出内存对齐修复"})
    inputs = {k: f"export@{k}" for k in CONFIGS}
    edition = {k: {v: v + "::OK"} for k, v in inputs.items()}

    def build(c: Client, chg_id: int):
        return c.post("/api/builds", {"change_id": chg_id, "code_edition": edition,
                                      "config_summary": {k: "renderer=1.8.2" for k in CONFIGS}})

    b1, b2 = build(devlin, chg1["id"]), build(devra, chg2["id"])
    print(f"    {b1['build_no']}({b1['developer']['name']}) / "
          f"{b2['build_no']}({b2['developer']['name']})；必验快照={b1['required_configs']}")
    print(f"    新构建初始 QA 缺失配置={b2['qa_summary']['missing_configs']}（不继承）")

    section("6. QA 编写可执行用例，并自改预期（历史留痕）")
    for k, v in inputs.items():
        quinn.post("/api/test-cases", {"defect_id": defect_id, "title": f"验收{k}",
                   "config_key": k, "test_input": v, "expected_output": v + "::OK"})
    cases = quinn.get(f"/api/defects/{defect_id}/test-cases")
    chrome = next(c for c in cases if c["config_key"] == "web-chrome")
    new_case = quinn.post(f"/api/test-cases/{chrome['id']}/edit",
                          {"expected_output": "CORRECTED-EXPECTATION",
                           "edit_reason": "原始预期写错"})
    print(f"    旧 v{chrome['version']} 归档 → 新 v{new_case['version']}，"
          f"edited_from={new_case['edited_from_id']}")
    # 改回正确预期以便后续全通过
    quinn.post(f"/api/test-cases/{new_case['id']}/edit",
               {"expected_output": inputs["web-chrome"] + "::OK",
                "edit_reason": "恢复为正确预期"})

    section("7. 旧运行迟回（delay=3）：首配置结果推迟返回")
    run = quinn.post("/api/runs", {"build_id": b1["id"], "delay_minutes": 3})
    tick(quinn, 6)
    r0 = quinn.get(f"/api/runs/{run['id']}")["config_results"][0]
    print(f"    第6分钟首配置状态={r0['state']}（正常应4分钟完成，迟回未到）")
    assert r0["state"] == "testing"
    tick(quinn, 20)
    run_view = quinn.get(f"/api/runs/{run['id']}")
    print(f"    迟回到达后运行状态={run_view['state']}")

    section("8. 清场污染 → 隔离失败，拒收被旧数据碰巧跑过的结果")
    run_bad = quinn.post("/api/runs", {
        "build_id": b2["id"], "contamination_config": "web-safari"})
    tick(quinn, 9)
    rb = quinn.get(f"/api/runs/{run_bad['id']}")
    safari = next(x for x in rb["config_results"] if x["config_key"] == "web-safari")
    print(f"    运行状态={rb['state']}；safari={safari['state']}；"
          f"清场干净={safari['isolation_check']['clean']}")
    assert rb["state"] == "isolation_failed"

    section("9. 超时未知 → 待查；原操作查询恢复后定论，不自动重跑")
    run_to = quinn.post("/api/runs", {"build_id": b1["id"], "timeout_config": "web-chrome"})
    tick(quinn, 8)
    rto = quinn.get(f"/api/runs/{run_to['id']}")
    assert rto["state"] == "timeout_pending"
    rid = rto["config_results"][0]["id"]
    quinn.post("/api/runs/timeout-resolve",
               {"result_id": rid, "verdict": "passed", "note": "查询恢复确认通过"})
    tick(quinn, 12)
    print(f"    恢复并续跑后状态={quinn.get(f'/api/runs/{run_to['id']}')['state']}")

    section("10. 干净全通过运行 → 发布员批准（同一构建、全配置）")
    run_ok = quinn.post("/api/runs", {"build_id": b1["id"]})
    tick(quinn, 18)
    ok = quinn.get(f"/api/runs/{run_ok['id']}")
    print(f"    运行状态={ok['state']}，各配置="
          f"{[x['state'] for x in ok['config_results']]}")
    approved = rita.post(f"/api/builds/{b1['id']}/approve", {"note": "全配置同构建通过"})
    print(f"    {approved['build_no']} 候选状态={approved['candidate_state']}")

    section("11. 批准前支持配置变化 → 旧快照构建被阻断")
    # b2 尚未跑完；先让它全通过，再改支持集合，批准应被拒
    quinn.post("/api/runs", {"build_id": b2["id"]})
    tick(quinn, 18)
    quinn.post("/api/support-configs", {"product_id": 1,
               "config_keys": ["web-chrome", "web-safari"], "reason": "iOS 暂停支持"})
    must_4xx(rita, "POST", f"/api/builds/{b2['id']}/approve",
             {"note": ""}, "支持配置集合")

    section("12. 装错目标（回传构建号/配置不符）→ 不关闭任何报告")
    must_4xx(sam, "POST",
             f"/api/support/close-attempt?defect_id={defect_id}&version=2.4.0",
             None, "安装事实")
    mismatch = rita.post("/api/installations", {
        "build_id": b1["id"], "target_customer": "Globex", "target_version": "2.4.0",
        "requested_config": "web-chrome",
        "returned_build_no": "B-999", "returned_config": "web-safari"})
    print(f"    安装状态={mismatch['state']} matched={mismatch['matched']}")
    d_now = alice.get(f"/api/defects/{defect_id}")
    print(f"    缺陷仍为={d_now['status']}，版本={d_now['affected_versions']}")

    section("13. 匹配安装只关闭对应版本；旧版本仍受影响；客服门禁")
    inst = rita.post("/api/installations", {
        "build_id": b1["id"], "target_customer": "Acme", "target_version": "2.4.0",
        "requested_config": "web-chrome"})
    d_now = alice.get(f"/api/defects/{defect_id}")
    print(f"    {inst['install_no']} 后状态={d_now['status']} 剩余版本={d_now['affected_versions']}")
    assert d_now["status"] == "PARTIALLY_CLOSED"
    # 2.4.0 可回告；2.3.0 仍被拒
    print("    客服就 2.4.0 回告：", sam.post(
        f"/api/support/close-attempt?defect_id={defect_id}&version=2.4.0"))
    must_4xx(sam, "POST",
             f"/api/support/close-attempt?defect_id={defect_id}&version=2.3.0",
             None, "安装事实")
    rita.post("/api/installations", {
        "build_id": b1["id"], "target_customer": "Acme", "target_version": "2.3.0",
        "requested_config": "web-chrome"})
    d_final = alice.get(f"/api/defects/{defect_id}")
    print(f"    两个版本均有匹配安装后状态={d_final['status']} 剩余={d_final['affected_versions']}")

    section("环境槽位与协议事实")
    for s in quinn.get("/api/slots"):
        print(f"    {s['name']}: {s['state']} 域={s['data_domain']} 运行={s['run_no']}")
    print("\n全部演示场景通过。\n")


if __name__ == "__main__":
    for i in range(20):
        try:
            httpx.get(BASE + "/api/clock", headers={"X-User-Name": "quinn"}, timeout=3)
            break
        except Exception:
            time.sleep(0.5)
    main()
