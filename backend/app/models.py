"""领域模型。

设计原则：
- 构建、测试结果、安装事实都是**只增不可变**的证据；状态变化通过新行 + 事件日志表达。
- 不保存任何“缺陷已解决”布尔标签；缺陷是否可放行完全由当前有效证据推导。
- 支持配置集合按生效时间版本化，构建快照其创建时的必验集合，二者不一致即阻断批准。
"""
from __future__ import annotations

from sqlalchemy import (
    Integer, String, Text, ForeignKey, Boolean, JSON, Index, UniqueConstraint
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from datetime import datetime, timezone

from .db import Base


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


# --- 角色与组织 -------------------------------------------------------------

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    display_name: Mapped[str] = mapped_column(String(128))
    # reporter | developer | qa | release | support
    role: Mapped[str] = mapped_column(String(32))
    customer: Mapped[str | None] = mapped_column(String(128), nullable=True)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    current_version: Mapped[str] = mapped_column(String(32))


class ProductConfig(Base):
    """产品的支持配置目录（如 Chrome/Win、Safari/macOS、移动端）。"""
    __tablename__ = "product_configs"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("product_id", "key"),)


class SupportConfigRevision(Base):
    """支持配置集合的版本化修订；current = effective_from 最大的一行。"""
    __tablename__ = "support_config_revisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    effective_from: Mapped[int] = mapped_column(Integer)  # 模拟分钟
    config_keys: Mapped[list] = mapped_column(JSON, default=list)
    reason: Mapped[str] = mapped_column(Text, default="")
    changed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


# --- 缺陷报告 ---------------------------------------------------------------

class Defect(Base):
    __tablename__ = "defects"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(16), unique=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    title: Mapped[str] = mapped_column(String(256))
    affected_versions: Mapped[list] = mapped_column(JSON, default=list)
    reporter_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    config: Mapped[str] = mapped_column(Text, default="")
    repro_steps: Mapped[str] = mapped_column(Text)
    expected_result: Mapped[str] = mapped_column(Text)
    actual_result: Mapped[str] = mapped_column(Text)
    # OPEN | NEED_INFO | REPRODUCED | IN_FIX | QA_REJECTED | CANDIDATE_APPROVED |
    # PARTIALLY_CLOSED | CLOSED
    status: Mapped[str] = mapped_column(String(32), default="OPEN")
    created_at: Mapped[int] = mapped_column(Integer)  # 模拟分钟
    closed_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    close_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class DefectClosure(Base):
    """一次经安装事实证实的版本范围关闭。只覆盖 [version_from, version_to]。"""
    __tablename__ = "defect_closures"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    version_from: Mapped[str] = mapped_column(String(32))
    version_to: Mapped[str] = mapped_column(String(32))
    installation_id: Mapped[int] = mapped_column(ForeignKey("installations.id"))
    created_at: Mapped[int] = mapped_column(Integer)


class ReproAttempt(Base):
    __tablename__ = "repro_attempts"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    triager_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # reproduced | failed_pending_info
    verdict: Mapped[str] = mapped_column(String(32))
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(Integer)


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # internal = 内部技术讨论（报告人不可见）；public = 对报告人公开回复
    kind: Mapped[str] = mapped_column(String(16))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(Integer)


class Attachment(Base):
    __tablename__ = "attachments"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    filename: Mapped[str] = mapped_column(String(256))
    content: Mapped[str] = mapped_column(Text, default="")
    owner_customer: Mapped[str] = mapped_column(String(128))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)


class AttachmentGrant(Base):
    """跨客户附件仅对获授权处理人可见。"""
    __tablename__ = "attachment_grants"
    id: Mapped[int] = mapped_column(primary_key=True)
    attachment_id: Mapped[int] = mapped_column(ForeignKey("attachments.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    granted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[int] = mapped_column(Integer)
    __table_args__ = (UniqueConstraint("attachment_id", "user_id"),)


# --- 修复改动与不可变构建 ----------------------------------------------------

class Change(Base):
    __tablename__ = "changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    change_no: Mapped[str] = mapped_column(String(16), unique=True)  # CHG-n
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    developer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    description: Mapped[str] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(Integer)


class Build(Base):
    __tablename__ = "builds"
    id: Mapped[int] = mapped_column(primary_key=True)
    build_no: Mapped[str] = mapped_column(String(16), unique=True)  # B-n
    change_id: Mapped[int] = mapped_column(ForeignKey("changes.id"))
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    developer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # 不可变快照：必验配置集合 + 虚构组件版本摘要
    required_configs: Mapped[list] = mapped_column(JSON, default=list)
    config_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    # 代码行为清单（虚构二进制）：{config_key: {input: output}}
    code_edition: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[int] = mapped_column(Integer)
    # none | approved | rejected
    candidate_state: Mapped[str] = mapped_column(String(16), default="none")
    candidate_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


# --- QA 测试用例（可执行虚构步骤） -------------------------------------------

class TestCase(Base):
    __tablename__ = "test_cases"
    id: Mapped[int] = mapped_column(primary_key=True)
    defect_id: Mapped[int] = mapped_column(ForeignKey("defects.id"))
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(256))
    config_key: Mapped[str] = mapped_column(String(64))
    test_input: Mapped[str] = mapped_column(Text)
    expected_output: Mapped[str] = mapped_column(Text)
    # 可执行 DSL：[{"op":"prepare"|"send_input"|"invoke"|"read", ...}]
    steps: Mapped[list] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    edited_from_id: Mapped[int | None] = mapped_column(ForeignKey("test_cases.id"), nullable=True)
    edit_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[int] = mapped_column(Integer)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)


# --- 环境槽位与执行（共享环境串行协议） ---------------------------------------

class EnvironmentSlot(Base):
    __tablename__ = "environment_slots"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True)
    # free | occupied
    state: Mapped[str] = mapped_column(String(16), default="free")
    run_id: Mapped[int | None] = mapped_column(ForeignKey("environment_runs.id"), nullable=True)
    data_domain: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occupied_since: Mapped[int | None] = mapped_column(Integer, nullable=True)


class EnvironmentRun(Base):
    """一个候选构建独占一个槽位、内部逐配置串行的一次运行。"""
    __tablename__ = "environment_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_no: Mapped[str] = mapped_column(String(16), unique=True)  # RUN-n
    build_id: Mapped[int] = mapped_column(ForeignKey("builds.id"))
    slot_id: Mapped[int | None] = mapped_column(ForeignKey("environment_slots.id"), nullable=True)
    data_domain: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # queued | running | passed | failed | timeout_pending | isolation_failed
    state: Mapped[str] = mapped_column(String(32), default="queued")
    created_at: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    finished_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    queued_note: Mapped[str] = mapped_column(Text, default="")
    # 演示注入：迟回分钟数 / 下一配置清场污染 / 超时配置
    delay_minutes: Mapped[int] = mapped_column(Integer, default=0)
    contamination_config: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timeout_config: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 该运行独占数据域内的“实时”环境记录（可变）；证据快照落在各 RunConfigResult
    live_records: Mapped[list] = mapped_column(JSON, default=list)

    config_results: Mapped[list["RunConfigResult"]] = relationship(
        back_populates="run", order_by="RunConfigResult.seq")


class RunConfigResult(Base):
    __tablename__ = "run_config_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("environment_runs.id"))
    config_key: Mapped[str] = mapped_column(String(64))
    seq: Mapped[int] = mapped_column(Integer)  # 串行序号，从 0 开始
    # pending | clearing_installing | testing | passed | failed |
    # timeout_pending | isolation_failed
    state: Mapped[str] = mapped_column(String(32), default="pending")
    phase_entered_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    install_clear_minutes: Mapped[int] = mapped_column(Integer, default=2)
    test_minutes: Mapped[int] = mapped_column(Integer, default=4)
    test_case_id: Mapped[int | None] = mapped_column(ForeignKey("test_cases.id"), nullable=True)
    # 本环境本配置留下的记录（含数据域标记）
    records: Mapped[list] = mapped_column(JSON, default=list)
    actual_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    isolation_check: Mapped[dict] = mapped_column(JSON, default=dict)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolved_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (UniqueConstraint("run_id", "config_key"),)

    run: Mapped["EnvironmentRun"] = relationship(back_populates="config_results")


# --- 模拟安装 ---------------------------------------------------------------

class Installation(Base):
    __tablename__ = "installations"
    id: Mapped[int] = mapped_column(primary_key=True)
    install_no: Mapped[str] = mapped_column(String(16), unique=True)  # INST-n
    build_id: Mapped[int] = mapped_column(ForeignKey("builds.id"))
    target_customer: Mapped[str] = mapped_column(String(128))
    target_version: Mapped[str] = mapped_column(String(32))
    requested_config: Mapped[str] = mapped_column(String(64))
    # 模拟目标机回传的“真实”构建号与配置
    returned_build_no: Mapped[str | None] = mapped_column(String(16), nullable=True)
    returned_config: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # pending | success | mismatch | failed
    state: Mapped[str] = mapped_column(String(32), default="pending")
    matched: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[int] = mapped_column(Integer)


# --- 全局事件日志（历史解释） -------------------------------------------------

class EventLog(Base):
    __tablename__ = "event_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    category: Mapped[str] = mapped_column(String(48))
    message: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)


# ===========================================================================
# 维护分支修复办理（本地模拟仓库，不读真实 Git）
#
# 立场：主线已关闭 ≠ 旧维护版也安全。每条维护线有自己的不可变基线、接口声明、
# 构建、独立 QA 与目标安装；任何“通过”都必须落在该维护线自己的构建上。
# ===========================================================================

class MaintenanceLine(Base):
    """一条维护线（旧版本支持流）。基线经版本化升级，历史行不可变保留。"""
    __tablename__ = "maintenance_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(32), unique=True)  # L-2.3 / L-2.2
    name: Mapped[str] = mapped_column(String(128))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    version: Mapped[str] = mapped_column(String(32))           # 该线维护的旧版本号
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))  # 维护负责人
    # active | abandoned（放弃支持；未安装申请关闭，既有报告保留未修解释）
    state: Mapped[str] = mapped_column(String(16), default="active")
    abandon_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    abandoned_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    baseline_seq: Mapped[int] = mapped_column(Integer, default=1)  # 当前基线序号
    created_at: Mapped[int] = mapped_column(Integer)


class MaintenanceBaseline(Base):
    """维护线不可变基线：组件版本摘要 + 已并入改动号。升级即新增一行，旧行不改。"""
    __tablename__ = "maintenance_baselines"
    id: Mapped[int] = mapped_column(primary_key=True)
    line_id: Mapped[int] = mapped_column(ForeignKey("maintenance_lines.id"))
    seq: Mapped[int] = mapped_column(Integer)
    component_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    included_changes: Mapped[list] = mapped_column(JSON, default=list)  # ["P","F",...]
    effective_from: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("line_id", "seq"),)


class RepoChange(Base):
    """本地模拟仓库的改动号目录（主线产物），含前置依赖与互斥声明。"""
    __tablename__ = "repo_changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    change_ref: Mapped[str] = mapped_column(String(16), unique=True)  # P/F/Q/R
    title: Mapped[str] = mapped_column(String(256))
    kind: Mapped[str] = mapped_column(String(32))  # defect-fix | prerequisite | ui-improvement
    # 直接前置：F 必需 P → F.requires=[P]
    requires: Mapped[list] = mapped_column(JSON, default=list)
    # 互斥接口（“改动—接口”对）：Q 与某线接口冲突时该行不适用
    conflicts_with: Mapped[list] = mapped_column(JSON, default=list)  # ["iface-export", ...]
    created_at: Mapped[int] = mapped_column(Integer)


class LineInterface(Base):
    """负责人声明：维护线支持的接口及该接口上允许的变更（接口契约）。"""
    __tablename__ = "line_interfaces"
    id: Mapped[int] = mapped_column(primary_key=True)
    line_id: Mapped[int] = mapped_column(ForeignKey("maintenance_lines.id"))
    iface_ref: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(128))
    # 该接口允许纳入的改动号；不在白名单的改动一律判定基线/接口不兼容
    allowed_changes: Mapped[list] = mapped_column(JSON, default=list)
    __table_args__ = (UniqueConstraint("line_id", "iface_ref"),)


class ChangeCompatibility(Base):
    """改动在具体维护线上的适配事实：同一改动在不同线可有不同适配号/状态。"""
    __tablename__ = "change_compatibilities"
    id: Mapped[int] = mapped_column(primary_key=True)
    line_id: Mapped[int] = mapped_column(ForeignKey("maintenance_lines.id"))
    change_ref: Mapped[str] = mapped_column(String(16))
    # 该线专属适配号（演示“同一 F 不同维护适配号”）：如 2.3-F1 / 2.2-F7
    adaptation_no: Mapped[str] = mapped_column(String(32))
    # compatible | incompatible（负责人声明的接口适配结论）
    state: Mapped[str] = mapped_column(String(16), default="compatible")
    note: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("line_id", "change_ref"),)


class PatchGroup(Base):
    """完整补丁组（如 P/F/Q/R）：保组内关系，凭一份既有组兼容记录免去组合取证。"""
    __tablename__ = "patch_groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    group_ref: Mapped[str] = mapped_column(String(16), unique=True)  # G-PFQR
    name: Mapped[str] = mapped_column(String(128))
    members: Mapped[list] = mapped_column(JSON, default=list)        # ["P","F","Q","R"]
    created_at: Mapped[int] = mapped_column(Integer)


class PatchGroupRecord(Base):
    """补丁组在某维护线“兼容环境已验证”的组记录；可撤回，撤回后完整组不再适用。"""
    __tablename__ = "patch_group_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("patch_groups.id"))
    line_id: Mapped[int] = mapped_column(ForeignKey("maintenance_lines.id"))
    # valid | withdrawn
    state: Mapped[str] = mapped_column(String(16), default="valid")
    evidence_note: Mapped[str] = mapped_column(Text, default="")
    withdrawn_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[int] = mapped_column(Integer)
    withdrawn_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    __table_args__ = (UniqueConstraint("group_id", "line_id"),)


class BackportRequest(Base):
    """开发者提出的回移申请：两种交付粒度 minimum / full_group，系统做三项检查。"""
    __tablename__ = "backport_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    req_no: Mapped[str] = mapped_column(String(16), unique=True)  # BR-n
    line_id: Mapped[int] = mapped_column(ForeignKey("maintenance_lines.id"))
    defect_id: Mapped[int | None] = mapped_column(ForeignKey("defects.id"), nullable=True)
    developer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    target_change_ref: Mapped[str] = mapped_column(String(16))   # 本缺陷修复 F
    # minimum = 最小集合（本缺陷修复+必需前置）；full_group = 完整补丁组
    delivery_kind: Mapped[str] = mapped_column(String(16))
    requested_changes: Mapped[list] = mapped_column(JSON, default=list)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("patch_groups.id"), nullable=True)
    # 申请提交时快照的基线序号（回移中基线升级可据此判定过期）
    baseline_seq: Mapped[int] = mapped_column(Integer)
    # draft（仅预览）| accepted | rejected | duplicate
    state: Mapped[str] = mapped_column(String(16), default="draft")
    # 三项检查结论
    missing_dependencies: Mapped[list] = mapped_column(JSON, default=list)
    conflicts: Mapped[list] = mapped_column(JSON, default=list)
    baseline_issues: Mapped[list] = mapped_column(JSON, default=list)
    # 派生工作清单（证明/回归条目数与模拟工时）
    work_plan: Mapped[dict] = mapped_column(JSON, default=dict)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    duplicate_of_id: Mapped[int | None] = mapped_column(
        ForeignKey("backport_requests.id"), nullable=True)
    created_at: Mapped[int] = mapped_column(Integer)
    decided_at: Mapped[int | None] = mapped_column(Integer, nullable=True)


class MaintenanceBuild(Base):
    """维护线自己的不可变构建：带线标识与适配号，QA 证据从零开始，不借用主线。"""
    __tablename__ = "maintenance_builds"
    id: Mapped[int] = mapped_column(primary_key=True)
    build_no: Mapped[str] = mapped_column(String(24), unique=True)  # MB-L2.3-1
    line_id: Mapped[int] = mapped_column(ForeignKey("maintenance_lines.id"))
    request_id: Mapped[int] = mapped_column(ForeignKey("backport_requests.id"))
    defect_id: Mapped[int | None] = mapped_column(ForeignKey("defects.id"), nullable=True)
    developer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    delivery_kind: Mapped[str] = mapped_column(String(16))
    changes: Mapped[list] = mapped_column(JSON, default=list)
    adaptation_nos: Mapped[dict] = mapped_column(JSON, default=dict)  # {F: "2.3-F1"}
    baseline_seq: Mapped[int] = mapped_column(Integer)
    # 不可变虚构代码行为快照：{config/input: output}
    code_edition: Mapped[dict] = mapped_column(JSON, default=dict)
    manifest: Mapped[dict] = mapped_column(JSON, default=dict)       # 构建清单
    # none | approved | rejected（维护线发布批准）
    candidate_state: Mapped[str] = mapped_column(String(16), default="none")
    # 后续发现的新故障登记（虚构）：[{"fault_ref": "NT-1", "note": "...", "at": n}]
    faults: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[int] = mapped_column(Integer)


class MaintenanceQaRun(Base):
    """维护线独立 QA 运行：在该线自己的构建上进行，与主线 RUN 完全分开。"""
    __tablename__ = "maintenance_qa_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_no: Mapped[str] = mapped_column(String(24), unique=True)    # MQA-L2.3-1
    build_id: Mapped[int] = mapped_column(ForeignKey("maintenance_builds.id"))
    line_id: Mapped[int] = mapped_column(ForeignKey("maintenance_lines.id"))
    qa_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # queued | running | passed | failed
    state: Mapped[str] = mapped_column(String(32), default="queued")
    created_at: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    finished_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_minutes: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(Text, default="")

    items: Mapped[list["MaintenanceQaItem"]] = relationship(
        back_populates="run", order_by="MaintenanceQaItem.seq")


class MaintenanceQaItem(Base):
    """QA 工作条目：适配证明（combination-proof）或指定回归（regression），每条 2 模拟分钟。"""
    __tablename__ = "maintenance_qa_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("maintenance_qa_runs.id"))
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(24))  # combination-proof | regression
    title: Mapped[str] = mapped_column(String(256))
    detail: Mapped[str] = mapped_column(Text, default="")
    minutes: Mapped[int] = mapped_column(Integer, default=2)
    # pending | running | passed | failed
    state: Mapped[str] = mapped_column(String(16), default="pending")
    phase_entered_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    run: Mapped["MaintenanceQaRun"] = relationship(back_populates="items")


class MaintenanceInstallation(Base):
    """维护构建装入旧版目标的回执；支持迟到回执，按真实维护构建号核对。"""
    __tablename__ = "maintenance_installations"
    id: Mapped[int] = mapped_column(primary_key=True)
    install_no: Mapped[str] = mapped_column(String(24), unique=True)  # MINST-L2.3-1
    build_id: Mapped[int] = mapped_column(ForeignKey("maintenance_builds.id"))
    line_id: Mapped[int] = mapped_column(ForeignKey("maintenance_lines.id"))
    target_customer: Mapped[str] = mapped_column(String(128))
    target_version: Mapped[str] = mapped_column(String(32))
    # pending（回执迟到）| success | mismatch | failed | closed_uninstalled
    state: Mapped[str] = mapped_column(String(32), default="pending")
    returned_build_no: Mapped[str | None] = mapped_column(String(24), nullable=True)
    matched: Mapped[bool] = mapped_column(Boolean, default=False)
    # 迟到回执：申请分钟与实际回执分钟
    requested_at: Mapped[int] = mapped_column(Integer)
    receipt_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    delay_minutes: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(Text, default="")
