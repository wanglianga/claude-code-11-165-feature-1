"""FastAPI 入口：缺陷与验收构建协作平台。

认证采用演示级请求头 X-User-Name（角色取自种子用户），不依赖真实 IdP。
所有错误映射为 4xx；前端构建产物以静态方式挂在 /。
"""
from __future__ import annotations

import os

from fastapi import FastAPI, Depends, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db, clock
from . import models as m, schemas as s
from . import serializers as ser
from .seed import seed
from .worker import start_worker
from .services import defects as svc_defects
from .services import builds as svc_builds
from .services import qa as svc_qa
from .services import runner
from .services import release as svc_release
from .services import maintenance as svc_maint
from .services.common import log

app = FastAPI(title="软件缺陷与验收构建协作平台", version="1.0.0")

app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    seed()
    if os.environ.get("APP_DISABLE_WORKER") != "1":
        start_worker()


def current_user(x_user_name: str | None = Header(default=None),
                 db: Session = Depends(get_db)) -> m.User:
    if not x_user_name:
        raise HTTPException(401, "缺少请求头 X-User-Name（演示登录）")
    user = db.execute(select(m.User).where(m.User.name == x_user_name)
                      ).scalar_one_or_none()
    if user is None:
        raise HTTPException(401, f"用户 {x_user_name} 不存在")
    return user


def _raise(exc: Exception) -> None:
    if isinstance(exc, PermissionError):
        raise HTTPException(403, str(exc))
    if isinstance(exc, LookupError):
        raise HTTPException(404, str(exc))
    raise HTTPException(400, str(exc))


def _get(model, pk: int, db: Session):
    obj = db.get(model, pk)
    if obj is None:
        raise HTTPException(404, f"{model.__name__}#{pk} 不存在")
    return obj


# --- 认证与目录 ---------------------------------------------------------------

@app.get("/api/me")
def me(user: m.User = Depends(current_user)):
    return ser.user_ref(user)


@app.get("/api/users")
def list_users(db: Session = Depends(get_db), _: m.User = Depends(current_user)):
    return [ser.user_ref(u) for u in db.execute(
        select(m.User).order_by(m.User.id)).scalars().all()]


@app.get("/api/products")
def list_products(db: Session = Depends(get_db), _: m.User = Depends(current_user)):
    return [ser.product_brief(db, p) for p in db.execute(
        select(m.Product).order_by(m.Product.id)).scalars().all()]


@app.get("/api/clock")
def get_clock(_: m.User = Depends(current_user)):
    return {"sim_minute": clock.now()}


@app.post("/api/clock/tick")
def manual_tick(data: s.ClockTickIn, db: Session = Depends(get_db),
                user: m.User = Depends(current_user)):
    """手动推进模拟分钟并同步驱动调度（演示/测试确定性控制）。"""
    if data.minutes < 1 or data.minutes > 200:
        raise HTTPException(400, "minutes 须在 1..200")
    timeline = []
    for _ in range(data.minutes):
        clock.tick()
        timeline.extend(runner.schedule(db))
        timeline.extend(svc_maint.schedule(db))
    log(db, "clock", f"{user.name} 手动推进 {data.minutes} 模拟分钟至 {clock.now()}",
        user.id, {"notes": timeline})
    db.commit()
    return {"sim_minute": clock.now(), "schedule_notes": timeline}


@app.get("/api/protocol")
def protocol_info(_: m.User = Depends(current_user)):
    """如实说明本平台唯一实现的运行组织及其取舍。"""
    return {
        "implemented": "shared-serial",
        "name": "共享环境串行协议（每候选独占一槽，内部逐配置清场串行）",
        "rules": [
            "每个候选运行独占一个环境槽位并绑定独立数据域，全部必验配置结束才释放",
            "槽位内部按配置串行：清场+安装(2分钟) → 测试(4分钟) → 证据落库 → 严格清场",
            "下一配置清场校验发现残留即判隔离失败并终止，拒收被旧数据碰巧跑过的结果",
            "全部支持配置始终必验，任一配置失败则候选不得放行，其余通过证据仍保留在该构建",
            "超时保持待查，仅原操作查询恢复后定论，不自动重跑掩去原失败",
        ],
        "sample": {
            "configs": 3, "install_clear_minutes": 2, "test_minutes": 4,
            "slots": 3,
            "shared_serial": {"slots_used": 1, "wall_minutes": 18, "slot_minutes": 18},
            "independent_parallel": {"slots_used": 3, "wall_minutes": 6, "slot_minutes": 18},
            "second_candidate_at_minute_0": (
                "独立方式三槽均被占，单配置候选必须等待；共享方式可在独立数据域的"
                "第二槽立即开始。两者总占用都是 18 槽分钟，但时间/槽位取舍不同"
            ),
        },
        "tradeoff": (
            "总工作量（18 槽分钟）相同不等于没有取舍：共享串行省槽位、维护对象少，"
            "代价是严格串行且依赖清场；独立并行提早拿齐证据，代价是多占槽位并逐一回收，"
            "且要防止测试数据串到另一环境。本平台只实现共享串行一种。"
        ),
    }


# --- 缺陷 -------------------------------------------------------------------

@app.post("/api/defects", status_code=201)
def create_defect(data: s.DefectCreate, db: Session = Depends(get_db),
                  user: m.User = Depends(current_user)):
    try:
        d = svc_defects.create_defect(db, user, data)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.defect_detail(db, d)


@app.get("/api/defects")
def list_defects(db: Session = Depends(get_db), user: m.User = Depends(current_user)):
    defects = db.execute(select(m.Defect).order_by(m.Defect.id)).scalars().all()
    return [ser.defect_detail(db, d) for d in defects]


@app.get("/api/defects/{defect_id}")
def get_defect(defect_id: int, db: Session = Depends(get_db),
               user: m.User = Depends(current_user)):
    return ser.defect_detail(db, _get(m.Defect, defect_id, db))


@app.post("/api/defects/{defect_id}/repro")
def add_repro(defect_id: int, data: s.ReproIn, db: Session = Depends(get_db),
              user: m.User = Depends(current_user)):
    d = _get(m.Defect, defect_id, db)
    try:
        svc_defects.add_repro(db, user, d, data.verdict, data.note)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.defect_detail(db, d)


@app.post("/api/defects/{defect_id}/messages", status_code=201)
def add_message(defect_id: int, data: s.MessageIn, db: Session = Depends(get_db),
                user: m.User = Depends(current_user)):
    d = _get(m.Defect, defect_id, db)
    try:
        msg = svc_defects.add_message(db, user, d, data.kind, data.body)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.message_dict(db, msg)


@app.get("/api/defects/{defect_id}/messages")
def list_messages(defect_id: int, db: Session = Depends(get_db),
                  user: m.User = Depends(current_user)):
    _get(m.Defect, defect_id, db)
    return [ser.message_dict(db, x)
            for x in svc_defects.list_messages(db, user, defect_id)]


@app.post("/api/defects/{defect_id}/attachments", status_code=201)
def add_attachment(defect_id: int, data: s.AttachmentIn, db: Session = Depends(get_db),
                   user: m.User = Depends(current_user)):
    d = _get(m.Defect, defect_id, db)
    att = svc_defects.add_attachment(db, user, d, data)
    return ser.attachment_dict(att, visible=True)


@app.get("/api/defects/{defect_id}/attachments")
def list_attachments(defect_id: int, db: Session = Depends(get_db),
                     user: m.User = Depends(current_user)):
    _get(m.Defect, defect_id, db)
    atts = svc_defects.list_attachments(db, user, defect_id)
    return [ser.attachment_dict(a, visible=True) for a in atts]


@app.post("/api/attachments/grant", status_code=201)
def grant_attachment(data: s.GrantIn, db: Session = Depends(get_db),
                     user: m.User = Depends(current_user)):
    att = _get(m.Attachment, data.attachment_id, db)
    target = _get(m.User, data.user_id, db)
    try:
        g = svc_defects.grant_attachment(db, user, att, target)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return {"grant_id": g.id, "attachment_id": att.id, "user_id": target.id}


# --- 改动与构建 --------------------------------------------------------------

@app.post("/api/changes", status_code=201)
def create_change(data: s.ChangeIn, db: Session = Depends(get_db),
                  user: m.User = Depends(current_user)):
    try:
        c = svc_builds.create_change(db, user, data.defect_id, data.description)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.change_dict(db, c)


@app.get("/api/defects/{defect_id}/changes")
def list_changes(defect_id: int, db: Session = Depends(get_db),
                 user: m.User = Depends(current_user)):
    _get(m.Defect, defect_id, db)
    rows = db.execute(select(m.Change).where(
        m.Change.defect_id == defect_id).order_by(m.Change.id)).scalars().all()
    return [ser.change_dict(db, c) for c in rows]


@app.post("/api/builds", status_code=201)
def create_build(data: s.BuildIn, db: Session = Depends(get_db),
                 user: m.User = Depends(current_user)):
    try:
        b = svc_builds.create_build(db, user, data)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.build_dict(db, b)


@app.get("/api/builds")
def list_builds(db: Session = Depends(get_db), user: m.User = Depends(current_user),
                defect_id: int | None = None):
    stmt = select(m.Build).order_by(m.Build.id)
    if defect_id is not None:
        stmt = stmt.where(m.Build.defect_id == defect_id)
    return [ser.build_dict(db, b) for b in db.execute(stmt).scalars().all()]


@app.get("/api/builds/{build_id}")
def get_build(build_id: int, db: Session = Depends(get_db),
              user: m.User = Depends(current_user)):
    return ser.build_dict(db, _get(m.Build, build_id, db))


@app.post("/api/support-configs", status_code=201)
def revise_support(data: s.SupportConfigIn, db: Session = Depends(get_db),
                   user: m.User = Depends(current_user)):
    try:
        rev = svc_builds.revise_support_configs(db, user, data)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return {"id": rev.id, "product_id": rev.product_id,
            "effective_from": rev.effective_from, "config_keys": rev.config_keys,
            "reason": rev.reason}


@app.get("/api/products/{product_id}/support-revisions")
def support_revisions(product_id: int, db: Session = Depends(get_db),
                      user: m.User = Depends(current_user)):
    rows = db.execute(select(m.SupportConfigRevision).where(
        m.SupportConfigRevision.product_id == product_id).order_by(
        m.SupportConfigRevision.effective_from.desc())).scalars().all()
    return [{"id": r.id, "effective_from": r.effective_from,
             "config_keys": r.config_keys, "reason": r.reason} for r in rows]


# --- QA 测试用例 --------------------------------------------------------------

@app.post("/api/test-cases", status_code=201)
def create_test_case(data: s.TestCaseIn, db: Session = Depends(get_db),
                     user: m.User = Depends(current_user)):
    try:
        t = svc_qa.create_test_case(db, user, data)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.test_case_dict(t)


@app.get("/api/defects/{defect_id}/test-cases")
def list_test_cases(defect_id: int, db: Session = Depends(get_db),
                    user: m.User = Depends(current_user),
                    include_archived: bool = False):
    _get(m.Defect, defect_id, db)
    return [ser.test_case_dict(t)
            for t in svc_qa.list_test_cases(db, defect_id, include_archived)]


@app.post("/api/test-cases/{case_id}/edit", status_code=201)
def edit_test_case(case_id: int, data: s.TestCaseEdit, db: Session = Depends(get_db),
                   user: m.User = Depends(current_user)):
    try:
        t = svc_qa.edit_test_case(db, user, case_id, data)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.test_case_dict(t)


# --- 运行与环境 ---------------------------------------------------------------

@app.post("/api/runs", status_code=201)
def create_run(data: s.RunCreate, db: Session = Depends(get_db),
               user: m.User = Depends(current_user)):
    try:
        r = runner.create_run(db, user, data)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.run_dict(db, r)


@app.get("/api/runs")
def list_runs(db: Session = Depends(get_db), user: m.User = Depends(current_user),
              build_id: int | None = None):
    stmt = select(m.EnvironmentRun).order_by(m.EnvironmentRun.id)
    if build_id is not None:
        stmt = stmt.where(m.EnvironmentRun.build_id == build_id)
    return [ser.run_dict(db, r) for r in db.execute(stmt).scalars().all()]


@app.get("/api/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db),
            user: m.User = Depends(current_user)):
    return ser.run_dict(db, _get(m.EnvironmentRun, run_id, db))


@app.post("/api/runs/timeout-resolve")
def resolve_timeout(data: s.TimeoutResolveIn, db: Session = Depends(get_db),
                    user: m.User = Depends(current_user)):
    try:
        r = runner.resolve_timeout(db, user, data.result_id, data.verdict, data.note)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.run_dict(db, db.get(m.EnvironmentRun, r.run_id))


@app.get("/api/slots")
def list_slots(db: Session = Depends(get_db), user: m.User = Depends(current_user)):
    return [ser.slot_dict(db, s) for s in db.execute(
        select(m.EnvironmentSlot).order_by(m.EnvironmentSlot.id)).scalars().all()]


# --- 候选批准与安装 -----------------------------------------------------------

@app.post("/api/builds/{build_id}/approve")
def approve(build_id: int, data: s.ApproveIn, db: Session = Depends(get_db),
            user: m.User = Depends(current_user)):
    b = _get(m.Build, build_id, db)
    try:
        svc_release.approve_candidate(db, user, b.id, data.note)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.build_dict(db, b)


@app.post("/api/installations", status_code=201)
def install(data: s.InstallIn, db: Session = Depends(get_db),
            user: m.User = Depends(current_user)):
    try:
        inst = svc_release.simulate_install(db, user, data)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.installation_dict(db, inst)


@app.get("/api/installations")
def list_installations(db: Session = Depends(get_db),
                       user: m.User = Depends(current_user)):
    return [ser.installation_dict(db, i) for i in db.execute(
        select(m.Installation).order_by(m.Installation.id)).scalars().all()]


@app.post("/api/support/close-attempt")
def support_close(defect_id: int, version: str, db: Session = Depends(get_db),
                  user: m.User = Depends(current_user)):
    d = _get(m.Defect, defect_id, db)
    try:
        return svc_release.support_close_attempt(db, user, d, version)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)


# --- 事件日志 ----------------------------------------------------------------

@app.get("/api/events")
def list_events(db: Session = Depends(get_db), user: m.User = Depends(current_user),
                limit: int = 200):
    limit = min(max(1, limit), 1000)
    rows = db.execute(select(m.EventLog).order_by(
        m.EventLog.id.desc()).limit(limit)).scalars().all()
    return [ser.event_dict(db, e) for e in reversed(rows)]


# --- 维护分支修复办理 ----------------------------------------------------------

@app.get("/api/maintenance/lines")
def maint_lines(db: Session = Depends(get_db), _: m.User = Depends(current_user)):
    rows = db.execute(select(m.MaintenanceLine).order_by(m.MaintenanceLine.id)).scalars().all()
    return [ser.line_brief(db, x) for x in rows]


@app.get("/api/maintenance/lines/{line_id}/board")
def maint_board(line_id: int, defect_id: int | None = None,
                db: Session = Depends(get_db), _: m.User = Depends(current_user)):
    line = _get(m.MaintenanceLine, line_id, db)
    return svc_maint.line_board(db, line, defect_id)


@app.get("/api/maintenance/repo")
def maint_repo(db: Session = Depends(get_db), _: m.User = Depends(current_user)):
    changes = db.execute(select(m.RepoChange).order_by(m.RepoChange.id)).scalars().all()
    groups = db.execute(select(m.PatchGroup).order_by(m.PatchGroup.id)).scalars().all()
    records = db.execute(select(m.PatchGroupRecord).order_by(
        m.PatchGroupRecord.id)).scalars().all()
    return {
        "changes": [{"change_ref": c.change_ref, "title": c.title, "kind": c.kind,
                     "requires": list(c.requires), "conflicts_with": list(c.conflicts_with)}
                    for c in changes],
        "groups": [{"id": g.id, "group_ref": g.group_ref, "name": g.name,
                    "members": list(g.members)} for g in groups],
        "group_records": [{"id": r.id, "group_id": r.group_id, "line_id": r.line_id,
                           "state": r.state, "evidence_note": r.evidence_note,
                           "withdrawn_reason": r.withdrawn_reason,
                           "created_at": r.created_at, "withdrawn_at": r.withdrawn_at}
                          for r in records],
    }


@app.post("/api/maintenance/preview")
def maint_preview(data: s.BackportPreviewIn, db: Session = Depends(get_db),
                  user: m.User = Depends(current_user)):
    try:
        return svc_maint.preview_dependencies(db, user, data.line_id, data.target_change_ref)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)


@app.post("/api/maintenance/backports", status_code=201)
def maint_backport(data: s.BackportRequestIn, db: Session = Depends(get_db),
                   user: m.User = Depends(current_user)):
    try:
        req = svc_maint.submit_request(db, user, data)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.backport_request_dict(db, req)


@app.get("/api/maintenance/backports")
def maint_list_backports(line_id: int | None = None, db: Session = Depends(get_db),
                         _: m.User = Depends(current_user)):
    stmt = select(m.BackportRequest).order_by(m.BackportRequest.id)
    if line_id is not None:
        stmt = stmt.where(m.BackportRequest.line_id == line_id)
    return [ser.backport_request_dict(db, r) for r in db.execute(stmt).scalars().all()]


@app.post("/api/maintenance/builds", status_code=201)
def maint_build(data: s.MaintenanceBuildIn, db: Session = Depends(get_db),
                user: m.User = Depends(current_user)):
    try:
        b = svc_maint.create_maintenance_build(db, user, data.request_id)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.maintenance_build_dict(db, b)


@app.get("/api/maintenance/builds")
def maint_list_builds(line_id: int | None = None, db: Session = Depends(get_db),
                      _: m.User = Depends(current_user)):
    stmt = select(m.MaintenanceBuild).order_by(m.MaintenanceBuild.id)
    if line_id is not None:
        stmt = stmt.where(m.MaintenanceBuild.line_id == line_id)
    return [ser.maintenance_build_dict(db, b) for b in db.execute(stmt).scalars().all()]


@app.post("/api/maintenance/qa-runs", status_code=201)
def maint_qa_run(data: s.MaintenanceQaIn, db: Session = Depends(get_db),
                 user: m.User = Depends(current_user)):
    try:
        r = svc_maint.create_qa_run(db, user, data.build_id)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.maintenance_qa_run_dict(db, r)


@app.get("/api/maintenance/qa-runs")
def maint_list_qa_runs(line_id: int | None = None, db: Session = Depends(get_db),
                       _: m.User = Depends(current_user)):
    stmt = select(m.MaintenanceQaRun).order_by(m.MaintenanceQaRun.id)
    if line_id is not None:
        stmt = stmt.where(m.MaintenanceQaRun.line_id == line_id)
    return [ser.maintenance_qa_run_dict(db, r) for r in db.execute(stmt).scalars().all()]


@app.post("/api/maintenance/builds/{build_id}/approve")
def maint_approve(build_id: int, data: s.MaintenanceApproveIn,
                  db: Session = Depends(get_db), user: m.User = Depends(current_user)):
    try:
        b = svc_maint.approve_maintenance_build(db, user, build_id, data.note)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.maintenance_build_dict(db, b)


@app.post("/api/maintenance/installations", status_code=201)
def maint_install(data: s.MaintenanceInstallIn, db: Session = Depends(get_db),
                  user: m.User = Depends(current_user)):
    try:
        inst = svc_maint.request_installation(db, user, data)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.maintenance_installation_dict(db, inst)


@app.get("/api/maintenance/installations")
def maint_list_installs(line_id: int | None = None, db: Session = Depends(get_db),
                        _: m.User = Depends(current_user)):
    stmt = select(m.MaintenanceInstallation).order_by(m.MaintenanceInstallation.id)
    if line_id is not None:
        stmt = stmt.where(m.MaintenanceInstallation.line_id == line_id)
    return [ser.maintenance_installation_dict(db, i)
            for i in db.execute(stmt).scalars().all()]


@app.post("/api/maintenance/baseline-upgrade", status_code=201)
def maint_baseline_upgrade(data: s.BaselineUpgradeIn, db: Session = Depends(get_db),
                           user: m.User = Depends(current_user)):
    try:
        rev = svc_maint.upgrade_baseline(
            db, user, data.line_id, data.new_included_changes,
            data.component_summary, data.reason)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return {"id": rev.id, "line_id": rev.line_id, "seq": rev.seq,
            "included_changes": rev.included_changes, "reason": rev.reason}


@app.post("/api/maintenance/declare-incompatible", status_code=201)
def maint_declare_incompatible(data: s.IncompatibleDeclareIn,
                               db: Session = Depends(get_db),
                               user: m.User = Depends(current_user)):
    try:
        c = svc_maint.declare_incompatible(db, user, data.line_id, data.change_ref, data.note)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return {"id": c.id, "line_id": c.line_id, "change_ref": c.change_ref,
            "adaptation_no": c.adaptation_no, "state": c.state, "note": c.note}


@app.post("/api/maintenance/group-records/withdraw", status_code=201)
def maint_withdraw_group(data: s.GroupWithdrawIn, db: Session = Depends(get_db),
                         user: m.User = Depends(current_user)):
    try:
        rec = svc_maint.withdraw_group_record(db, user, data.record_id, data.reason)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return {"id": rec.id, "state": rec.state, "withdrawn_reason": rec.withdrawn_reason}


@app.post("/api/maintenance/lines/abandon", status_code=201)
def maint_abandon(data: s.LineAbandonIn, db: Session = Depends(get_db),
                  user: m.User = Depends(current_user)):
    try:
        line = svc_maint.abandon_line(db, user, data.line_id, data.reason)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return ser.line_brief(db, line)


@app.post("/api/maintenance/faults", status_code=201)
def maint_fault(data: s.FaultIn, db: Session = Depends(get_db),
                user: m.User = Depends(current_user)):
    try:
        entry = svc_maint.register_fault(db, user, data.build_id, data.note)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)
    return entry


@app.get("/api/maintenance/trace/{change_ref}")
def maint_trace(change_ref: str, db: Session = Depends(get_db),
                _: m.User = Depends(current_user)):
    return svc_maint.trace_change(db, change_ref)


@app.post("/api/maintenance/support-report")
def maint_support_report(line_id: int, defect_id: int, db: Session = Depends(get_db),
                         user: m.User = Depends(current_user)):
    try:
        return svc_maint.support_line_report(db, user, line_id, defect_id)
    except Exception as exc:  # noqa: BLE001
        return _raise(exc)


@app.get("/api/maintenance/protocol")
def maint_protocol(_: m.User = Depends(current_user)):
    return {
        "name": "维护分支修复办理协议（本地模拟仓库，不读真实 Git）",
        "rules": [
            "每条维护线有独立不可变基线、接口允许变更声明、自己的构建/QA/安装；主线通过不能代旧线通过",
            "回移三项硬检查：依赖齐全（漏必需前置即拒）、互斥/接口冲突、基线兼容（回移中基线升级即阻断）",
            "最小集合：每个拆出改动一份组合适配证明 + 3 项指定回归；客户只收本缺陷修复与必需前置",
            "完整补丁组：凭有效组兼容记录免组合取证，但 6 项指定回归一项不少，组记录不是零测试",
            "每个 QA 条目 2 模拟分钟：最小集合 2 证明(4)+3 回归(6)=10；完整组 6 回归=12",
            "维护构建不可变且带各线适配号；独立 QA 在该线构建上从零跑，实际装入匹配后才回告旧版报告",
            "新故障按维护构建清单里真实包含的改动追溯到具体构建与已安装目标，不按版本名或主线父子关系猜",
            "维护线放弃支持时未安装申请关闭，既有用户报告保留未修解释",
        ],
        "sample": {
            "defect_fix": "F", "prerequisite": "P", "full_group": ["P", "F", "Q", "R"],
            "minimum_set": ["P", "F"],
            "minimum": {"proof_items": 2, "proof_minutes": 4,
                        "regression_items": 3, "regression_minutes": 6,
                        "customer_receives": 2, "total_qa_minutes": 10},
            "full_group_delivery": {"proof_items": 0, "proof_minutes": 0,
                                    "regression_items": 6, "regression_minutes": 12,
                                    "customer_receives": 4, "total_qa_minutes": 12},
        },
    }


# --- 前端静态资源（构建后挂载） -----------------------------------------------

DIST = os.environ.get("APP_FRONTEND_DIST", "/workspace/165/frontend/dist")
if os.path.isdir(DIST):
    app.mount("/", StaticFiles(directory=DIST, html=True), name="frontend")
