"""缺陷报告、复现分诊、讨论、附件授权。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import clock
from .. import models as m
from .common import log, next_no, attachment_visible


def create_defect(db: Session, user: m.User, data) -> m.Defect:
    if user.role != "reporter":
        raise PermissionError("只有报告人可以提交缺陷报告")
    defect = m.Defect(
        key=next_no(db, m.Defect, "key", "DEF"),
        product_id=data.product_id,
        title=data.title,
        affected_versions=list(data.affected_versions),
        reporter_id=user.id,
        config=data.config,
        repro_steps=data.repro_steps,
        expected_result=data.expected_result,
        actual_result=data.actual_result,
        status="OPEN",
        created_at=clock.now(),
    )
    db.add(defect)
    db.flush()
    log(db, "defect", f"{defect.key} 由 {user.name} 创建（受影响版本 {data.affected_versions}）",
        user.id, {"defect_id": defect.id})
    db.commit()
    return defect


def add_repro(db: Session, user: m.User, defect: m.Defect, verdict: str, note: str) -> m.ReproAttempt:
    if user.role not in ("qa", "developer"):
        raise PermissionError("仅 QA/开发可做复现分诊")
    if verdict not in ("reproduced", "failed_pending_info"):
        raise ValueError("verdict 必须是 reproduced 或 failed_pending_info")
    attempt = m.ReproAttempt(defect_id=defect.id, triager_id=user.id,
                             verdict=verdict, note=note, created_at=clock.now())
    db.add(attempt)
    if verdict == "reproduced":
        # 复现成功进入待修复；不误判为误报
        if defect.status in ("OPEN", "NEED_INFO"):
            defect.status = "REPRODUCED"
        log(db, "repro", f"{defect.key} 复现成功，进入修复流程", user.id, {"defect_id": defect.id})
    else:
        # 复现失败 → 待补资料，绝不当作误报关闭
        defect.status = "NEED_INFO"
        log(db, "repro", f"{defect.key} 复现失败，标记待补资料（不按误报关闭）",
            user.id, {"defect_id": defect.id})
    db.commit()
    return attempt


def add_message(db: Session, user: m.User, defect: m.Defect, kind: str, body: str) -> m.Message:
    if kind not in ("internal", "public"):
        raise ValueError("kind 必须是 internal 或 public")
    if kind == "public" and user.role not in ("support", "qa", "release"):
        raise PermissionError("对报告人的公开回复只能由客服/QA/发布员发出")
    if kind == "internal" and user.customer is not None:
        raise PermissionError("内部技术讨论仅限内部角色")
    msg = m.Message(defect_id=defect.id, author_id=user.id, kind=kind,
                    body=body, created_at=clock.now())
    db.add(msg)
    log(db, "message", f"{defect.key} 新增{'公开回复' if kind == 'public' else '内部讨论'}",
        user.id, {"defect_id": defect.id, "kind": kind})
    db.commit()
    return msg


def add_attachment(db: Session, user: m.User, defect: m.Defect, data) -> m.Attachment:
    att = m.Attachment(
        defect_id=defect.id, filename=data.filename, content=data.content,
        owner_customer=data.owner_customer, uploaded_by=user.id, created_at=clock.now(),
    )
    db.add(att)
    db.flush()
    log(db, "attachment", f"{defect.key} 上传跨客户附件 {att.filename}（归属 {data.owner_customer}）",
        user.id, {"attachment_id": att.id})
    db.commit()
    return att


def grant_attachment(db: Session, user: m.User, attachment: m.Attachment,
                     target: m.User) -> m.AttachmentGrant:
    if user.role not in ("qa", "release", "support"):
        raise PermissionError("仅 QA/发布/客服可授予跨客户附件访问权")
    if target.customer is not None:
        raise PermissionError("授权对象必须是内部处理人")
    exists = db.execute(select(m.AttachmentGrant).where(
        m.AttachmentGrant.attachment_id == attachment.id,
        m.AttachmentGrant.user_id == target.id)).scalar_one_or_none()
    if exists:
        return exists
    grant = m.AttachmentGrant(attachment_id=attachment.id, user_id=target.id,
                              granted_by=user.id, created_at=clock.now())
    db.add(grant)
    log(db, "attachment", f"附件 {attachment.filename} 授权给 {target.name}",
        user.id, {"attachment_id": attachment.id, "user_id": target.id})
    db.commit()
    return grant


def list_attachments(db: Session, user: m.User, defect_id: int) -> list[m.Attachment]:
    atts = db.execute(select(m.Attachment).where(
        m.Attachment.defect_id == defect_id)).scalars().all()
    grant_ids = {g.attachment_id for g in db.execute(
        select(m.AttachmentGrant).where(m.AttachmentGrant.user_id == user.id)).scalars().all()}
    return [a for a in atts if attachment_visible(a, user, grant_ids)]


def list_messages(db: Session, user: m.User, defect_id: int) -> list[m.Message]:
    msgs = db.execute(select(m.Message).where(
        m.Message.defect_id == defect_id).order_by(m.Message.id)).scalars().all()
    if user.customer is not None:
        # 报告人只见公开回复，内部技术讨论对其隐藏
        return [x for x in msgs if x.kind == "public"]
    return list(msgs)
