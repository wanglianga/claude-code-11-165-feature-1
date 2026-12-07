"""环境模拟端与共享环境串行执行协议。

协议（本平台只实现这一种运行组织）：
1. 每个候选运行进入队列；调度器在**任一空闲槽位**上启动它，该候选**独占**此槽位，
   并绑定一个独立数据域（domain=run_no），直到全部必验配置结束才释放。
2. 候选在槽位内部**逐配置串行**：装入（清场+安装，2 模拟分钟）→ 执行测试（4 模拟分钟）
   → 记录证据 → 严格清场，再进入下一配置。
3. **下一配置未清干净不得开始**：清场校验发现上一配置残留即判 isolation_failed，
   运行终止，拒收“被旧数据碰巧跑过”的结果。
4. 支持注入：迟回（delay_minutes）、清场污染（contamination_config）、超时未知
   （timeout_config）。超时保持 timeout_pending，仅由原操作查询恢复后人工定论，
   不自动重跑掩去原失败。

时间以模拟分钟推进；每个 RunConfigResult 保存阶段进入时刻，前端可还原时间线。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import clock
from .. import models as m
from .common import log, next_no

INSTALL_CLEAR_MINUTES = 2
TEST_MINUTES = 4
# 测试阶段超过该模拟分钟仍未回结果即视为“超时未知”
TEST_TIMEOUT_AT = TEST_MINUTES + 2


def create_run(db: Session, user: m.User, data) -> m.EnvironmentRun:
    if user.role != "qa":
        raise PermissionError("仅 QA 可以发起验收运行")
    build = db.get(m.Build, data.build_id)
    if build is None:
        raise LookupError("构建不存在")
    run = m.EnvironmentRun(
        run_no=next_no(db, m.EnvironmentRun, "run_no", "RUN"),
        build_id=build.id, state="queued", created_at=clock.now(),
        delay_minutes=max(0, int(data.delay_minutes or 0)),
        contamination_config=data.contamination_config,
        timeout_config=data.timeout_config,
        live_records=[],
        queued_note="等待空闲环境槽位（共享串行协议：每候选独占一槽）",
    )
    db.add(run)
    db.flush()
    for seq, key in enumerate(build.required_configs):
        db.add(m.RunConfigResult(
            run_id=run.id, config_key=key, seq=seq, state="pending",
            install_clear_minutes=INSTALL_CLEAR_MINUTES, test_minutes=TEST_MINUTES,
            records=[], isolation_check={},
        ))
    db.flush()
    log(db, "run", f"{run.run_no} 进入队列，目标 {build.build_no}，必验 {build.required_configs}",
        user.id, {"run_id": run.id, "build_id": build.id,
                  "delay": run.delay_minutes,
                  "contamination": run.contamination_config,
                  "timeout_config": run.timeout_config})
    db.commit()
    # 立即尝试占用空闲槽：使运行可在当前模拟分钟（第 0 分钟）开工，
    # 三配置 ×(清场安装2 + 测试4) = 18 模拟分钟的口径与墙钟一致
    schedule(db)
    return run


def _pick_test_case(db: Session, defect_id: int, config_key: int) -> m.TestCase | None:
    return db.execute(
        select(m.TestCase).where(
            m.TestCase.defect_id == defect_id,
            m.TestCase.config_key == config_key,
            m.TestCase.archived.is_(False),
        ).order_by(m.TestCase.version.desc())
    ).scalars().first()


def schedule(db: Session) -> list[str]:
    """每个模拟分钟调用一次：启动队列中的运行，并推进所有在跑运行。"""
    notes: list[str] = []
    # 1) 为排队运行分配空闲槽（每候选独占一槽；槽满则继续等待）
    queued = db.execute(select(m.EnvironmentRun).where(
        m.EnvironmentRun.state == "queued").order_by(
        m.EnvironmentRun.id)).scalars().all()
    for run in queued:
        slot = db.execute(select(m.EnvironmentSlot).where(
            m.EnvironmentSlot.state == "free").order_by(
            m.EnvironmentSlot.id)).scalars().first()
        if slot is None:
            run.queued_note = f"三槽均被占用，于模拟分钟 {clock.now()} 等待"
            notes.append(f"{run.run_no} 等待槽位")
            continue
        run.slot_id = slot.id
        run.data_domain = f"dom-{run.run_no}"
        run.state = "running"
        run.started_at = clock.now()
        slot.state = "occupied"
        slot.run_id = run.id
        slot.data_domain = run.data_domain
        slot.occupied_since = clock.now()
        first = db.execute(select(m.RunConfigResult).where(
            m.RunConfigResult.run_id == run.id,
            m.RunConfigResult.state == "pending").order_by(
            m.RunConfigResult.seq)).scalars().first()
        if first:
            first.state = "clearing_installing"
            first.phase_entered_at = clock.now()
        log(db, "run", f"{run.run_no} 独占 {slot.name}（数据域 {run.data_domain}），开始逐配置串行验收",
            None, {"run_id": run.id, "slot": slot.name, "domain": run.data_domain})
        notes.append(f"{run.run_no} 启动于 {slot.name}")

    # 2) 推进在跑运行
    running = db.execute(select(m.EnvironmentRun).where(
        m.EnvironmentRun.state == "running")).scalars().all()
    for run in running:
        _advance_run(db, run, notes)
    db.commit()
    return notes


def _current_pending(run: m.EnvironmentRun) -> m.RunConfigResult | None:
    return next((r for r in sorted(run.config_results, key=lambda x: x.seq)
                 if r.state in ("clearing_installing", "testing")), None)


def _advance_run(db: Session, run: m.EnvironmentRun, notes: list[str]) -> None:
    build = db.get(m.Build, run.build_id)
    rcr = _current_pending(run)
    if rcr is None:
        return
    entered = rcr.phase_entered_at if rcr.phase_entered_at is not None else clock.now()
    elapsed = clock.now() - entered

    if rcr.state == "clearing_installing":
        # 严格清场 + 安装，共 2 模拟分钟
        if elapsed < rcr.install_clear_minutes:
            return
        # 清场校验：本数据域内不得残留上一配置的记录
        stale = [rec for rec in run.live_records
                 if rec.get("config_key") != rcr.config_key]
        rcr.isolation_check = {
            "checked_at": clock.now(),
            "domain": run.data_domain,
            "stale_records": [dict(s) for s in stale],
            "clean": len(stale) == 0,
        }
        if stale:
            rcr.state = "isolation_failed"
            rcr.failure_reason = (
                f"清场不彻底：数据域 {run.data_domain} 残留上一配置记录 "
                f"{[s.get('record_id') for s in stale]}；本配置不得开始，运行拒收")
            run.state = "isolation_failed"
            _release_slot(db, run)
            log(db, "run", f"{run.run_no} 配置 {rcr.config_key} 隔离失败（清场不干净），终止",
                None, {"run_id": run.id, "config": rcr.config_key})
            notes.append(f"{run.run_no} 隔离失败")
            return
        # 安装事实：装入该构建到本数据域
        run.live_records.append({
            "record_id": f"{run.run_no}-{rcr.config_key}-install",
            "config_key": rcr.config_key, "kind": "install",
            "build_no": build.build_no, "domain": run.data_domain, "ts": clock.now(),
        })
        rcr.records = [dict(x) for x in run.live_records
                       if x.get("config_key") == rcr.config_key]
        rcr.state = "testing"
        rcr.phase_entered_at = clock.now()
        notes.append(f"{run.run_no}/{rcr.config_key} 装入完成，开始测试")
        return

    if rcr.state == "testing":
        # 迟回注入：结果在 delay 之后才返回（演示“旧运行迟回”）
        effective_test = rcr.test_minutes + (run.delay_minutes if rcr.seq == 0 else 0)
        if run.timeout_config == rcr.config_key:
            # 超时未知：超过时限仍无结果，挂起等待原操作查询恢复
            if elapsed >= TEST_TIMEOUT_AT and rcr.actual_output is None:
                rcr.state = "timeout_pending"
                rcr.failure_reason = (
                    f"模拟分钟 {clock.now()} 仍未收到测试回传，按超时未知挂起；"
                    "等待原操作查询恢复后定论，不自动重跑")
                run.state = "timeout_pending"
                log(db, "run", f"{run.run_no}/{rcr.config_key} 超时未知，挂起待查（不重跑）",
                    None, {"run_id": run.id, "config": rcr.config_key})
                notes.append(f"{run.run_no}/{rcr.config_key} 超时待查")
            return
        if elapsed < effective_test:
            return
        _execute_test(db, run, rcr, build)


def _execute_test(db: Session, run: m.EnvironmentRun, rcr: m.RunConfigResult,
                  build: m.Build) -> None:
    """按构建快照中的虚构代码行为真实产生状态与结果（无预置解决标签）。"""
    case = _pick_test_case(db, build.defect_id, rcr.config_key)
    test_input = case.test_input if case else f"default-input@{rcr.config_key}"
    edition = (build.code_edition or {}).get(rcr.config_key, {})
    # 未在代码行为中声明的输入 → 模拟出旧缺陷行为（仍失败）
    actual = edition.get(test_input, f"UNHANDLED_BEHAVIOR({test_input})")
    rcr.test_case_id = case.id if case else None
    rcr.actual_output = actual

    # 测试在本环境本数据域留下记录
    rec = {
        "record_id": f"{run.run_no}-{rcr.config_key}-test",
        "config_key": rcr.config_key, "kind": "test",
        "input": test_input, "output": actual,
        "domain": run.data_domain, "ts": clock.now(),
    }
    run.live_records.append(rec)
    rcr.records = [dict(x) for x in run.live_records
                   if x.get("config_key") == rcr.config_key]

    expected = case.expected_output if case else None
    if expected is not None and actual == expected:
        rcr.state = "passed"
        rcr.failure_reason = None
        log(db, "run", f"{run.run_no}/{rcr.config_key} 通过：实际输出与 QA 预期一致",
            None, {"run_id": run.id, "config": rcr.config_key})
    else:
        rcr.state = "failed"
        rcr.failure_reason = (
            f"实际输出「{actual}」与预期「{expected}」不符；退回开发，"
            "其余配置已通过证据保留在本构建，但缺配置候选不得放行")
        run.state = "failed"
        _release_slot(db, run)
        log(db, "run", f"{run.run_no}/{rcr.config_key} 失败，退回开发（槽位释放）",
            None, {"run_id": run.id, "config": rcr.config_key})
        return

    # 本配置结束 → 严格清场，再进入下一配置
    run.live_records = [x for x in run.live_records
                        if x.get("config_key") != rcr.config_key]
    # 演示注入：指定下一配置清场后仍被污染
    nxt = next((r for r in sorted(run.config_results, key=lambda x: x.seq)
                if r.state == "pending"), None)
    if nxt is not None and run.contamination_config == nxt.config_key:
        run.live_records.append({
            "record_id": f"STALE-{run.run_no}-{rcr.config_key}",
            "config_key": rcr.config_key, "kind": "residual",
            "domain": run.data_domain, "ts": clock.now(),
        })
        log(db, "run", f"注入清场污染：{rcr.config_key} 残留将在 {nxt.config_key} 清场校验时被发现",
            None, {"run_id": run.id})
        nxt.state = "clearing_installing"
        nxt.phase_entered_at = clock.now()
    elif nxt is not None:
        nxt.state = "clearing_installing"
        nxt.phase_entered_at = clock.now()
    else:
        # 全部必验配置通过
        run.state = "passed"
        run.finished_at = clock.now()
        _release_slot(db, run)
        log(db, "run", f"{run.run_no} 全部 {len(run.config_results)} 个必验配置通过，释放 {_slot_name(db, run)}",
            None, {"run_id": run.id})


def resolve_timeout(db: Session, user: m.User, result_id: int, verdict: str,
                    note: str) -> m.RunConfigResult:
    """原操作查询恢复后才定结果；不自动重跑，不掩去原失败。"""
    if user.role != "qa":
        raise PermissionError("仅 QA 可依据原操作查询恢复结果")
    if verdict not in ("passed", "failed"):
        raise ValueError("verdict 必须是 passed 或 failed")
    rcr = db.get(m.RunConfigResult, result_id)
    if rcr is None or rcr.state != "timeout_pending":
        raise ValueError("只能对 timeout_pending 的结果定论")
    run = db.get(m.EnvironmentRun, rcr.run_id)
    rcr.state = verdict
    rcr.resolved_by = user.id
    rcr.resolved_note = (note or f"原操作查询恢复，定论为 {verdict}") + "（未重跑，保留原运行事实）"
    rcr.isolation_check = {**rcr.isolation_check, "resolved_at": clock.now(),
                           "resolution": rcr.resolved_note}
    if verdict == "failed":
        run.state = "failed"
        _release_slot(db, run)
        log(db, "run", f"{run.run_no}/{rcr.config_key} 超时恢复后定论失败（保留原失败，不重跑）",
            user.id, {"run_id": run.id, "result_id": rcr.id})
    else:
        log(db, "run", f"{run.run_no}/{rcr.config_key} 超时恢复后定论通过",
            user.id, {"run_id": run.id, "result_id": rcr.id})
        # 继续后续配置
        nxt = next((r for r in sorted(run.config_results, key=lambda x: x.seq)
                    if r.state == "pending"), None)
        if nxt is not None:
            run.state = "running"
            nxt.state = "clearing_installing"
            nxt.phase_entered_at = clock.now()
        else:
            if all(r.state == "passed" for r in run.config_results):
                run.state = "passed"
                run.finished_at = clock.now()
            _release_slot(db, run)
    db.commit()
    return rcr


def _slot_name(db: Session, run: m.EnvironmentRun) -> str:
    slot = db.get(m.EnvironmentSlot, run.slot_id) if run.slot_id else None
    return slot.name if slot else "（无槽位）"


def _release_slot(db: Session, run: m.EnvironmentRun) -> None:
    if run.slot_id is None:
        return
    slot = db.get(m.EnvironmentSlot, run.slot_id)
    if slot:
        slot.state = "free"
        slot.run_id = None
        slot.data_domain = None
        slot.occupied_since = None
    run.finished_at = clock.now()
