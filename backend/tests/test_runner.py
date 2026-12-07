"""不可变构建、QA 不继承、共享串行执行协议、隔离失败、超时待查。"""
from .conftest import (auth, make_defect, make_test_inputs, make_test_cases,
                       make_build, tick, passing_edition, CONFIGS)


def _setup_full_passing(client):
    make_defect(client)
    client.post("/api/defects/1/repro", headers=auth("quinn"),
                json={"verdict": "reproduced", "note": "稳定复现"})
    inputs = make_test_inputs()
    make_test_cases(client, inputs)
    build = make_build(client, passing_edition(inputs))
    return inputs, build


def test_build_snapshots_required_configs_and_is_immutable(client):
    _, build = _setup_full_passing(client)
    assert build["required_configs"] == CONFIGS
    assert build["candidate_state"] == "none"
    assert build["qa_summary"]["missing_configs"] == CONFIGS


def test_new_build_does_not_inherit_qa_from_old(client):
    inputs, build1 = _setup_full_passing(client)
    # 第一个构建全配置通过
    run = client.post("/api/runs", headers=auth("quinn"),
                      json={"build_id": build1["id"]}).json()
    tick(client, 18)
    run = client.get(f"/api/runs/{run['id']}", headers=auth("quinn")).json()
    assert run["state"] == "passed"

    # 开发者再次改代码 → 新构建，QA 证据为空，不能借用旧构建结果
    build2 = make_build(client, passing_edition(inputs), by="devra")
    assert build2["qa_summary"]["all_passed"] is False
    assert build2["qa_summary"]["missing_configs"] == CONFIGS
    assert build2["candidate_state"] == "none"


def test_shared_serial_uses_one_slot_and_18_minutes(client):
    _, build = _setup_full_passing(client)
    # 三槽初始均空
    slots = client.get("/api/slots", headers=auth("quinn")).json()
    assert all(s["state"] == "free" for s in slots)

    run = client.post("/api/runs", headers=auth("quinn"),
                      json={"build_id": build["id"]}).json()
    # 入队即占住且只占 1 槽
    slots = client.get("/api/slots", headers=auth("quinn")).json()
    occupied = [s for s in slots if s["state"] == "occupied"]
    assert len(occupied) == 1  # 共享串行：只占 1 槽

    # 逐配置串行：第 0 分钟启动，装入2分钟（分钟0→2），此刻仍在清场安装
    run = client.get(f"/api/runs/{run['id']}", headers=auth("quinn")).json()
    assert run["config_results"][0]["state"] == "clearing_installing"

    tick(client, 18)
    run = client.get(f"/api/runs/{run['id']}", headers=auth("quinn")).json()
    assert run["state"] == "passed"
    assert [r["state"] for r in run["config_results"]] == ["passed"] * 3
    # 槽位释放
    slots = client.get("/api/slots", headers=auth("quinn")).json()
    assert all(s["state"] == "free" for s in slots)


def test_each_config_leaves_records_and_clears_between(client):
    inputs, build = _setup_full_passing(client)
    run = client.post("/api/runs", headers=auth("quinn"),
                      json={"build_id": build["id"]}).json()
    tick(client, 7)  # 第一配置完成并清场
    run = client.get(f"/api/runs/{run['id']}", headers=auth("quinn")).json()
    first = run["config_results"][0]
    assert first["state"] == "passed"
    assert any(rec["kind"] == "test" for rec in first["records"])
    assert first["isolation_check"]["clean"] is True


def test_contamination_causes_isolation_failure_and_rejects(client):
    inputs, build = _setup_full_passing(client)
    run = client.post("/api/runs", headers=auth("quinn"), json={
        "build_id": build["id"],
        "contamination_config": "web-safari",  # 第二配置清场时发现上一配置残留
    }).json()
    tick(client, 8)
    run = client.get(f"/api/runs/{run['id']}", headers=auth("quinn")).json()
    assert run["state"] == "isolation_failed"
    safari = next(r for r in run["config_results"] if r["config_key"] == "web-safari")
    assert safari["state"] == "isolation_failed"
    assert safari["isolation_check"]["clean"] is False
    assert "残留" in safari["failure_reason"]
    # 槽位被释放
    slots = client.get("/api/slots", headers=auth("quinn")).json()
    assert all(s["state"] == "free" for s in slots)


def test_one_config_failure_blocks_candidate_but_keeps_other_evidence(client):
    inputs, build = _setup_full_passing(client)
    # 直接构造一个会失败的构建：safari 不处理该输入（模拟旧缺陷行为仍在）
    bad_edition = passing_edition(inputs)
    del bad_edition["web-safari"][inputs["web-safari"]]
    bad = make_build(client, bad_edition, by="devra")
    run = client.post("/api/runs", headers=auth("quinn"),
                      json={"build_id": bad["id"]}).json()
    tick(client, 18)
    run = client.get(f"/api/runs/{run['id']}", headers=auth("quinn")).json()
    assert run["state"] == "failed"
    states = {r["config_key"]: r["state"] for r in run["config_results"]}
    assert states["web-chrome"] == "passed"   # 先跑的配置证据保留
    assert states["web-safari"] == "failed"
    # 缺配置候选不得放行
    r = client.post(f"/api/builds/{bad['id']}/approve", headers=auth("rita"),
                    json={"note": "尝试放行"})
    assert r.status_code == 403


def test_timeout_pending_requires_manual_resolution_no_rerun(client):
    inputs, build = _setup_full_passing(client)
    run = client.post("/api/runs", headers=auth("quinn"), json={
        "build_id": build["id"], "timeout_config": "web-chrome"}).json()
    tick(client, 8)
    run = client.get(f"/api/runs/{run['id']}", headers=auth("quinn")).json()
    assert run["state"] == "timeout_pending"
    chrome = run["config_results"][0]
    assert chrome["state"] == "timeout_pending"

    # 继续推进也不会自动重跑或自动定论
    tick(client, 10)
    run = client.get(f"/api/runs/{run['id']}", headers=auth("quinn")).json()
    assert run["state"] == "timeout_pending"

    # 原操作查询恢复 → 定论失败，保留原失败
    result_id = chrome["id"]
    r = client.post("/api/runs/timeout-resolve", headers=auth("quinn"), json={
        "result_id": result_id, "verdict": "failed",
        "note": "原操作日志显示渲染异常"})
    assert r.status_code == 200
    run = r.json()
    assert run["state"] == "failed"
    resolved = next(x for x in run["config_results"] if x["id"] == result_id)
    assert resolved["state"] == "failed" and "未重跑" in resolved["resolved_note"]


def test_timeout_resolved_pass_continues_remaining_configs(client):
    inputs, build = _setup_full_passing(client)
    run = client.post("/api/runs", headers=auth("quinn"), json={
        "build_id": build["id"], "timeout_config": "web-chrome"}).json()
    tick(client, 8)
    run = client.get(f"/api/runs/{run['id']}", headers=auth("quinn")).json()
    result_id = run["config_results"][0]["id"]
    client.post("/api/runs/timeout-resolve", headers=auth("quinn"), json={
        "result_id": result_id, "verdict": "passed", "note": "查询恢复确认通过"})
    tick(client, 12)
    run = client.get(f"/api/runs/{run['id']}", headers=auth("quinn")).json()
    assert run["state"] == "passed"


def test_late_return_delays_first_config_result(client):
    inputs, build = _setup_full_passing(client)
    run = client.post("/api/runs", headers=auth("quinn"), json={
        "build_id": build["id"], "delay_minutes": 3}).json()
    tick(client, 6)  # 正常 4 分钟测试，迟回 3 分钟，第 6 分钟首配置仍在测试
    run = client.get(f"/api/runs/{run['id']}", headers=auth("quinn")).json()
    assert run["config_results"][0]["state"] == "testing"
    tick(client, 3)  # 第 9 分钟首配置才回
    run = client.get(f"/api/runs/{run['id']}", headers=auth("quinn")).json()
    assert run["config_results"][0]["state"] == "passed"


def test_queued_run_waits_when_all_slots_occupied(client):
    inputs, build = _setup_full_passing(client)
    # 三个长运行占满三槽
    runs = []
    for _ in range(3):
        b = make_build(client, passing_edition(inputs), by="devra")
        runs.append(client.post("/api/runs", headers=auth("quinn"),
                                json={"build_id": b["id"]}).json())
    tick(client, 1)
    # 第四个运行排队等待
    b4 = make_build(client, passing_edition(inputs), by="devra")
    queued = client.post("/api/runs", headers=auth("quinn"),
                         json={"build_id": b4["id"]}).json()
    tick(client, 1)
    queued = client.get(f"/api/runs/{queued['id']}", headers=auth("quinn")).json()
    assert queued["state"] == "queued" and queued["slot"] is None
    assert "等待" in queued["queued_note"]


def test_second_single_config_candidate_starts_immediately_in_free_slot(client):
    # 共享串行只用 1 槽；第 0 分钟到达的另一候选可在第二槽立即开始
    inputs, build = _setup_full_passing(client)
    r1 = client.post("/api/runs", headers=auth("quinn"),
                     json={"build_id": build["id"]}).json()
    tick(client, 1)
    r1 = client.get(f"/api/runs/{r1['id']}", headers=auth("quinn")).json()
    first_slot = r1["slot"]

    b2 = make_build(client, passing_edition(inputs), by="devra")
    r2 = client.post("/api/runs", headers=auth("quinn"),
                     json={"build_id": b2["id"]}).json()
    tick(client, 1)
    r2 = client.get(f"/api/runs/{r2['id']}", headers=auth("quinn")).json()
    assert r2["state"] == "running"
    assert r2["slot"] != first_slot  # 独立数据域的第二槽立即开始
    assert r2["data_domain"] != r1["data_domain"]


def test_qa_editing_expectation_keeps_history(client):
    inputs, build = _setup_full_passing(client)
    cases = client.get("/api/defects/1/test-cases",
                       headers=auth("quinn")).json()
    chrome = next(c for c in cases if c["config_key"] == "web-chrome")
    r = client.post(f"/api/test-cases/{chrome['id']}/edit",
                    headers=auth("quinn"),
                    json={"expected_output": "NEW-EXPECTATION",
                          "edit_reason": "预期写错，纠正"})
    assert r.status_code == 201
    new_case = r.json()
    assert new_case["version"] == 2 and new_case["archived"] is False
    archived = client.get("/api/defects/1/test-cases?include_archived=true",
                          headers=auth("quinn")).json()
    old = next(c for c in archived if c["id"] == chrome["id"])
    assert old["archived"] is True and old["edit_reason"] is None
    assert new_case["edited_from_id"] == chrome["id"]
