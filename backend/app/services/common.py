"""服务层公共辅助。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import clock
from .. import models as m


def log(db: Session, category: str, message: str, actor_id: int | None = None,
        payload: dict | None = None) -> m.EventLog:
    evt = m.EventLog(ts=clock.now(), actor_id=actor_id, category=category,
                     message=message, payload=payload or {})
    db.add(evt)
    return evt


def next_no(db: Session, model, column, prefix: str) -> str:
    """生成 B-n / CHG-n 等单号（取当前最大值 +1）。"""
    rows = db.execute(select(getattr(model, column))).scalars().all()
    n = 0
    for value in rows:
        try:
            n = max(n, int(str(value).split("-", 1)[1]))
        except (IndexError, ValueError):
            continue
    return f"{prefix}-{n + 1}"


def current_support_revision(db: Session, product_id: int) -> m.SupportConfigRevision:
    rev = (db.execute(
        select(m.SupportConfigRevision)
        .where(m.SupportConfigRevision.product_id == product_id)
        .order_by(m.SupportConfigRevision.effective_from.desc(),
                  m.SupportConfigRevision.id.desc())
    ).scalars().first())
    if rev is None:
        raise ValueError("产品尚无支持配置修订")
    return rev


def config_map(db: Session, product_id: int) -> dict[str, m.ProductConfig]:
    return {c.key: c for c in db.execute(
        select(m.ProductConfig).where(m.ProductConfig.product_id == product_id)
    ).scalars().all()}


def user_ref(u: m.User | None) -> dict | None:
    if u is None:
        return None
    return {"id": u.id, "name": u.name, "display_name": u.display_name,
            "role": u.role, "customer": u.customer}


def attachment_visible(att: m.Attachment, user: m.User, grants: set[int]) -> bool:
    """附件可见性：同客户，或获授权处理人（内部角色）。"""
    if user.customer and user.customer == att.owner_customer:
        return True
    if not user.customer and att.id in grants:
        return True
    return False
