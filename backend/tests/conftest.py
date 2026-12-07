import os
import tempfile

# 必须在导入应用前设置：隔离数据库 + 关闭后台节拍（测试用手动 tick 确定性驱动）
_tmp = tempfile.mkdtemp(prefix="defect-platform-")
os.environ["APP_DB_PATH"] = os.path.join(_tmp, "test.db")
os.environ["APP_DISABLE_WORKER"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine, SessionLocal, clock  # noqa: E402
from app.seed import seed  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    seed()
    clock.reset()
    with TestClient(app) as c:
        yield c


def auth(name: str) -> dict:
    return {"X-User-Name": name}


# 样例三配置
CONFIGS = ["web-chrome", "web-safari", "mobile-ios"]


def make_defect(client, versions=("2.3.0", "2.4.0"), title="导出报表在移动端崩溃"):
    r = client.post("/api/defects", headers=auth("alice"), json={
        "product_id": 1, "title": title,
        "affected_versions": list(versions),
        "config": "iOS 18 Safari",
        "repro_steps": "1. 打开报表\n2. 点击导出 PDF",
        "expected_result": "正常下载 PDF",
        "actual_result": "页面白屏崩溃",
    })
    assert r.status_code == 201, r.text
    return r.json()


def passing_edition(inputs: dict[str, str]) -> dict:
    """三个配置都产出与预期一致的虚构代码行为。"""
    return {k: {v: v + "::OK"} for k, v in inputs.items()}


def make_test_inputs() -> dict[str, str]:
    return {k: f"export-input@{k}" for k in CONFIGS}


def make_test_cases(client, inputs, expected_suffix="::OK"):
    for k, v in inputs.items():
        r = client.post("/api/test-cases", headers=auth("quinn"), json={
            "defect_id": 1, "title": f"验收 {k}", "config_key": k,
            "test_input": v, "expected_output": v + expected_suffix,
        })
        assert r.status_code == 201, r.text


def make_build(client, edition, by="devlin", defect_id=1):
    r = client.post("/api/changes", headers=auth(by), json={
        "defect_id": defect_id, "description": "修复导出渲染的空指针"})
    assert r.status_code == 201, r.text
    change_id = r.json()["id"]
    r = client.post("/api/builds", headers=auth(by), json={
        "change_id": change_id,
        "code_edition": edition,
        "config_summary": {k: "renderer=1.8.2" for k in CONFIGS},
    })
    assert r.status_code == 201, r.text
    return r.json()


def tick(client, minutes):
    r = client.post("/api/clock/tick", headers=auth("quinn"),
                    json={"minutes": minutes})
    assert r.status_code == 200, r.text
    return r.json()
