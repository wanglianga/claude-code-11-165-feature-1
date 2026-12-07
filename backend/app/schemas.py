"""Pydantic 请求/响应模式。"""
from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Any


# --- 认证 -------------------------------------------------------------------

class LoginIn(BaseModel):
    user_name: str


# --- 缺陷 -------------------------------------------------------------------

class DefectCreate(BaseModel):
    product_id: int
    title: str
    affected_versions: list[str]
    config: str = ""
    repro_steps: str
    expected_result: str
    actual_result: str


class ReproIn(BaseModel):
    verdict: str  # reproduced | failed_pending_info
    note: str = ""


class MessageIn(BaseModel):
    kind: str  # internal | public
    body: str


class AttachmentIn(BaseModel):
    filename: str
    content: str = ""
    owner_customer: str


class GrantIn(BaseModel):
    attachment_id: int
    user_id: int


# --- 改动与构建 --------------------------------------------------------------

class ChangeIn(BaseModel):
    defect_id: int
    description: str


class BuildIn(BaseModel):
    change_id: int
    # 虚构代码行为：{config_key: {test_input: actual_output}}
    code_edition: dict[str, dict[str, str]] = Field(default_factory=dict)
    config_summary: dict[str, str] = Field(default_factory=dict)


# --- 支持配置修订 -------------------------------------------------------------

class SupportConfigIn(BaseModel):
    product_id: int
    config_keys: list[str]
    reason: str = ""


# --- QA 测试用例 --------------------------------------------------------------

class TestCaseIn(BaseModel):
    defect_id: int
    title: str
    config_key: str
    test_input: str
    expected_output: str
    steps: list[dict[str, Any]] = Field(default_factory=list)


class TestCaseEdit(BaseModel):
    test_input: str | None = None
    expected_output: str | None = None
    steps: list[dict[str, Any]] | None = None
    edit_reason: str = ""


# --- 运行与演示注入 -----------------------------------------------------------

class RunCreate(BaseModel):
    build_id: int
    delay_minutes: int = 0
    contamination_config: str | None = None
    timeout_config: str | None = None


class TimeoutResolveIn(BaseModel):
    result_id: int
    verdict: str  # passed | failed
    note: str = ""


# --- 候选批准与安装 -----------------------------------------------------------

class ApproveIn(BaseModel):
    note: str = ""


class InstallIn(BaseModel):
    build_id: int
    target_customer: str
    target_version: str
    requested_config: str
    # 模拟目标机实际回传（允许故意装错以演示 mismatch）
    returned_build_no: str | None = None
    returned_config: str | None = None
    force_fail: bool = False


class ClockTickIn(BaseModel):
    minutes: int = 1


# --- 维护分支修复办理 ----------------------------------------------------------

class BackportPreviewIn(BaseModel):
    line_id: int
    target_change_ref: str


class BackportRequestIn(BaseModel):
    line_id: int
    target_change_ref: str
    delivery_kind: str  # minimum | full_group
    requested_changes: list[str] = Field(default_factory=list)
    group_id: int | None = None
    defect_id: int | None = None


class MaintenanceBuildIn(BaseModel):
    request_id: int


class MaintenanceQaIn(BaseModel):
    build_id: int


class MaintenanceApproveIn(BaseModel):
    note: str = ""


class MaintenanceInstallIn(BaseModel):
    build_id: int
    target_customer: str
    # 留空则取维护线版本
    target_version: str | None = None
    delay_minutes: int = 0
    returned_build_no: str | None = None
    force_fail: bool = False


class BaselineUpgradeIn(BaseModel):
    line_id: int
    new_included_changes: list[str] = Field(default_factory=list)
    component_summary: dict[str, str] = Field(default_factory=dict)
    reason: str = ""


class IncompatibleDeclareIn(BaseModel):
    line_id: int
    change_ref: str
    note: str = ""


class GroupWithdrawIn(BaseModel):
    record_id: int
    reason: str = ""


class LineAbandonIn(BaseModel):
    line_id: int
    reason: str = ""


class FaultIn(BaseModel):
    build_id: int
    note: str = ""


class TraceIn(BaseModel):
    change_ref: str
