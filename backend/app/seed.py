"""基础种子数据：多角色账号、样例产品与三个支持配置。

仅在库为空时写入；演示场景（迟回、双开发构建等）由 scripts/demo.py 另建。
"""
from __future__ import annotations

from .db import Base, engine, SessionLocal, clock
from . import models as m


def seed() -> None:
    Base.metadata.create_all(engine)
    db = SessionLocal()
    try:
        if db.query(m.User).count() > 0:
            return

        users = [
            m.User(name="alice", display_name="报告人 Alice（Acme 客户）", role="reporter", customer="Acme"),
            m.User(name="bob", display_name="报告人 Bob（Globex 客户）", role="reporter", customer="Globex"),
            m.User(name="devlin", display_name="开发者 Devlin", role="developer", customer=None),
            m.User(name="devra", display_name="开发者 Devra", role="developer", customer=None),
            m.User(name="quinn", display_name="QA Quinn", role="qa", customer=None),
            m.User(name="rita", display_name="发布员 Rita", role="release", customer=None),
            m.User(name="sam", display_name="客服 Sam", role="support", customer=None),
        ]
        db.add_all(users)
        db.flush()

        product = m.Product(name="Aurora 报表平台", current_version="2.4.0")
        db.add(product)
        db.flush()

        configs = [
            m.ProductConfig(product_id=product.id, key="web-chrome",
                            name="Chrome / Windows 11",
                            description="桌面浏览器：Chrome 最新稳定版 + Windows 11"),
            m.ProductConfig(product_id=product.id, key="web-safari",
                            name="Safari / macOS 15",
                            description="桌面浏览器：Safari 18 + macOS 15 Sequoia"),
            m.ProductConfig(product_id=product.id, key="mobile-ios",
                            name="移动端 iOS Safari",
                            description="移动设备：iPhone 15 / iOS 18 Safari"),
        ]
        db.add_all(configs)
        db.flush()

        db.add(m.SupportConfigRevision(
            product_id=product.id, effective_from=0,
            config_keys=["web-chrome", "web-safari", "mobile-ios"],
            reason="初始支持配置集合（三配置必验）",
            changed_by=users[4].id,  # quinn
        ))

        # 三个独立环境槽（均空闲）
        db.add_all([
            m.EnvironmentSlot(name="SLOT-1"),
            m.EnvironmentSlot(name="SLOT-2"),
            m.EnvironmentSlot(name="SLOT-3"),
        ])

        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    seed()
    print("seed done")
