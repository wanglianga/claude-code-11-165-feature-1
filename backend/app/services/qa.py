"""QA 可执行虚构测试用例：步骤 DSL 与版本化修改。

QA 自改预期不会静默覆盖：每次修改归档旧版本、version+1，并记录 edit_reason，
历史解释可追溯。执行时只取当前有效（未归档、版本最大）用例。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import clock
from .. import models as m
from .common import log, next_no


def _default_steps(test_input: str) -> list[dict]:
    return [
        {"op": "prepare", "detail": "按支持配置准备环境并清场"},
        {"op": "send_input", "value": test_input},
        {"op": "invoke", "detail": "触发报表渲染路径"},
        {"op": "read", "detail": "读取渲染输出作为实际结果"},
    ]


def create_test_case(db: Session, user: m.User, data) -> m.TestCase:
    if user.role != "qa":
        raise PermissionError("仅 QA 可编写验收测试用例")
    defect = db.get(m.Defect, data.defect_id)
    if defect is None:
        raise LookupError("缺陷不存在")
    steps = data.steps or _default_steps(data.test_input)
    case = m.TestCase(
        defect_id=defect.id, author_id=user.id, title=data.title,
        config_key=data.config_key, test_input=data.test_input,
        expected_output=data.expected_output, steps=steps,
        version=1, created_at=clock.now(), archived=False,
    )
    db.add(case)
    db.flush()
    log(db, "testcase", f"缺陷 {defect.key} 配置 {data.config_key} 新增可执行测试用例 v1",
        user.id, {"test_case_id": case.id})
    db.commit()
    return case


def edit_test_case(db: Session, user: m.User, case_id: int, data) -> m.TestCase:
    if user.role != "qa":
        raise PermissionError("仅 QA 可修改测试用例")
    old = db.get(m.TestCase, case_id)
    if old is None or old.archived:
        raise LookupError("用例不存在或已归档")
    # 归档旧版本，保留历史
    old.archived = True
    new = m.TestCase(
        defect_id=old.defect_id, author_id=user.id, title=old.title,
        config_key=old.config_key,
        test_input=data.test_input if data.test_input is not None else old.test_input,
        expected_output=(data.expected_output if data.expected_output is not None
                         else old.expected_output),
        steps=data.steps if data.steps is not None else old.steps,
        version=old.version + 1, edited_from_id=old.id,
        edit_reason=data.edit_reason or "QA 调整预期/输入",
        created_at=clock.now(), archived=False,
    )
    db.add(new)
    db.flush()
    log(db, "testcase",
        f"测试用例修改：v{old.version} 归档，新建 v{new.version}；原因：{new.edit_reason}",
        user.id, {"old_id": old.id, "new_id": new.id})
    db.commit()
    return new


def list_test_cases(db: Session, defect_id: int, include_archived: bool = False) -> list[m.TestCase]:
    stmt = select(m.TestCase).where(m.TestCase.defect_id == defect_id)
    if not include_archived:
        stmt = stmt.where(m.TestCase.archived.is_(False))
    return list(db.execute(stmt.order_by(m.TestCase.config_key, m.TestCase.version.desc())
                           ).scalars().all())
