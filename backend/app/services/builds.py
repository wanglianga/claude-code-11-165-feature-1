"""修复改动、不可变构建、支持配置集合修订。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import clock
from .. import models as m
from .common import log, next_no, current_support_revision


def create_change(db: Session, user: m.User, defect_id: int, description: str) -> m.Change:
    if user.role != "developer":
        raise PermissionError("只有开发者可以提交修复改动")
    defect = db.get(m.Defect, defect_id)
    if defect is None:
        raise LookupError("缺陷不存在")
    change = m.Change(
        change_no=next_no(db, m.Change, "change_no", "CHG"),
        defect_id=defect.id, developer_id=user.id,
        description=description, created_at=clock.now(),
    )
    db.add(change)
    db.flush()
    if defect.status in ("OPEN", "NEED_INFO", "REPRODUCED", "QA_REJECTED"):
        defect.status = "IN_FIX"
    log(db, "change", f"{change.change_no} 明确引用 {defect.key}：{description}",
        user.id, {"change_id": change.id, "defect_id": defect.id})
    db.commit()
    return change


def create_build(db: Session, user: m.User, data) -> m.Build:
    """构建 = 不可变的改动集合 + 配置摘要 + 代码行为快照。

    再次改代码必须生成**新构建**；新构建 candidate_state=none，
    不会把旧构建的 QA 通过结果搬到新二进制。
    """
    if user.role != "developer":
        raise PermissionError("只有开发者可以提交构建")
    change = db.get(m.Change, data.change_id)
    if change is None:
        raise LookupError("改动不存在")
    defect = db.get(m.Defect, change.defect_id)
    rev = current_support_revision(db, defect.product_id)

    build = m.Build(
        build_no=next_no(db, m.Build, "build_no", "B"),
        change_id=change.id, defect_id=defect.id, developer_id=user.id,
        # 快照创建时刻的必验集合；之后支持配置变化不修改本快照
        required_configs=list(rev.config_keys),
        config_summary=dict(data.config_summary or {}),
        code_edition=dict(data.code_edition or {}),
        created_at=clock.now(),
        candidate_state="none",
    )
    db.add(build)
    db.flush()
    log(db, "build",
        f"{build.build_no} 由 {user.name} 基于 {change.change_no} 生成；"
        f"快照必验配置 {build.required_configs}；不继承任何历史 QA 结果",
        user.id, {"build_id": build.id, "change_id": change.id,
                  "required_configs": build.required_configs})
    db.commit()
    return build


def revise_support_configs(db: Session, user: m.User, data) -> m.SupportConfigRevision:
    """产品给候选必须支持的配置集合发生变化 → 新增版本化修订。

    旧构建保留自己的快照；批准时要求“构建快照 == 当前有效集合”，
    因此批准前的配置变化会使未完成验证的旧构建无法放行。
    """
    if user.role not in ("qa", "release"):
        raise PermissionError("仅 QA/发布员可调整支持配置集合")
    product = db.get(m.Product, data.product_id)
    if product is None:
        raise LookupError("产品不存在")
    valid = {c.key for c in db.execute(select(m.ProductConfig).where(
        m.ProductConfig.product_id == product.id)).scalars().all()}
    keys = list(dict.fromkeys(data.config_keys))  # 去重保序
    if not keys:
        raise ValueError("支持配置集合不能为空")
    unknown = [k for k in keys if k not in valid]
    if unknown:
        raise ValueError(f"未知配置：{unknown}")
    rev = m.SupportConfigRevision(
        product_id=product.id, effective_from=clock.now(),
        config_keys=keys, reason=data.reason, changed_by=user.id,
    )
    db.add(rev)
    db.flush()
    log(db, "support-config",
        f"产品 {product.name} 支持配置集合变更为 {keys}（自模拟分钟 {rev.effective_from} 生效）",
        user.id, {"revision_id": rev.id, "config_keys": keys, "reason": data.reason})
    db.commit()
    return rev


def build_qa_summary(db: Session, build: m.Build) -> dict:
    """推导构建当前有效证据：每个必验配置的最新运行结果。"""
    runs = db.execute(select(m.EnvironmentRun).where(
        m.EnvironmentRun.build_id == build.id)).scalars().all()
    per_config: dict[str, dict] = {}
    for run in runs:
        for r in run.config_results:
            prev = per_config.get(r.config_key)
            # 以运行序号/结果 id 最大者为当前证据（新运行覆盖旧证据，但旧行保留）
            if prev is None or r.id > prev["result_id"]:
                per_config[r.config_key] = {
                    "result_id": r.id, "run_id": run.id, "run_no": run.run_no,
                    "state": r.state, "records": r.records,
                    "actual_output": r.actual_output,
                    "failure_reason": r.failure_reason,
                    "isolation_check": r.isolation_check,
                }
    required = list(build.required_configs)
    missing = [k for k in required if k not in per_config]
    passed = [k for k in required if per_config.get(k, {}).get("state") == "passed"]
    blocking = [k for k in required if per_config.get(k, {}).get("state") not in ("passed",)]
    return {
        "required_configs": required,
        "per_config": per_config,
        "missing_configs": missing,
        "passed_configs": passed,
        "blocking_configs": blocking,
        "all_passed": not missing and len(passed) == len(required),
    }
