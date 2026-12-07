"""维护分支修复办理：三项检查、两种粒度、独立 QA、逐线安装、追溯与撤线。

种子（见 seed._seed_maintenance）：
- 两条维护线 L-2.3(id=1) / L-2.2(id=2)，初始基线 seq=1。
- 模拟仓库：P（前置）、F（本缺陷修复，requires=P）、Q/R（界面改进），Q 与
  iface-legacy-export 互斥；完整组 G-PFQR(id=1)=[P,F,Q,R]。
- 2.3 两接口允许 P/F/Q/R，并有 G-PFQR 的有效组记录(id=1)；
  2.2 保留冻结旧接口 iface-legacy-export（仅允许 P/F），无组记录。
"""
from .conftest import auth, tick, make_defect

LINE_23 = 1
LINE_22 = 2
GROUP_ID = 1
GROUP_RECORD_23 = 1


def _backport(client, line_id, kind, *, target="F", changes=None, group_id=None,
              by="devlin", defect_id=None):
    body = {"line_id": line_id, "target_change_ref": target, "delivery_kind": kind}
    if changes is not None:
        body["requested_changes"] = changes
    if group_id is not None:
        body["group_id"] = group_id
    if defect_id is not None:
        body["defect_id"] = defect_id
    return client.post("/api/maintenance/backports", headers=auth(by), json=body)


def _build_for(client, request_id, by="devlin"):
    return client.post("/api/maintenance/builds", headers=auth(by),
                       json={"request_id": request_id})


def _qa_and_approve(client, build_id, minutes):
    r = client.post("/api/maintenance/qa-runs", headers=auth("quinn"),
                    json={"build_id": build_id})
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["state"] in ("queued", "running")
    tick(client, minutes)
    run = next(x for x in client.get("/api/maintenance/qa-runs",
                                     headers=auth("quinn")).json()
               if x["id"] == run["id"])
    assert run["state"] == "passed", run
    r = client.post(f"/api/maintenance/builds/{build_id}/approve",
                    headers=auth("rita"), json={"note": "维护线独立 QA 通过"})
    assert r.status_code == 200, r.text
    return run


# --- 依赖集合预览 -------------------------------------------------------------

def test_preview_shows_closure_and_adaptation_numbers(client):
    r = client.post("/api/maintenance/preview", headers=auth("devlin"),
                    json={"line_id": LINE_23, "target_change_ref": "F"})
    assert r.status_code == 200, r.text
    data = r.json()
    # F 必需 P → 最小集合闭包为 [P, F]
    assert data["minimum_set"] == ["P", "F"]
    detail = {d["change_ref"]: d for d in data["minimum_set_detail"]}
    assert detail["F"]["requires"] == ["P"]
    assert detail["F"]["adaptation_no"] == "2.3-F1"
    # 同一 F 在另一线适配号不同
    r2 = client.post("/api/maintenance/preview", headers=auth("devlin"),
                     json={"line_id": LINE_22, "target_change_ref": "F"})
    detail22 = {d["change_ref"]: d for d in r2.json()["minimum_set_detail"]}
    assert detail22["F"]["adaptation_no"] == "2.2-F7"
    # 候选完整组带出
    assert any(g["group_ref"] == "G-PFQR" for g in data["candidate_groups"])


# --- 漏 P 必须拒回移 -----------------------------------------------------------

def test_missing_prerequisite_is_rejected(client):
    # 开发者只提 F、漏了必需前置 P
    r = _backport(client, LINE_23, "minimum", changes=["F"])
    assert r.status_code == 201
    data = r.json()
    assert data["state"] == "rejected"
    missing = [m["message"] for m in data["missing_dependencies"]]
    assert any("必需前置 P" in x for x in missing)
    # 被拒申请不能生成构建
    rb = _build_for(client, data["id"])
    assert rb.status_code == 403


def test_minimum_set_accepted_with_full_closure(client):
    r = _backport(client, LINE_23, "minimum")  # 默认闭包 [P, F]
    assert r.status_code == 201
    data = r.json()
    assert data["state"] == "accepted"
    assert data["requested_changes"] == ["P", "F"]
    plan = data["work_plan"]
    # 2 份组合适配证明 + 3 项回归；每条目 2 分钟
    assert plan["combination_proof_items"] == 2
    assert plan["combination_proof_minutes"] == 4
    assert plan["regression_items"] == 3
    assert plan["regression_minutes"] == 6
    assert plan["total_qa_minutes"] == 10
    assert plan["customer_receives_count"] == 2


# --- Q 冲突：完整组在 2.2 不适用 -----------------------------------------------

def test_full_group_conflict_not_a_valid_choice(client):
    # 2.2 无组记录且 Q 与冻结接口互斥
    r = _backport(client, LINE_22, "full_group", group_id=GROUP_ID)
    data = r.json()
    assert data["state"] == "rejected"
    types = {c["type"] for c in data["conflicts"]}
    assert "interface-mutex" in types       # Q 互斥
    assert "group-record-unavailable" in types  # 无有效组记录
    assert any(c.get("change_ref") == "Q" for c in data["conflicts"])


def test_full_group_valid_on_23_with_six_regressions(client):
    r = _backport(client, LINE_23, "full_group", group_id=GROUP_ID)
    data = r.json()
    assert data["state"] == "accepted"
    assert data["requested_changes"] == ["P", "F", "Q", "R"]
    plan = data["work_plan"]
    # 免组合取证，但 6 项回归 = 12 分钟，绝不是零测试
    assert plan["combination_proof_items"] == 0
    assert plan["regression_items"] == 6
    assert plan["regression_minutes"] == 12
    assert plan["total_qa_minutes"] == 12
    assert plan["group_record_used"] is not None
    assert plan["customer_receives_count"] == 4


# --- 最小集合全流程：构建清单 + 独立 QA + 真实安装 ------------------------------

def test_minimum_full_flow_build_qa_install_and_report(client):
    make_defect(client)  # DEF-1，作为本次维护修复对应的主线缺陷
    req = _backport(client, LINE_23, "minimum", defect_id=1).json()
    b = _build_for(client, req["id"])
    assert b.status_code == 201, b.text
    build = b.json()
    assert build["build_no"].startswith("MB-L2.3-")
    assert build["adaptation_nos"] == {"P": "2.3-P1", "F": "2.3-F1"}
    assert [e["change_ref"] for e in build["manifest"]["entries"]] == ["P", "F"]

    run = _qa_and_approve(client, build["id"], minutes=10)
    kinds = [i["kind"] for i in run["items"]]
    assert kinds.count("combination-proof") == 2
    assert kinds.count("regression") == 3
    assert all(i["state"] == "passed" for i in run["items"])

    # 未安装前客服回告旧版被拒（主线通过不能代旧线）
    r = client.post("/api/maintenance/support-report?line_id=1&defect_id=1",
                    headers=auth("sam"))
    assert r.status_code == 403

    inst = client.post("/api/maintenance/installations", headers=auth("rita"), json={
        "build_id": build["id"], "target_customer": "Acme"})
    assert inst.status_code == 201, inst.text
    assert inst.json()["state"] == "success"
    assert inst.json()["matched"] is True

    # 真实装入后客服可就该旧版回告
    r = client.post("/api/maintenance/support-report?line_id=1&defect_id=1",
                    headers=auth("sam"))
    assert r.status_code == 200
    assert r.json()["allowed"] is True


def test_mainline_qa_cannot_substitute_for_line_qa(client):
    req = _backport(client, LINE_23, "minimum").json()
    build = _build_for(client, req["id"]).json()
    # 该维护构建没有任何本线 QA 运行 → 批准被拒
    r = client.post(f"/api/maintenance/builds/{build['id']}/approve",
                    headers=auth("rita"), json={"note": ""})
    assert r.status_code == 403
    assert "独立 QA" in r.json()["detail"]


# --- 组记录撤回后完整组不再适用 ------------------------------------------------

def test_withdrawn_group_record_blocks_full_group(client):
    r = client.post("/api/maintenance/group-records/withdraw",
                    headers=auth("mara"),
                    json={"record_id": GROUP_RECORD_23, "reason": "复核发现界面回归"})
    assert r.status_code == 201, r.text
    data = _backport(client, LINE_23, "full_group", group_id=GROUP_ID).json()
    assert data["state"] == "rejected"
    assert any(c["type"] == "group-record-unavailable" for c in data["conflicts"])
    # 最小集合不受组记录影响，仍可办理
    assert _backport(client, LINE_23, "minimum").json()["state"] == "accepted"


# --- 回移中基线升级：在途申请被阻断，需重提 -------------------------------------

def test_baseline_upgrade_blocks_inflight_request(client):
    req = _backport(client, LINE_23, "minimum").json()
    # 回移办理期间负责人升级基线
    r = client.post("/api/maintenance/baseline-upgrade", headers=auth("mara"), json={
        "line_id": LINE_23, "new_included_changes": ["X-SEC"],
        "component_summary": {"core": "2.3.0-core.10"},
        "reason": "安全补丁并入，基线升级 seq=2"})
    assert r.status_code == 201, r.text
    assert r.json()["seq"] == 2
    # 旧快照申请出构建被拒
    rb = _build_for(client, req["id"])
    assert rb.status_code == 403
    assert "基线已升级" in rb.json()["detail"]
    # 重新预览/重提后可继续（新申请快照 seq=2）
    new_req = _backport(client, LINE_23, "minimum").json()
    assert new_req["state"] == "accepted" and new_req["baseline_seq"] == 2
    assert _build_for(client, new_req["id"]).status_code == 201


# --- 重复提交同一集合 ----------------------------------------------------------

def test_duplicate_same_set_is_flagged(client):
    first = _backport(client, LINE_23, "minimum").json()
    second = _backport(client, LINE_23, "minimum").json()
    assert first["state"] == "accepted"
    assert second["state"] == "duplicate"
    assert second["duplicate_of_id"] == first["id"]
    # 重复申请不能出构建
    assert _build_for(client, second["id"]).status_code == 403


def test_rejected_set_resubmitted_stays_rejected_not_duplicate(client):
    # 组记录撤回后，与历史完整组同形的新申请必须仍判 rejected，而不是被当成重复受理
    client.post("/api/maintenance/group-records/withdraw", headers=auth("mara"),
                json={"record_id": GROUP_RECORD_23, "reason": "复核未过"})
    r1 = _backport(client, LINE_23, "full_group", group_id=GROUP_ID).json()
    r2 = _backport(client, LINE_23, "full_group", group_id=GROUP_ID).json()
    assert r1["state"] == "rejected"
    assert r2["state"] == "rejected"
    assert any(c["type"] == "group-record-unavailable" for c in r2["conflicts"])


# --- 迟到安装回执：回执前旧版报告保持等待 ---------------------------------------

def test_late_install_receipt_keeps_report_waiting(client):
    req = _backport(client, LINE_23, "minimum").json()
    build = _build_for(client, req["id"]).json()
    _qa_and_approve(client, build["id"], minutes=10)
    inst = client.post("/api/maintenance/installations", headers=auth("rita"), json={
        "build_id": build["id"], "target_customer": "Globex",
        "delay_minutes": 5}).json()
    assert inst["state"] == "pending" and inst["receipt_at"] is None
    # 回执未到，客服不能回告
    r = client.post("/api/maintenance/support-report?line_id=1&defect_id=1",
                    headers=auth("sam"))
    assert r.status_code == 403
    tick(client, 5)
    board = client.get(f"/api/maintenance/lines/{LINE_23}/board",
                       headers=auth("quinn")).json()
    got = next(i for i in board["installations"] if i["install_id"] == inst["id"])
    assert got["state"] == "success" and got["receipt_at"] is not None
    assert got["receipt_at"] - got["requested_at"] >= 5


# --- 新故障追溯到真实包含改动的维护构建 -----------------------------------------

def test_fault_trace_finds_actual_build_and_targets(client):
    # 2.3 最小集合构建并安装
    req23 = _backport(client, LINE_23, "minimum").json()
    b23 = _build_for(client, req23["id"]).json()
    _qa_and_approve(client, b23["id"], minutes=10)
    client.post("/api/maintenance/installations", headers=auth("rita"),
                json={"build_id": b23["id"], "target_customer": "Acme"})
    # 2.2 最小集合（适配号不同）构建，不安装
    req22 = _backport(client, LINE_22, "minimum").json()
    b22 = _build_for(client, req22["id"]).json()
    assert b22["adaptation_nos"]["F"] == "2.2-F7"

    # 在 2.3 构建上登记新故障
    r = client.post("/api/maintenance/faults", headers=auth("quinn"),
                    json={"build_id": b23["id"], "note": "补丁引入导出二次崩溃"})
    assert r.status_code == 201, r.text
    trace = client.get("/api/maintenance/trace/F", headers=auth("quinn")).json()
    containing = {x["build_no"]: x for x in trace["contained_in"]}
    # 两个维护构建都真实包含 F，但只有 2.3 的有已安装目标和故障
    assert set(containing) == {b23["build_no"], b22["build_no"]}
    hit = containing[b23["build_no"]]
    assert hit["faults"] and hit["installed_targets"][0]["state"] == "success"
    assert containing[b22["build_no"]]["installed_targets"] == []
    # 按适配号而非版本名区分
    assert hit["adaptation_no"] == "2.3-F1"


# --- 放弃支持：未安装申请关闭，既有报告保留未修解释 ------------------------------

def test_abandon_line_closes_pending_keeps_report_unfixed(client):
    req = _backport(client, LINE_22, "minimum").json()
    build = _build_for(client, req["id"]).json()
    _qa_and_approve(client, build["id"], minutes=10)
    inst = client.post("/api/maintenance/installations", headers=auth("rita"), json={
        "build_id": build["id"], "target_customer": "Globex",
        "delay_minutes": 8}).json()
    assert inst["state"] == "pending"
    # 放弃 2.2 支持
    r = client.post("/api/maintenance/lines/abandon", headers=auth("rita"),
                    json={"line_id": LINE_22, "reason": "2.2 停止维护"})
    assert r.status_code == 201, r.text
    board = client.get(f"/api/maintenance/lines/{LINE_22}/board",
                       headers=auth("quinn")).json()
    closed = next(i for i in board["installations"] if i["install_id"] == inst["id"])
    assert closed["state"] == "closed_uninstalled"
    assert board["line"]["state"] == "abandoned"
    # 客服回告：无成功安装且已撤线 → 保持未修并带解释
    r = client.post("/api/maintenance/support-report?line_id=2&defect_id=1",
                    headers=auth("sam"))
    assert r.status_code == 403
    assert "未修" in r.json()["detail"]
    # 撤线后不再受理回移
    assert _backport(client, LINE_22, "minimum").status_code == 403


# --- 逐线看板：分清哪条线真正获得修复 ------------------------------------------

def test_board_distinguishes_fixed_vs_waiting_lines(client):
    # 只修复并安装 2.3
    req = _backport(client, LINE_23, "minimum").json()
    build = _build_for(client, req["id"]).json()
    _qa_and_approve(client, build["id"], minutes=10)
    client.post("/api/maintenance/installations", headers=auth("rita"),
                json={"build_id": build["id"], "target_customer": "Acme"})
    b23 = client.get(f"/api/maintenance/lines/{LINE_23}/board",
                     headers=auth("quinn")).json()
    b22 = client.get(f"/api/maintenance/lines/{LINE_22}/board",
                     headers=auth("quinn")).json()
    assert b23["defect_status"]["fixed"] is True
    assert b23["defect_status"]["matched_installations"]
    assert b22["defect_status"]["fixed"] is False
    assert "等待" in b22["defect_status"]["explanation"]


# --- 角色权限 ------------------------------------------------------------------

def test_only_developer_can_request_backport(client):
    r = _backport(client, LINE_23, "minimum", by="quinn")
    assert r.status_code == 403


def test_only_qa_can_run_line_qa(client):
    req = _backport(client, LINE_23, "minimum").json()
    build = _build_for(client, req["id"]).json()
    r = client.post("/api/maintenance/qa-runs", headers=auth("devlin"),
                    json={"build_id": build["id"]})
    assert r.status_code == 403


def test_mismatched_receipt_does_not_close_report(client):
    req = _backport(client, LINE_23, "minimum").json()
    build = _build_for(client, req["id"]).json()
    _qa_and_approve(client, build["id"], minutes=10)
    inst = client.post("/api/maintenance/installations", headers=auth("rita"), json={
        "build_id": build["id"], "target_customer": "Acme",
        "returned_build_no": "MB-WRONG-9"}).json()
    assert inst["state"] == "mismatch" and inst["matched"] is False
    r = client.post("/api/maintenance/support-report?line_id=1&defect_id=1",
                    headers=auth("sam"))
    assert r.status_code == 403


# --- 负责人声明接口不兼容 ------------------------------------------------------

def test_declared_incompatibility_blocks_backport(client):
    # 非负责人不能声明
    r = client.post("/api/maintenance/declare-incompatible", headers=auth("devlin"),
                    json={"line_id": LINE_22, "change_ref": "F", "note": "x"})
    assert r.status_code == 403
    # 负责人把 F 在 2.2 声明为不兼容
    r = client.post("/api/maintenance/declare-incompatible", headers=auth("mara"),
                    json={"line_id": LINE_22, "change_ref": "F",
                          "note": "旧渲染器无法承载该修复"})
    assert r.status_code == 201, r.text
    assert r.json()["state"] == "incompatible"
    # 此后最小集合也被拒，且缺口类型为声明不兼容
    data = _backport(client, LINE_22, "minimum").json()
    assert data["state"] == "rejected"
    assert any(c["type"] == "declared-incompatible" and c.get("change_ref") == "F"
               for c in data["conflicts"])
