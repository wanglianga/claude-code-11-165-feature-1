"""只读序列化：把 ORM 事实转成 API 视图；派生状态来自当前有效证据。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .services.common import user_ref
from .services.builds import build_qa_summary
from .services.release import coverage_for_support


def product_brief(db: Session, p: m.Product) -> dict:
    configs = db.execute(select(m.ProductConfig).where(
        m.ProductConfig.product_id == p.id).order_by(m.ProductConfig.id)).scalars().all()
    rev = db.execute(select(m.SupportConfigRevision).where(
        m.SupportConfigRevision.product_id == p.id).order_by(
        m.SupportConfigRevision.effective_from.desc(),
        m.SupportConfigRevision.id.desc())).scalars().first()
    return {
        "id": p.id, "name": p.name, "current_version": p.current_version,
        "configs": [{"key": c.key, "name": c.name, "description": c.description}
                    for c in configs],
        "current_support_configs": rev.config_keys if rev else [],
        "support_revision_id": rev.id if rev else None,
        "support_effective_from": rev.effective_from if rev else None,
    }


def defect_detail(db: Session, d: m.Defect) -> dict:
    reporter = db.get(m.User, d.reporter_id)
    product = db.get(m.Product, d.product_id)
    repro = db.execute(select(m.ReproAttempt).where(
        m.ReproAttempt.defect_id == d.id).order_by(m.ReproAttempt.id)).scalars().all()
    return {
        "id": d.id, "key": d.key, "title": d.title,
        "product_id": d.product_id, "product_name": product.name,
        "affected_versions": list(d.affected_versions),
        "status": d.status, "created_at": d.created_at,
        "closed_at": d.closed_at, "close_note": d.close_note,
        "config": d.config, "repro_steps": d.repro_steps,
        "expected_result": d.expected_result, "actual_result": d.actual_result,
        "reporter": user_ref(reporter),
        "repro_attempts": [
            {"id": a.id, "verdict": a.verdict, "note": a.note,
             "created_at": a.created_at, "triager": user_ref(db.get(m.User, a.triager_id))}
            for a in repro
        ],
        "coverage": coverage_for_support(db, d),
    }


def message_dict(db: Session, x: m.Message) -> dict:
    return {"id": x.id, "kind": x.kind, "body": x.body,
            "created_at": x.created_at, "author": user_ref(db.get(m.User, x.author_id))}


def attachment_dict(a: m.Attachment, visible: bool = True) -> dict:
    return {"id": a.id, "filename": a.filename,
            "owner_customer": a.owner_customer, "created_at": a.created_at,
            "content": a.content if visible else None,
            "note": None if visible else "跨客户附件：未获授权，内容不可见"}


def change_dict(db: Session, c: m.Change) -> dict:
    return {"id": c.id, "change_no": c.change_no, "defect_id": c.defect_id,
            "description": c.description, "created_at": c.created_at,
            "developer": user_ref(db.get(m.User, c.developer_id))}


def build_dict(db: Session, b: m.Build) -> dict:
    change = db.get(m.Change, b.change_id)
    summary = build_qa_summary(db, b)
    return {
        "id": b.id, "build_no": b.build_no, "change_id": b.change_id,
        "change_no": change.change_no, "defect_id": b.defect_id,
        "developer": user_ref(db.get(m.User, b.developer_id)),
        "required_configs": list(b.required_configs),
        "config_summary": b.config_summary, "code_edition": b.code_edition,
        "created_at": b.created_at,
        "candidate_state": b.candidate_state, "candidate_note": b.candidate_note,
        "approved_at": b.approved_at,
        "qa_summary": summary,
    }


def test_case_dict(t: m.TestCase) -> dict:
    return {"id": t.id, "defect_id": t.defect_id, "title": t.title,
            "config_key": t.config_key, "test_input": t.test_input,
            "expected_output": t.expected_output, "steps": t.steps,
            "version": t.version, "archived": t.archived,
            "edited_from_id": t.edited_from_id, "edit_reason": t.edit_reason,
            "created_at": t.created_at}


def slot_dict(db: Session, s: m.EnvironmentSlot) -> dict:
    run = db.get(m.EnvironmentRun, s.run_id) if s.run_id else None
    return {"id": s.id, "name": s.name, "state": s.state,
            "data_domain": s.data_domain, "occupied_since": s.occupied_since,
            "run_no": run.run_no if run else None}


def run_dict(db: Session, r: m.EnvironmentRun) -> dict:
    build = db.get(m.Build, r.build_id)
    slot = db.get(m.EnvironmentSlot, r.slot_id) if r.slot_id else None
    return {
        "id": r.id, "run_no": r.run_no, "build_id": r.build_id,
        "build_no": build.build_no, "state": r.state,
        "slot": slot.name if slot else None, "data_domain": r.data_domain,
        "created_at": r.created_at, "started_at": r.started_at,
        "finished_at": r.finished_at, "queued_note": r.queued_note,
        "delay_minutes": r.delay_minutes,
        "contamination_config": r.contamination_config,
        "timeout_config": r.timeout_config,
        "live_records": r.live_records,
        "config_results": [
            {
                "id": x.id, "config_key": x.config_key, "seq": x.seq,
                "state": x.state, "phase_entered_at": x.phase_entered_at,
                "install_clear_minutes": x.install_clear_minutes,
                "test_minutes": x.test_minutes,
                "records": x.records, "actual_output": x.actual_output,
                "failure_reason": x.failure_reason,
                "isolation_check": x.isolation_check,
                "resolved_note": x.resolved_note,
            } for x in sorted(r.config_results, key=lambda z: z.seq)
        ],
    }


def installation_dict(db: Session, i: m.Installation) -> dict:
    build = db.get(m.Build, i.build_id)
    return {"id": i.id, "install_no": i.install_no, "build_id": i.build_id,
            "build_no": build.build_no, "target_customer": i.target_customer,
            "target_version": i.target_version, "requested_config": i.requested_config,
            "returned_build_no": i.returned_build_no,
            "returned_config": i.returned_config, "state": i.state,
            "matched": i.matched, "note": i.note, "created_at": i.created_at}


def event_dict(db: Session, e: m.EventLog) -> dict:
    return {"id": e.id, "ts": e.ts, "category": e.category, "message": e.message,
            "payload": e.payload, "actor": user_ref(db.get(m.User, e.actor_id))
            if e.actor_id else None}


# --- 维护分支 ----------------------------------------------------------------

def line_brief(db: Session, line: m.MaintenanceLine) -> dict:
    product = db.get(m.Product, line.product_id)
    owner = db.get(m.User, line.owner_id)
    return {
        "id": line.id, "key": line.key, "name": line.name,
        "product_id": line.product_id, "product_name": product.name if product else None,
        "version": line.version, "state": line.state,
        "baseline_seq": line.baseline_seq,
        "abandon_reason": line.abandon_reason, "abandoned_at": line.abandoned_at,
        "owner": user_ref(owner), "created_at": line.created_at,
    }


def backport_request_dict(db: Session, r: m.BackportRequest) -> dict:
    line = db.get(m.MaintenanceLine, r.line_id)
    return {
        "id": r.id, "req_no": r.req_no, "line_id": r.line_id, "line_key": line.key,
        "defect_id": r.defect_id, "developer": user_ref(db.get(m.User, r.developer_id)),
        "target_change_ref": r.target_change_ref, "delivery_kind": r.delivery_kind,
        "requested_changes": list(r.requested_changes), "group_id": r.group_id,
        "baseline_seq": r.baseline_seq, "state": r.state,
        "missing_dependencies": r.missing_dependencies, "conflicts": r.conflicts,
        "baseline_issues": r.baseline_issues, "work_plan": r.work_plan,
        "decision_note": r.decision_note, "duplicate_of_id": r.duplicate_of_id,
        "created_at": r.created_at, "decided_at": r.decided_at,
    }


def maintenance_build_dict(db: Session, b: m.MaintenanceBuild) -> dict:
    line = db.get(m.MaintenanceLine, b.line_id)
    runs = db.execute(select(m.MaintenanceQaRun).where(
        m.MaintenanceQaRun.build_id == b.id)).scalars().all()
    return {
        "id": b.id, "build_no": b.build_no, "line_id": b.line_id, "line_key": line.key,
        "request_id": b.request_id, "defect_id": b.defect_id,
        "developer": user_ref(db.get(m.User, b.developer_id)),
        "delivery_kind": b.delivery_kind, "changes": list(b.changes),
        "adaptation_nos": dict(b.adaptation_nos), "baseline_seq": b.baseline_seq,
        "code_edition": b.code_edition, "manifest": b.manifest,
        "candidate_state": b.candidate_state, "faults": list(b.faults or []),
        "created_at": b.created_at,
        "qa_runs": [maintenance_qa_run_dict(db, r) for r in runs],
    }


def maintenance_qa_run_dict(db: Session, r: m.MaintenanceQaRun) -> dict:
    build = db.get(m.MaintenanceBuild, r.build_id)
    return {
        "id": r.id, "run_no": r.run_no, "build_id": r.build_id,
        "build_no": build.build_no, "line_id": r.line_id,
        "qa": user_ref(db.get(m.User, r.qa_user_id)), "state": r.state,
        "created_at": r.created_at, "started_at": r.started_at,
        "finished_at": r.finished_at, "total_minutes": r.total_minutes, "note": r.note,
        "items": [
            {"id": i.id, "seq": i.seq, "kind": i.kind, "title": i.title,
             "detail": i.detail, "minutes": i.minutes, "state": i.state,
             "phase_entered_at": i.phase_entered_at, "result_note": i.result_note}
            for i in sorted(r.items, key=lambda x: x.seq)
        ],
    }


def maintenance_installation_dict(db: Session, i: m.MaintenanceInstallation) -> dict:
    build = db.get(m.MaintenanceBuild, i.build_id)
    return {
        "id": i.id, "install_no": i.install_no, "build_id": i.build_id,
        "build_no": build.build_no, "line_id": i.line_id,
        "line_key": db.get(m.MaintenanceLine, i.line_id).key,
        "target_customer": i.target_customer, "target_version": i.target_version,
        "state": i.state, "returned_build_no": i.returned_build_no,
        "matched": i.matched, "requested_at": i.requested_at,
        "receipt_at": i.receipt_at, "delay_minutes": i.delay_minutes, "note": i.note,
    }
