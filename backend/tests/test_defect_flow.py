"""缺陷报告、复现分诊、讨论可见性、附件授权、客服提前关闭门禁。"""
from .conftest import auth, make_defect, CONFIGS  # noqa: F401


def test_report_contains_required_fields(client):
    d = make_defect(client)
    for field in ("product_name", "affected_versions", "config", "repro_steps",
                  "expected_result", "actual_result", "reporter"):
        assert d[field]
    assert d["status"] == "OPEN"


def test_repro_failure_is_pending_info_not_false_positive(client):
    make_defect(client)
    r = client.post("/api/defects/1/repro", headers=auth("quinn"),
                    json={"verdict": "failed_pending_info", "note": "缺少账号环境"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "NEED_INFO"
    assert body["repro_attempts"][-1]["verdict"] == "failed_pending_info"
    # 仍然不是关闭/误报
    assert body["closed_at"] is None


def test_repro_success_then_in_fix(client):
    make_defect(client)
    r = client.post("/api/defects/1/repro", headers=auth("quinn"),
                    json={"verdict": "reproduced", "note": "稳定复现"})
    assert r.json()["status"] == "REPRODUCED"


def test_internal_discussion_hidden_from_reporter(client):
    make_defect(client)
    client.post("/api/defects/1/messages", headers=auth("devlin"),
                json={"kind": "internal", "body": "根因在渲染器空指针"})
    client.post("/api/defects/1/messages", headers=auth("sam"),
                json={"kind": "public", "body": "我们正在处理，预计本周给进展"})

    internal_view = client.get("/api/defects/1/messages",
                               headers=auth("devlin")).json()
    reporter_view = client.get("/api/defects/1/messages",
                               headers=auth("alice")).json()
    assert {m["kind"] for m in internal_view} == {"internal", "public"}
    assert {m["kind"] for m in reporter_view} == {"public"}
    assert all("空指针" not in m["body"] for m in reporter_view)


def test_reporter_cannot_post_internal(client):
    make_defect(client)
    r = client.post("/api/defects/1/messages", headers=auth("alice"),
                    json={"kind": "internal", "body": "窥探"})
    assert r.status_code == 403


def test_cross_customer_attachment_requires_grant(client):
    make_defect(client)
    # Globex 客户 bob 上传归属 Globex 的附件
    r = client.post("/api/defects/1/attachments", headers=auth("bob"), json={
        "filename": "globex-secret.log", "content": "SECRET-DATA",
        "owner_customer": "Globex"})
    assert r.status_code == 201
    att_id = r.json()["id"]

    # Acme 的 alice 看不到；未授权的开发者 devlin 也看不到
    assert client.get("/api/defects/1/attachments",
                      headers=auth("alice")).json() == []
    assert client.get("/api/defects/1/attachments",
                      headers=auth("devlin")).json() == []

    # QA 授权给 devlin 后可见
    r = client.post("/api/attachments/grant", headers=auth("quinn"),
                    json={"attachment_id": att_id, "user_id": 3})
    assert r.status_code == 201
    visible = client.get("/api/defects/1/attachments",
                         headers=auth("devlin")).json()
    assert len(visible) == 1 and visible[0]["content"] == "SECRET-DATA"

    # 不能授权给外部客户
    r = client.post("/api/attachments/grant", headers=auth("quinn"),
                    json={"attachment_id": att_id, "user_id": 1})
    assert r.status_code == 403


def test_support_cannot_close_without_installation(client):
    make_defect(client)
    r = client.post("/api/support/close-attempt?defect_id=1&version=2.4.0",
                    headers=auth("sam"))
    assert r.status_code == 403
    assert "安装事实" in r.json()["detail"]
