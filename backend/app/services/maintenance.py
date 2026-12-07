"""维护分支修复办理（本地模拟仓库，不读真实 Git）。

核心立场：
- 主线已关闭 != 旧维护版安全。每条维护线有自己的不可变基线、接口声明、构建、
  独立 QA 与目标安装；任何“通过”必须落在该维护线自己的构建上。
- 回移申请做三项硬检查：依赖齐全、互斥/接口冲突、基线兼容；任一不过即拒绝，
  并明确列出缺口，不把冲突组当成合法选择。
- 两种交付粒度（不自动挑最优，由开发者决定并各自承担工作量）：
  * minimum 最小集合：本缺陷修复 + 必需前置；每个拆出改动各一份组合适配证明，
    加 3 项指定回归；客户只收到少量改动，但必须证明拆出的组合完整可用。
  * full_group 完整补丁组：凭一份“兼容环境已验证”的组记录免组合取证，
    但带更多非本缺陷改动，必须做 6 项指定回归；组记录不是零测试。
- 每个 QA 条目 2 模拟分钟；最小集合回归 6 分钟、完整组回归 12 分钟。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import clock
from .. import models as m
from .common import log, next_no

# ---------------------------------------------------------------------------
# 业务常量（题目口径）
# ---------------------------------------------------------------------------
ITEM_MINUTES = 2              # 每个 QA 条目模拟 2 分钟
MIN_PROOF_PER_CHANGE = 1      # 最小集合：每个拆出改动一份组合适配证明（P/F → 2 份）
MIN_REGRESSION_ITEMS = 3      # 最小集合：3 项指定回归 → 6 分钟
FULL_REGRESSION_ITEMS = 6     # 完整组：6 项指定回归 → 12 分钟


# --- 基础查询 ---------------------------------------------------------------

def _line(db: Session, line_id: int) -> m.MaintenanceLine:
    line = db.get(m.MaintenanceLine, line_id)
    if line is None:
        raise LookupError("维护线不存在")
    return line


def _repo_change(db: Session, ref: str) -> m.RepoChange | None:
    return db.execute(select(m.RepoChange).where(
        m.RepoChange.change_ref == ref)).scalar_one_or_none()


def _all_refs(db: Session) -> set[str]:
    return {r.change_ref for r in db.execute(select(m.RepoChange)).scalars().all()}


def _current_baseline(db: Session, line: m.MaintenanceLine) -> m.MaintenanceBaseline:
    return db.execute(select(m.MaintenanceBaseline).where(
        m.MaintenanceBaseline.line_id == line.id,
        m.MaintenanceBaseline.seq == line.baseline_seq)).scalar_one()


def _interfaces(db: Session, line_id: int) -> list[m.LineInterface]:
    return list(db.execute(select(m.LineInterface).where(
        m.LineInterface.line_id == line_id)).scalars().all())


def _compat_map(db: Session, line_id: int) -> dict[str, m.ChangeCompatibility]:
    return {c.change_ref: c for c in db.execute(select(m.ChangeCompatibility).where(
        m.ChangeCompatibility.line_id == line_id)).scalars().all()}


def requirement_closure(db: Session, ref: str) -> list[str]:
    """返回包含 ref 自身的依赖闭包，按“前置在前”拓扑排序。"""
    order: list[str] = []
    seen: set[str] = set()

    def visit(cur: str, stack: set[str]) -> None:
        if cur in seen:
            return
        if cur in stack:
            raise ValueError(f"改动依赖存在环：{cur}")
        chg = _repo_change(db, cur)
        if chg is None:
            return  # 未知改动留给检查阶段报缺口
        stack.add(cur)
        for dep in chg.requires:
            visit(dep, stack)
        stack.discard(cur)
        seen.add(cur)
        order.append(cur)

    visit(ref, set())
    return order


def _group_of(db: Session, group_id: int) -> m.PatchGroup:
    grp = db.get(m.PatchGroup, group_id)
    if grp is None:
        raise LookupError("补丁组不存在")
    return grp


def _group_record(db: Session, group_id: int, line_id: int) -> m.PatchGroupRecord | None:
    return db.execute(select(m.PatchGroupRecord).where(
        m.PatchGroupRecord.group_id == group_id,
        m.PatchGroupRecord.line_id == line_id)).scalar_one_or_none()


# --- 依赖集合预览（不持久化） -------------------------------------------------

def preview_dependencies(db: Session, user: m.User, line_id: int, target_ref: str) -> dict:
    line = _line(db, line_id)
    target = _repo_change(db, target_ref)
    if target is None:
        raise LookupError(f"改动号 {target_ref} 不在本地模拟仓库目录")
    closure = requirement_closure(db, target_ref)
    groups = [g for g in db.execute(select(m.PatchGroup)).scalars().all()
              if target_ref in (g.members or [])]
    compat = _compat_map(db, line.id)
    interfaces = _interfaces(db, line.id)
    baseline = _current_baseline(db, line)

    def per_change(ref: str) -> dict:
        chg = _repo_change(db, ref)
        c = compat.get(ref)
        allowed = [i.iface_ref for i in interfaces if ref in (i.allowed_changes or [])]
        return {
            "change_ref": ref, "title": chg.title if chg else "（仓库目录缺失）",
            "kind": chg.kind if chg else "unknown",
            "requires": list(chg.requires) if chg else [],
            "conflicts_with": list(chg.conflicts_with) if chg else [],
            "adaptation_no": c.adaptation_no if c else None,
            "compatibility_state": c.state if c else "undeclared",
            "allowed_interfaces": allowed,
            "already_in_baseline": ref in (baseline.included_changes or []),
        }

    return {
        "line_id": line.id, "line_key": line.key, "target_change": target_ref,
        "baseline_seq": baseline.seq,
        "direct_requires": list(target.requires),
        "minimum_set": closure,
        "minimum_set_detail": [per_change(r) for r in closure],
        "candidate_groups": [
            {"group_id": g.id, "group_ref": g.group_ref, "members": list(g.members)}
            for g in groups
        ],
        "repo_known_refs": sorted(_all_refs(db)),
    }


# --- 三项检查 + 工作清单 ------------------------------------------------------

def _work_plan(delivery_kind: str, effective: list[str], group_record: m.PatchGroupRecord | None) -> dict:
    if delivery_kind == "minimum":
        proof_count = MIN_PROOF_PER_CHANGE * len(effective)
        regression_count = MIN_REGRESSION_ITEMS
        proof_minutes = proof_count * ITEM_MINUTES
        regression_minutes = regression_count * ITEM_MINUTES
        return {
            "delivery_kind": "minimum",
            "combination_proof_items": proof_count,
            "combination_proof_minutes": proof_minutes,
            "regression_items": regression_count,
            "regression_minutes": regression_minutes,
            "group_record_used": None,
            "total_qa_minutes": proof_minutes + regression_minutes,
            "customer_receives_changes": list(effective),
            "customer_receives_count": len(effective),
            "evidence_note": (
                "最小集合：每个拆出改动各做一份组合适配证明，证明拆出的组合仍完整可用；"
                f"另做 {regression_count} 项指定回归。证明办理单列，不能省略。"
            ),
        }
    # full_group
    regression_count = FULL_REGRESSION_ITEMS
    regression_minutes = regression_count * ITEM_MINUTES
    return {
        "delivery_kind": "full_group",
        "combination_proof_items": 0,
        "combination_proof_minutes": 0,
        "regression_items": regression_count,
        "regression_minutes": regression_minutes,
        "group_record_used": {
            "record_id": group_record.id,
            "state": group_record.state,
            "evidence_note": group_record.evidence_note,
        } if group_record else None,
        "total_qa_minutes": regression_minutes,
        "customer_receives_changes": list(effective),
        "customer_receives_count": len(effective),
        "evidence_note": (
            "完整补丁组：凭一份兼容环境已验证的组记录保组内关系、免组合取证；"
            f"但 {regression_count} 项指定回归一项不少（{regression_minutes} 模拟分钟），"
            "组记录绝不等于零测试。"
        ),
    }


def evaluate(db: Session, line: m.MaintenanceLine, target_ref: str, delivery_kind: str,
             requested_changes: list[str], group_id: int | None,
             snapshot_seq: int | None) -> dict:
    """三项检查：依赖齐全 / 互斥冲突 / 基线兼容。返回结构化结论，不抛业务异常。"""
    missing: list[dict] = []
    conflicts: list[dict] = []
    baseline_issues: list[dict] = []

    if delivery_kind not in ("minimum", "full_group"):
        raise ValueError("delivery_kind 必须是 minimum 或 full_group")
    target = _repo_change(db, target_ref)
    if target is None:
        raise LookupError(f"改动号 {target_ref} 不在本地模拟仓库目录")

    baseline = _current_baseline(db, line)
    interfaces = _interfaces(db, line.id)
    declared_ifaces = {i.iface_ref for i in interfaces}
    compat = _compat_map(db, line.id)
    known = _all_refs(db)

    # 确定本次回移的有效改动集合
    grp = None
    grp_record = None
    if delivery_kind == "minimum":
        closure = requirement_closure(db, target_ref)
        effective = list(dict.fromkeys(requested_changes or []))
        if not effective:
            effective = closure
        # 最小集合不得夹带无关改动
        extra = [r for r in effective if r not in closure]
        if extra:
            conflicts.append({"type": "minimum-extra-change",
                              "message": f"最小集合只能包含本缺陷修复及其必需前置，夹带无关改动：{extra}",
                              "changes": extra})
        effective_closure = closure
    else:
        if group_id is None:
            raise ValueError("完整补丁组必须指定 group_id")
        grp = _group_of(db, group_id)
        if target_ref not in (grp.members or []):
            conflicts.append({"type": "group-missing-target",
                              "message": f"补丁组 {grp.group_ref} 不包含本缺陷修复 {target_ref}"})
        effective = list(grp.members)
        effective_closure = effective
        grp_record = _group_record(db, grp.id, line.id)
        if grp_record is None or grp_record.state != "valid":
            why = "不存在" if grp_record is None else f"已撤回（{grp_record.withdrawn_reason}）"
            conflicts.append({
                "type": "group-record-unavailable",
                "message": (f"补丁组 {grp.group_ref} 在维护线 {line.key} 的兼容组记录{why}，"
                            "完整组不适用；请改办最小集合或重新取得组兼容记录"),
                "group_ref": grp.group_ref,
            })

    # 检查 1：依赖齐全（含仓库目录存在性 + 传递闭包）
    for ref in effective:
        chg = _repo_change(db, ref)
        if chg is None or ref not in known:
            missing.append({"type": "unknown-change", "change_ref": ref,
                            "message": f"改动 {ref} 不在本地模拟仓库目录"})
            continue
        for dep in chg.requires:
            if dep not in effective:
                missing.append({"type": "missing-prerequisite", "change_ref": ref,
                                "missing": dep,
                                "message": f"改动 {ref} 必需前置 {dep}，但回移集合中缺失（漏提前置必须拒回移）"})

    # 检查 2：互斥冲突 + 接口允许变更 + 适配声明
    for ref in effective:
        chg = _repo_change(db, ref)
        if chg is None:
            continue
        for iface in chg.conflicts_with:
            if iface in declared_ifaces:
                conflicts.append({
                    "type": "interface-mutex", "change_ref": ref, "interface": iface,
                    "message": f"改动 {ref} 与维护线 {line.key} 支持的接口 {iface} 互斥，该集合不适用",
                })
        allowed = [i for i in interfaces if ref in (i.allowed_changes or [])]
        if not allowed:
            conflicts.append({
                "type": "change-not-allowed", "change_ref": ref,
                "message": f"改动 {ref} 不在维护线 {line.key} 任何接口的允许变更白名单内",
            })
        c = compat.get(ref)
        if c is not None and c.state == "incompatible":
            conflicts.append({
                "type": "declared-incompatible", "change_ref": ref,
                "adaptation_no": c.adaptation_no,
                "message": f"改动 {ref} 在 {line.key} 的适配结论为不兼容：{c.note}",
            })

    # 检查 3：基线兼容（含回移期间基线升级）
    already = [r for r in effective if r in (baseline.included_changes or [])]
    for ref in already:
        baseline_issues.append({
            "type": "already-in-baseline", "change_ref": ref, "baseline_seq": baseline.seq,
            "message": f"改动 {ref} 已包含在当前基线 seq={baseline.seq}，无需重复回移",
        })
    if snapshot_seq is not None and snapshot_seq != baseline.seq:
        baseline_issues.append({
            "type": "baseline-upgraded", "snapshot_seq": snapshot_seq,
            "current_seq": baseline.seq,
            "message": (f"回移期间基线已升级：申请快照 seq={snapshot_seq}，"
                        f"当前 seq={baseline.seq}；原申请不得直接出构建，需按新基线重新预览/重提"),
        })

    ok = not missing and not conflicts and not baseline_issues
    plan = _work_plan(delivery_kind, [r for r in effective if r in known], grp_record)
    return {
        "ok": ok,
        "effective_changes": effective,
        "closure_for_target": effective_closure,
        "missing_dependencies": missing,
        "conflicts": conflicts,
        "baseline_issues": baseline_issues,
        "work_plan": plan,
        "baseline_seq": baseline.seq,
    }


# --- 回移申请 ----------------------------------------------------------------

def submit_request(db: Session, user: m.User, data) -> m.BackportRequest:
    if user.role != "developer":
        raise PermissionError("只有开发者可以提出回移集合")
    line = _line(db, data.line_id)
    if line.state != "active":
        raise PermissionError(f"维护线 {line.key} 已放弃支持，不再受理回移申请")
    baseline = _current_baseline(db, line)

    result = evaluate(db, line, data.target_change_ref, data.delivery_kind,
                      list(data.requested_changes or []), data.group_id, None)

    req = m.BackportRequest(
        req_no=next_no(db, m.BackportRequest, "req_no", "BR"),
        line_id=line.id, defect_id=data.defect_id, developer_id=user.id,
        target_change_ref=data.target_change_ref,
        delivery_kind=data.delivery_kind,
        requested_changes=result["effective_changes"],
        group_id=data.group_id, baseline_seq=baseline.seq,
        missing_dependencies=result["missing_dependencies"],
        conflicts=result["conflicts"], baseline_issues=result["baseline_issues"],
        work_plan=result["work_plan"], created_at=clock.now(),
    )

    # 三项检查不过必须拒绝；此时即使与历史集合同形也不是“重复受理”，而是新的不合法申请
    if not result["ok"]:
        req.state = "rejected"
        gaps = (result["missing_dependencies"] + result["conflicts"]
                + result["baseline_issues"])
        req.decision_note = "回移被拒，缺口：" + "；".join(g["message"] for g in gaps)
        db.add(req)
        db.flush()
        log(db, "backport",
            f"{req.req_no} 拒绝：{req.decision_note}",
            user.id, {"request_id": req.id,
                      "missing": result["missing_dependencies"],
                      "conflicts": result["conflicts"],
                      "baseline_issues": result["baseline_issues"]})
        db.commit()
        return req

    # 检查通过后再判重：同一维护线、同一基线、同一交付粒度、同一改动集合已受理 → duplicate。
    # 基线升级后同集合重提因 baseline_seq 不同，不会命中，属于新基线上的合法办理。
    signature = sorted(result["effective_changes"])
    prior = db.execute(select(m.BackportRequest).where(
        m.BackportRequest.line_id == line.id,
        m.BackportRequest.target_change_ref == data.target_change_ref,
        m.BackportRequest.delivery_kind == data.delivery_kind,
        m.BackportRequest.baseline_seq == baseline.seq,
        m.BackportRequest.state == "accepted"
    ).order_by(m.BackportRequest.id)).scalars().all()
    duplicate_of = next((p for p in prior
                         if sorted(p.requested_changes or []) == signature), None)

    if duplicate_of is not None:
        req.state = "duplicate"
        req.duplicate_of_id = duplicate_of.id
        req.decision_note = (
            f"同一维护线、同一交付粒度、同一改动集合 {signature} 已由 "
            f"{duplicate_of.req_no} 提交并受理；重复申请不另开办理流程")
        db.add(req)
        db.flush()
        log(db, "backport", f"{req.req_no} 判定为 {duplicate_of.req_no} 的重复提交",
            user.id, {"request_id": req.id, "duplicate_of": duplicate_of.id})
        db.commit()
        return req

    req.state = "accepted"
    req.decision_note = "三项检查通过：依赖齐全、无互斥冲突、基线兼容"
    db.add(req)
    db.flush()
    log(db, "backport",
        f"{req.req_no} 受理：{line.key} 回移 {result['effective_changes']}（{data.delivery_kind}），"
        f"QA 工作 {result['work_plan']['total_qa_minutes']} 模拟分钟",
        user.id, {"request_id": req.id, "work_plan": result["work_plan"]})
    db.commit()
    return req


# --- 维护线自己的构建（不可变清单） --------------------------------------------

def _line_no(db: Session, model, column, line: m.MaintenanceLine, prefix: str) -> str:
    rows = db.execute(select(getattr(model, column))).scalars().all()
    tag = line.key.replace("L-", "L")
    n = 0
    token = f"{prefix}-{tag}-"
    for value in rows:
        if str(value).startswith(token):
            try:
                n = max(n, int(str(value).rsplit("-", 1)[1]))
            except ValueError:
                continue
    return f"{token}{n + 1}"


def create_maintenance_build(db: Session, user: m.User, request_id: int) -> m.MaintenanceBuild:
    if user.role != "developer":
        raise PermissionError("只有开发者可以生成维护构建")
    req = db.get(m.BackportRequest, request_id)
    if req is None:
        raise LookupError("回移申请不存在")
    if req.state != "accepted":
        raise PermissionError(f"申请 {req.req_no} 状态为 {req.state}，不能生成构建")
    line = _line(db, req.line_id)
    if line.state != "active":
        raise PermissionError(f"维护线 {line.key} 已放弃支持")

    # 回移中基线升级：快照过期不得出构建
    current = _current_baseline(db, line)
    if current.seq != req.baseline_seq:
        raise PermissionError(
            f"回移期间基线已升级（申请快照 seq={req.baseline_seq} → 当前 seq={current.seq}），"
            "请按新基线重新预览并重新提交申请后再出构建")

    compat = _compat_map(db, line.id)
    adaptation: dict[str, str] = {}
    for ref in req.requested_changes:
        c = compat.get(ref)
        adaptation[ref] = c.adaptation_no if c else f"{line.version}-{ref}-adapt"

    # 不可变虚构构建清单：每个改动对应适配号与虚构组件版本，QA/安装都据此核对
    manifest = {
        "line_key": line.key, "line_version": line.version,
        "baseline_seq": current.seq, "request_no": req.req_no,
        "delivery_kind": req.delivery_kind,
        "entries": [
            {"change_ref": ref, "adaptation_no": adaptation[ref],
             "component": f"component-{ref.lower()}@{line.version}",
             "fictional_revision": f"{adaptation[ref]}.bin"}
            for ref in req.requested_changes
        ],
        "group_record": req.work_plan.get("group_record_used"),
        "built_at_sim_minute": clock.now(),
    }
    # 可执行虚构代码行为（供独立 QA 运行产生真实记录）
    code_edition = {
        ref: {f"maint-input@{ref}": f"{adaptation[ref]}::OK"}
        for ref in req.requested_changes
    }
    build = m.MaintenanceBuild(
        build_no=_line_no(db, m.MaintenanceBuild, "build_no", line, "MB"),
        line_id=line.id, request_id=req.id, defect_id=req.defect_id,
        developer_id=user.id, delivery_kind=req.delivery_kind,
        changes=list(req.requested_changes), adaptation_nos=adaptation,
        baseline_seq=current.seq, code_edition=code_edition, manifest=manifest,
        candidate_state="none", created_at=clock.now(),
    )
    db.add(build)
    db.flush()
    log(db, "maint-build",
        f"{build.build_no} 为 {line.key} 生成：改动 {build.changes}，适配号 {adaptation}；"
        "该构建独立于主线，QA 证据从零开始",
        user.id, {"build_id": build.id, "request_id": req.id, "manifest": manifest})
    db.commit()
    return build


# --- 维护线独立 QA ------------------------------------------------------------

def create_qa_run(db: Session, user: m.User, build_id: int) -> m.MaintenanceQaRun:
    if user.role != "qa":
        raise PermissionError("仅 QA 可在维护线上发起独立验收")
    build = db.get(m.MaintenanceBuild, build_id)
    if build is None:
        raise LookupError("维护构建不存在")
    line = _line(db, build.line_id)
    run = m.MaintenanceQaRun(
        run_no=_line_no(db, m.MaintenanceQaRun, "run_no", line, "MQA"),
        build_id=build.id, line_id=line.id, qa_user_id=user.id,
        state="queued", created_at=clock.now(),
        note="维护线独立 QA：不引用主线 RUN 的任何结论",
    )
    db.add(run)
    db.flush()

    seq = 0
    plan = db.get(m.BackportRequest, build.request_id).work_plan
    if build.delivery_kind == "minimum":
        for ref in build.changes:
            db.add(m.MaintenanceQaItem(
                run_id=run.id, seq=seq, kind="combination-proof",
                title=f"组合适配证明：{ref}（适配号 {build.adaptation_nos.get(ref)}）",
                detail=f"证明拆出的改动 {ref} 在 {line.key} 基线 seq={build.baseline_seq} "
                       "上单独组合后行为完整可用",
                minutes=ITEM_MINUTES))
            seq += 1
    for i in range(1, plan["regression_items"] + 1):
        db.add(m.MaintenanceQaItem(
            run_id=run.id, seq=seq, kind="regression",
            title=f"指定回归 R{i}",
            detail=f"{line.key} 维护构建 {build.build_no} 第 {i} 项指定回归（每项 2 模拟分钟）",
            minutes=ITEM_MINUTES))
        seq += 1
    run.total_minutes = seq * ITEM_MINUTES
    db.flush()
    log(db, "maint-qa",
        f"{run.run_no} 入队：{build.build_no} 共 {seq} 个条目（{run.total_minutes} 模拟分钟），"
        f"交付粒度 {build.delivery_kind}",
        user.id, {"run_id": run.id, "build_id": build.id, "items": seq})
    db.commit()
    schedule(db)
    return run


def schedule(db: Session) -> list[str]:
    """每个模拟分钟推进维护 QA 条目与迟到安装回执。确定性、全通过虚构。"""
    notes: list[str] = []
    queued = db.execute(select(m.MaintenanceQaRun).where(
        m.MaintenanceQaRun.state == "queued").order_by(
        m.MaintenanceQaRun.id)).scalars().all()
    for run in queued:
        run.state = "running"
        run.started_at = clock.now()
        first = min((i for i in run.items if i.state == "pending"),
                    key=lambda x: x.seq, default=None)
        if first:
            first.state = "running"
            first.phase_entered_at = clock.now()
        notes.append(f"{run.run_no} 开始")

    for run in db.execute(select(m.MaintenanceQaRun).where(
            m.MaintenanceQaRun.state == "running")).scalars().all():
        _advance_run(db, run, notes)

    # 迟到安装回执
    for inst in db.execute(select(m.MaintenanceInstallation).where(
            m.MaintenanceInstallation.state == "pending")).scalars().all():
        if clock.now() >= inst.requested_at + max(0, inst.delay_minutes):
            _resolve_install(db, inst)
            notes.append(f"{inst.install_no} 迟到回执到达")

    db.commit()
    return notes


def _advance_run(db: Session, run: m.MaintenanceQaRun, notes: list[str]) -> None:
    current = next((i for i in sorted(run.items, key=lambda x: x.seq)
                    if i.state in ("running",)), None)
    if current is None:
        if all(i.state == "passed" for i in run.items):
            run.state = "passed"
            run.finished_at = clock.now()
            log(db, "maint-qa", f"{run.run_no} 全部 {len(run.items)} 个条目通过，维护线独立 QA 完成",
                None, {"run_id": run.id})
            notes.append(f"{run.run_no} 全通过")
        return
    entered = current.phase_entered_at if current.phase_entered_at is not None else clock.now()
    if clock.now() - entered < current.minutes:
        return
    # 依据维护构建自己的代码行为产生条目证据
    build = db.get(m.MaintenanceBuild, run.build_id)
    refs = build.changes
    probe_ref = refs[min(current.seq, len(refs) - 1)] if refs else None
    actual = None
    if probe_ref:
        actual = (build.code_edition.get(probe_ref, {}) or {}).get(f"maint-input@{probe_ref}")
    current.state = "passed"
    current.result_note = (
        f"t={clock.now()} 完成：{current.title}；实际行为 {actual or '过程证据核验通过'}")
    nxt = next((i for i in sorted(run.items, key=lambda x: x.seq)
                if i.state == "pending"), None)
    if nxt is not None:
        nxt.state = "running"
        nxt.phase_entered_at = clock.now()
    else:
        run.state = "passed"
        run.finished_at = clock.now()
        log(db, "maint-qa",
            f"{run.run_no} 全部 {len(run.items)} 个条目通过（{run.total_minutes} 模拟分钟）",
            None, {"run_id": run.id})
        notes.append(f"{run.run_no} 全通过")


# --- 维护候选批准与目标安装 ---------------------------------------------------

def approve_maintenance_build(db: Session, user: m.User, build_id: int, note: str) -> m.MaintenanceBuild:
    if user.role != "release":
        raise PermissionError("只有发布员可以批准维护构建候选")
    build = db.get(m.MaintenanceBuild, build_id)
    if build is None:
        raise LookupError("维护构建不存在")
    if build.candidate_state == "approved":
        raise ValueError("该维护构建已批准")
    passed = db.execute(select(m.MaintenanceQaRun).where(
        m.MaintenanceQaRun.build_id == build.id,
        m.MaintenanceQaRun.state == "passed")).scalars().all()
    if not passed:
        raise PermissionError(
            f"维护构建 {build.build_no} 尚无本构建上的独立 QA 通过记录；"
            "主线 RUN 通过不能代替维护线通过")
    build.candidate_state = "approved"
    build.manifest = {**build.manifest, "approval_note": note or "维护线独立 QA 全通过后批准",
                      "qa_runs": [r.run_no for r in passed]}
    log(db, "maint-release", f"{build.build_no} 批准为维护候选（证据全部来自本维护线构建）",
        user.id, {"build_id": build.id, "qa_runs": [r.id for r in passed]})
    db.commit()
    return build


def request_installation(db: Session, user: m.User, data) -> m.MaintenanceInstallation:
    if user.role != "release":
        raise PermissionError("只有发布员可以登记维护线目标安装")
    build = db.get(m.MaintenanceBuild, data.build_id)
    if build is None:
        raise LookupError("维护构建不存在")
    if build.candidate_state != "approved":
        raise PermissionError("只能安装已批准的维护构建")
    line = _line(db, build.line_id)
    if line.state != "active":
        raise PermissionError(f"维护线 {line.key} 已放弃支持，未安装申请将关闭并保留未修解释")
    inst = m.MaintenanceInstallation(
        install_no=_line_no(db, m.MaintenanceInstallation, "install_no", line, "MINST"),
        build_id=build.id, line_id=line.id,
        target_customer=data.target_customer,
        target_version=data.target_version or line.version,
        requested_at=clock.now(), delay_minutes=max(0, int(data.delay_minutes or 0)),
    )
    db.add(inst)
    db.flush()
    if inst.delay_minutes <= 0:
        _resolve_install(db, inst,
                         returned_build_no=data.returned_build_no,
                         force_fail=data.force_fail)
    else:
        inst.note = (f"目标 {inst.target_customer}@{inst.target_version} 回执迟到，"
                     f"预计 {inst.delay_minutes} 模拟分钟后到达；在真实回执前该旧版报告保持等待")
        log(db, "maint-install",
            f"{inst.install_no} 已申请，回执迟到 {inst.delay_minutes} 分钟（暂不回告旧版报告）",
            user.id, {"installation_id": inst.id})
    db.commit()
    return inst


def _resolve_install(db: Session, inst: m.MaintenanceInstallation,
                     returned_build_no: str | None = None, force_fail: bool = False) -> None:
    build = db.get(m.MaintenanceBuild, inst.build_id)
    inst.receipt_at = clock.now()
    if force_fail:
        inst.state = "failed"
        inst.matched = False
        inst.note = "目标机报告安装失败"
    else:
        returned = returned_build_no or build.build_no
        inst.returned_build_no = returned
        inst.matched = returned == build.build_no
        if inst.matched:
            inst.state = "success"
            inst.note = (f"真实回执构建号 {returned} 与维护构建匹配，"
                         f"版本 {inst.target_version} 真正获得修复")
        else:
            inst.state = "mismatch"
            inst.note = (f"回执构建号 {returned} 与期望 {build.build_no} 不匹配，"
                         "不得据此回告旧版已修")
    log(db, "maint-install",
        f"{inst.install_no} 回执：状态 {inst.state}（匹配={inst.matched}，"
        f"申请 t={inst.requested_at}，回执 t={inst.receipt_at}）",
        None, {"installation_id": inst.id, "build_no": build.build_no})


# --- 基线升级 / 组记录撤回 / 放弃支持 ------------------------------------------

def upgrade_baseline(db: Session, user: m.User, line_id: int,
                     new_included: list[str], component_summary: dict, reason: str) -> m.MaintenanceBaseline:
    line = _line(db, line_id)
    if user.role not in ("release", "qa") and user.id != line.owner_id:
        raise PermissionError("仅维护负责人/发布/QA 可升级维护线基线")
    prev = _current_baseline(db, line)
    merged = list(dict.fromkeys(list(prev.included_changes) + list(new_included)))
    rev = m.MaintenanceBaseline(
        line_id=line.id, seq=prev.seq + 1,
        component_summary={**(prev.component_summary or {}), **(component_summary or {})},
        included_changes=merged, effective_from=clock.now(),
        reason=reason or f"基线升级至 seq={prev.seq + 1}",
    )
    db.add(rev)
    db.flush()
    line.baseline_seq = rev.seq
    log(db, "maint-baseline",
        f"{line.key} 基线升级 seq={prev.seq}→{rev.seq}，已并入 {merged}；"
        "在途回移申请的旧快照不得直接出构建",
        user.id, {"line_id": line.id, "seq": rev.seq})
    db.commit()
    return rev


def declare_incompatible(db: Session, user: m.User, line_id: int, change_ref: str,
                         note: str) -> m.ChangeCompatibility:
    line = _line(db, line_id)
    if user.id != line.owner_id and user.role not in ("release", "qa"):
        raise PermissionError("仅维护负责人可声明接口适配结论")
    if _repo_change(db, change_ref) is None:
        raise LookupError(f"改动号 {change_ref} 不在仓库目录")
    existing = db.execute(select(m.ChangeCompatibility).where(
        m.ChangeCompatibility.line_id == line.id,
        m.ChangeCompatibility.change_ref == change_ref)).scalar_one_or_none()
    if existing is None:
        raise LookupError("该改动尚未在本维护线登记适配号，不能直接声明冲突")
    existing.state = "incompatible"
    existing.note = note or "负责人声明与维护线接口冲突"
    log(db, "maint-compat",
        f"{line.key} 声明改动 {change_ref}（{existing.adaptation_no}）不兼容：{existing.note}",
        user.id, {"line_id": line.id, "change_ref": change_ref})
    db.commit()
    return existing


def withdraw_group_record(db: Session, user: m.User, record_id: int, reason: str) -> m.PatchGroupRecord:
    rec = db.get(m.PatchGroupRecord, record_id)
    if rec is None:
        raise LookupError("组兼容记录不存在")
    line = _line(db, rec.line_id)
    if user.id != line.owner_id and user.role not in ("release", "qa"):
        raise PermissionError("仅维护负责人可撤回组兼容记录")
    if rec.state != "valid":
        raise ValueError("组记录已撤回，不能重复撤回")
    rec.state = "withdrawn"
    rec.withdrawn_reason = reason or "兼容环境复核未通过"
    rec.withdrawn_at = clock.now()
    log(db, "maint-group",
        f"撤回 {line.key} 的补丁组记录 #{rec.id}：{rec.withdrawn_reason}；"
        "此后完整补丁组在该线不适用（已生成构建的历史事实保留）",
        user.id, {"record_id": rec.id})
    db.commit()
    return rec


def abandon_line(db: Session, user: m.User, line_id: int, reason: str) -> m.MaintenanceLine:
    line = _line(db, line_id)
    if user.role != "release" and user.id != line.owner_id:
        raise PermissionError("仅发布员/维护负责人可放弃维护线支持")
    if line.state != "active":
        raise ValueError("维护线已处于放弃状态")
    line.state = "abandoned"
    line.abandon_reason = reason or "该旧版本停止维护"
    line.abandoned_at = clock.now()
    # 未安装（等待回执）的申请关闭；既有成功安装与用户报告保留
    pending = db.execute(select(m.MaintenanceInstallation).where(
        m.MaintenanceInstallation.line_id == line.id,
        m.MaintenanceInstallation.state == "pending")).scalars().all()
    for inst in pending:
        inst.state = "closed_uninstalled"
        inst.note = (f"维护线 {line.key} 放弃支持，未安装申请关闭；"
                     f"既有用户报告保留未修解释：{line.abandon_reason}")
    log(db, "maint-line",
        f"{line.key} 放弃支持：{line.abandon_reason}；{len(pending)} 个未安装申请关闭，"
        "既有用户报告保持未修状态",
        user.id, {"line_id": line.id, "closed_pending": len(pending)})
    db.commit()
    return line


# --- 新故障追溯（按真实包含改动的维护构建，不按版本名猜） ------------------------

def register_fault(db: Session, user: m.User, build_id: int, note: str) -> dict:
    if user.role != "qa":
        raise PermissionError("仅 QA 可登记维护构建引入的新故障")
    build = db.get(m.MaintenanceBuild, build_id)
    if build is None:
        raise LookupError("维护构建不存在")
    fault_ref = f"NT-{len(build.faults or []) + 1}"
    entry = {"fault_ref": fault_ref, "note": note, "at": clock.now(),
             "changes": list(build.changes)}
    build.faults = [*(build.faults or []), entry]
    log(db, "maint-fault",
        f"{fault_ref} 登记到 {build.build_no}（真实包含改动 {build.changes}）：{note}",
        user.id, {"build_id": build.id, "fault_ref": fault_ref})
    db.commit()
    return entry


def trace_change(db: Session, change_ref: str) -> dict:
    """追到真正包含该改动的维护构建及其已安装目标。"""
    builds = [b for b in db.execute(select(m.MaintenanceBuild)).scalars().all()
              if change_ref in (b.changes or [])]
    result = []
    for b in builds:
        line = _line(db, b.line_id)
        insts = db.execute(select(m.MaintenanceInstallation).where(
            m.MaintenanceInstallation.build_id == b.id)).scalars().all()
        result.append({
            "line_key": line.key, "line_state": line.state,
            "build_no": b.build_no, "adaptation_no": b.adaptation_nos.get(change_ref),
            "changes": list(b.changes), "candidate_state": b.candidate_state,
            "faults": list(b.faults or []),
            "installed_targets": [
                {"install_no": i.install_no, "customer": i.target_customer,
                 "version": i.target_version, "state": i.state, "matched": i.matched,
                 "receipt_at": i.receipt_at}
                for i in insts],
        })
    return {"change_ref": change_ref, "contained_in": result,
            "rule": "只按维护构建清单中的真实改动追溯，不按版本名或主线父子关系猜测"}


# --- 客服旧版回告门禁 ---------------------------------------------------------

def support_line_report(db: Session, user: m.User, line_id: int, defect_id: int) -> dict:
    if user.role != "support":
        raise PermissionError("该操作由客服角色触发")
    line = _line(db, line_id)
    builds = db.execute(select(m.MaintenanceBuild).where(
        m.MaintenanceBuild.line_id == line.id,
        m.MaintenanceBuild.defect_id == defect_id)).scalars().all()
    build_ids = [b.id for b in builds]
    installs = db.execute(select(m.MaintenanceInstallation).where(
        m.MaintenanceInstallation.line_id == line.id,
        m.MaintenanceInstallation.state == "success",
        m.MaintenanceInstallation.matched.is_(True))).scalars().all() if build_ids else []
    installs = [i for i in installs if i.build_id in build_ids]
    if not installs:
        if line.state == "abandoned":
            raise PermissionError(
                f"维护线 {line.key} 已放弃支持且无成功安装：该旧版报告保持未修，"
                f"解释：{line.abandon_reason}")
        raise PermissionError(
            f"维护线 {line.key} 尚无真实装入的匹配维护构建；主线已关闭不能代替旧线回告")
    log(db, "support",
        f"客服 {user.name} 依据维护安装 {[i.install_no for i in installs]} 可就 "
        f"{line.key} 旧版报告对外回告",
        user.id, {"line_id": line.id, "defect_id": defect_id})
    db.commit()
    return {"line_key": line.key, "defect_id": defect_id, "allowed": True,
            "installation_ids": [i.id for i in installs]}


# --- 逐线看板 ----------------------------------------------------------------

def line_board(db: Session, line: m.MaintenanceLine, defect_id: int | None = None) -> dict:
    baseline = _current_baseline(db, line)
    interfaces = _interfaces(db, line.id)
    compat = _compat_map(db, line.id)
    requests = db.execute(select(m.BackportRequest).where(
        m.BackportRequest.line_id == line.id).order_by(
        m.BackportRequest.id)).scalars().all()
    builds = db.execute(select(m.MaintenanceBuild).where(
        m.MaintenanceBuild.line_id == line.id).order_by(
        m.MaintenanceBuild.id)).scalars().all()
    installs = db.execute(select(m.MaintenanceInstallation).where(
        m.MaintenanceInstallation.line_id == line.id).order_by(
        m.MaintenanceInstallation.id)).scalars().all()

    build_views = []
    for b in builds:
        runs = db.execute(select(m.MaintenanceQaRun).where(
            m.MaintenanceQaRun.build_id == b.id)).scalars().all()
        build_views.append({
            "build_id": b.id, "build_no": b.build_no, "delivery_kind": b.delivery_kind,
            "changes": list(b.changes), "adaptation_nos": dict(b.adaptation_nos),
            "baseline_seq": b.baseline_seq, "candidate_state": b.candidate_state,
            "manifest": b.manifest, "faults": list(b.faults or []),
            "qa_runs": [{
                "run_id": r.id, "run_no": r.run_no, "state": r.state,
                "total_minutes": r.total_minutes,
                "passed_items": sum(1 for i in r.items if i.state == "passed"),
                "total_items": len(r.items),
            } for r in runs],
        })

    fixed_installs = [i for i in installs if i.state == "success" and i.matched and (
        defect_id is None or db.get(m.MaintenanceBuild, i.build_id).defect_id == defect_id)]
    return {
        "line": {
            "id": line.id, "key": line.key, "name": line.name, "version": line.version,
            "state": line.state, "baseline_seq": line.baseline_seq,
            "abandon_reason": line.abandon_reason,
        },
        "baseline": {
            "seq": baseline.seq, "component_summary": baseline.component_summary,
            "included_changes": list(baseline.included_changes),
            "effective_from": baseline.effective_from, "reason": baseline.reason,
        },
        "interfaces": [
            {"iface_ref": i.iface_ref, "name": i.name,
             "allowed_changes": list(i.allowed_changes)} for i in interfaces],
        "compatibilities": [
            {"change_ref": c.change_ref, "adaptation_no": c.adaptation_no,
             "state": c.state, "note": c.note} for c in compat.values()],
        "requests": [{
            "request_id": r.id, "req_no": r.req_no, "target": r.target_change_ref,
            "delivery_kind": r.delivery_kind, "state": r.state,
            "requested_changes": list(r.requested_changes),
            "baseline_seq": r.baseline_seq, "work_plan": r.work_plan,
            "missing_dependencies": r.missing_dependencies, "conflicts": r.conflicts,
            "baseline_issues": r.baseline_issues, "decision_note": r.decision_note,
            "duplicate_of_id": r.duplicate_of_id,
        } for r in requests],
        "builds": build_views,
        "installations": [{
            "install_id": i.id, "install_no": i.install_no, "build_id": i.build_id,
            "build_no": db.get(m.MaintenanceBuild, i.build_id).build_no,
            "customer": i.target_customer, "version": i.target_version,
            "state": i.state, "matched": i.matched, "requested_at": i.requested_at,
            "receipt_at": i.receipt_at, "delay_minutes": i.delay_minutes, "note": i.note,
        } for i in installs],
        "defect_status": {
            "defect_id": defect_id,
            "fixed": len(fixed_installs) > 0,
            "matched_installations": [i.install_no for i in fixed_installs],
            "explanation": (
                f"维护线 {line.key} 已有真实匹配安装" if fixed_installs else
                (f"维护线已放弃：{line.abandon_reason}" if line.state == "abandoned"
                 else "该维护线尚无真实装入的匹配维护构建，旧版报告仍在等待")),
        },
    }
