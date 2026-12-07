"""候选批准门禁、批准前配置变化、模拟安装错配、版本范围关闭。"""
from .conftest import (auth, make_defect, make_test_inputs, make_test_cases,
                       make_build, tick, passing_edition, CONFIGS)


def _approved_build(client, versions=("2.3.0", "2.4.0")):
    make_defect(client, versions=versions)
    client.post("/api/defects/1/repro", headers=auth("quinn"),
                json={"verdict": "reproduced", "note": "稳定复现"})
    inputs = make_test_inputs()
    make_test_cases(client, inputs)
    build = make_build(client, passing_edition(inputs))
    client.post("/api/runs", headers=auth("quinn"),
                json={"build_id": build["id"]})
    tick(client, 18)
    r = client.post(f"/api/builds/{build['id']}/approve", headers=auth("rita"),
                    json={"note": "全配置同构建通过"})
    assert r.status_code == 200, r.text
    return build


def test_cannot_approve_before_all_configs_pass(client):
    make_defect(client)
    inputs = make_test_inputs()
    make_test_cases(client, inputs)
    build = make_build(client, passing_edition(inputs))
    r = client.post(f"/api/builds/{build['id']}/approve", headers=auth("rita"),
                    json={"note": ""})
    assert r.status_code == 403
    assert "必验配置" in r.json()["detail"]


def test_only_release_can_approve(client):
    build = _approved_build(client)
    # 已批准；换一个未批准构建验证角色
    inputs = make_test_inputs()
    b2 = make_build(client, passing_edition(inputs), by="devra")
    client.post("/api/runs", headers=auth("quinn"), json={"build_id": b2["id"]})
    tick(client, 18)
    r = client.post(f"/api/builds/{b2['id']}/approve", headers=auth("quinn"),
                    json={"note": ""})
    assert r.status_code == 403


def test_support_config_change_before_approval_blocks_old_build(client):
    make_defect(client)
    inputs = make_test_inputs()
    make_test_cases(client, inputs)
    build = make_build(client, passing_edition(inputs))
    client.post("/api/runs", headers=auth("quinn"),
                json={"build_id": build["id"]})
    tick(client, 18)
    # 批准前支持配置集合变化（去掉一个配置再恢复成不同集合演示阻断）
    r = client.post("/api/support-configs", headers=auth("quinn"), json={
        "product_id": 1,
        "config_keys": ["web-chrome", "web-safari"],
        "reason": "iOS 端暂停支持"})
    assert r.status_code == 201
    r = client.post(f"/api/builds/{build['id']}/approve", headers=auth("rita"),
                    json={"note": ""})
    assert r.status_code == 403 and "支持配置集合" in r.json()["detail"]


def test_successful_install_closes_only_target_version(client):
    build = _approved_build(client, versions=("2.3.0", "2.4.0"))
    r = client.post("/api/installations", headers=auth("rita"), json={
        "build_id": build["id"], "target_customer": "Acme",
        "target_version": "2.4.0", "requested_config": "web-chrome"})
    assert r.status_code == 201, r.text
    inst = r.json()
    assert inst["state"] == "success" and inst["matched"] is True
    assert inst["returned_build_no"] == build["build_no"]

    d = client.get("/api/defects/1", headers=auth("alice")).json()
    assert d["status"] == "PARTIALLY_CLOSED"
    assert d["affected_versions"] == ["2.3.0"]  # 旧版本仍受影响
    coverage = {c["version"]: c["covered"] for c in d["coverage"]}
    assert coverage == {"2.3.0": False}


def test_all_versions_closed_after_each_installed(client):
    build = _approved_build(client, versions=("2.3.0", "2.4.0"))
    for ver in ("2.4.0", "2.3.0"):
        client.post("/api/installations", headers=auth("rita"), json={
            "build_id": build["id"], "target_customer": "Acme",
            "target_version": ver, "requested_config": "web-chrome"})
    d = client.get("/api/defects/1", headers=auth("alice")).json()
    assert d["status"] == "CLOSED" and d["affected_versions"] == []


def test_wrong_target_mismatch_does_not_close(client):
    build = _approved_build(client)
    r = client.post("/api/installations", headers=auth("rita"), json={
        "build_id": build["id"], "target_customer": "Globex",
        "target_version": "2.4.0", "requested_config": "web-chrome",
        "returned_build_no": "B-999", "returned_config": "web-safari"})
    assert r.status_code == 201
    inst = r.json()
    assert inst["state"] == "mismatch" and inst["matched"] is False
    d = client.get("/api/defects/1", headers=auth("alice")).json()
    assert d["status"] == "CANDIDATE_APPROVED"  # 未关闭
    assert "2.4.0" in d["affected_versions"]


def test_cannot_install_unapproved_build(client):
    make_defect(client)
    inputs = make_test_inputs()
    make_test_cases(client, inputs)
    build = make_build(client, passing_edition(inputs))
    r = client.post("/api/installations", headers=auth("rita"), json={
        "build_id": build["id"], "target_customer": "Acme",
        "target_version": "2.4.0", "requested_config": "web-chrome"})
    assert r.status_code == 403


def test_support_can_reply_only_after_installation_evidence(client):
    build = _approved_build(client, versions=("2.3.0", "2.4.0"))
    # 安装前客服回告被拒
    r = client.post("/api/support/close-attempt?defect_id=1&version=2.4.0",
                    headers=auth("sam"))
    assert r.status_code == 403
    # 匹配安装后允许就该版本回告
    client.post("/api/installations", headers=auth("rita"), json={
        "build_id": build["id"], "target_customer": "Acme",
        "target_version": "2.4.0", "requested_config": "web-chrome"})
    r = client.post("/api/support/close-attempt?defect_id=1&version=2.4.0",
                    headers=auth("sam"))
    assert r.status_code == 200 and r.json()["allowed"] is True
    # 但未安装的旧版本仍不能回告
    r = client.post("/api/support/close-attempt?defect_id=1&version=2.3.0",
                    headers=auth("sam"))
    assert r.status_code == 403


def test_two_developers_each_produce_independent_builds(client):
    make_defect(client)
    inputs = make_test_inputs()
    make_test_cases(client, inputs)
    b1 = make_build(client, passing_edition(inputs), by="devlin")
    b2 = make_build(client, passing_edition(inputs), by="devra")
    assert b1["build_no"] != b2["build_no"]
    assert b1["developer"]["name"] == "devlin"
    assert b2["developer"]["name"] == "devra"
    # 两个构建的 QA 证据相互独立
    client.post("/api/runs", headers=auth("quinn"),
                json={"build_id": b1["id"]})
    tick(client, 18)
    b1v = client.get(f"/api/builds/{b1['id']}", headers=auth("quinn")).json()
    b2v = client.get(f"/api/builds/{b2['id']}", headers=auth("quinn")).json()
    assert b1v["qa_summary"]["all_passed"] is True
    assert b2v["qa_summary"]["all_passed"] is False
