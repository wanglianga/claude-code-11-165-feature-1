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
            m.User(name="mara", display_name="维护负责人 Mara", role="maintainer", customer=None),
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

        _seed_maintenance(db, users, product)

        db.commit()
    finally:
        db.close()


def _seed_maintenance(db, users: list, product) -> None:
    """维护分支演示基线：两条维护线 + 模拟仓库 P/F/Q/R + 接口/适配/补丁组记录。"""
    mara = next(u for u in users if u.name == "mara")

    # 两条维护线（旧版本支持流），均有自己的不可变基线 seq=1
    line_23 = m.MaintenanceLine(
        key="L-2.3", name="2.3.x 维护线", product_id=product.id, version="2.3.0",
        owner_id=mara.id, state="active", baseline_seq=1, created_at=0)
    line_22 = m.MaintenanceLine(
        key="L-2.2", name="2.2.x 维护线", product_id=product.id, version="2.2.0",
        owner_id=mara.id, state="active", baseline_seq=1, created_at=0)
    db.add_all([line_23, line_22])
    db.flush()

    db.add_all([
        m.MaintenanceBaseline(
            line_id=line_23.id, seq=1,
            component_summary={"core": "2.3.0-core.9", "renderer": "1.7.0"},
            included_changes=[], effective_from=0, reason="2.3.x 初始不可变基线"),
        m.MaintenanceBaseline(
            line_id=line_22.id, seq=1,
            component_summary={"core": "2.2.0-core.5", "renderer": "1.6.4"},
            included_changes=[], effective_from=0, reason="2.2.x 初始不可变基线"),
    ])

    # 本地模拟仓库改动目录：F 必需 P；完整组 P/F/Q/R；Q/R 为其他界面改进
    repo = [
        m.RepoChange(change_ref="P", title="渲染器前置加固（F 的必需前置）",
                     kind="prerequisite", requires=[], conflicts_with=[], created_at=1),
        m.RepoChange(change_ref="F", title="导出报表移动端崩溃修复（本缺陷修复）",
                     kind="defect-fix", requires=["P"], conflicts_with=[], created_at=2),
        m.RepoChange(change_ref="Q", title="导出界面改版（其他界面改进）",
                     kind="ui-improvement", requires=[],
                     conflicts_with=["iface-legacy-export"], created_at=3),
        m.RepoChange(change_ref="R", title="报表列表筛选增强（其他界面改进）",
                     kind="ui-improvement", requires=[], conflicts_with=[], created_at=4),
    ]
    db.add_all(repo)

    # 负责人声明各线支持的接口及允许变更
    db.add_all([
        m.LineInterface(line_id=line_23.id, iface_ref="iface-export",
                        name="2.3 导出接口", allowed_changes=["P", "F", "Q", "R"]),
        m.LineInterface(line_id=line_23.id, iface_ref="iface-report",
                        name="2.3 报表查询接口", allowed_changes=["P", "F", "R"]),
        m.LineInterface(line_id=line_22.id, iface_ref="iface-export",
                        name="2.2 导出接口", allowed_changes=["P", "F", "R"]),
        # 2.2 仍保留旧导出接口；Q 与该接口互斥 → 完整组在 2.2 不适用
        m.LineInterface(line_id=line_22.id, iface_ref="iface-legacy-export",
                        name="2.2 旧版导出接口（冻结）", allowed_changes=["P", "F"]),
    ])

    # 同一改动在两条线有不同的维护适配号（演示“同一 F 不同维护适配号”）
    db.add_all([
        m.ChangeCompatibility(line_id=line_23.id, change_ref="P",
                              adaptation_no="2.3-P1", state="compatible",
                              note="前置加固在 2.3 直接适配"),
        m.ChangeCompatibility(line_id=line_23.id, change_ref="F",
                              adaptation_no="2.3-F1", state="compatible",
                              note="本缺陷修复在 2.3 的适配号"),
        m.ChangeCompatibility(line_id=line_23.id, change_ref="Q",
                              adaptation_no="2.3-Q1", state="compatible", note=""),
        m.ChangeCompatibility(line_id=line_23.id, change_ref="R",
                              adaptation_no="2.3-R1", state="compatible", note=""),
        m.ChangeCompatibility(line_id=line_22.id, change_ref="P",
                              adaptation_no="2.2-P3", state="compatible",
                              note="旧渲染器需要额外垫片，适配号不同"),
        m.ChangeCompatibility(line_id=line_22.id, change_ref="F",
                              adaptation_no="2.2-F7", state="compatible",
                              note="同一 F 在 2.2 的适配号与 2.3 不同"),
        m.ChangeCompatibility(line_id=line_22.id, change_ref="R",
                              adaptation_no="2.2-R2", state="compatible", note=""),
    ])

    # 完整补丁组与“兼容环境已验证”的组记录（2.3 有效；2.2 因 Q 冲突不建记录）
    group = m.PatchGroup(group_ref="G-PFQR", name="导出修复完整补丁组",
                         members=["P", "F", "Q", "R"], created_at=5)
    db.add(group)
    db.flush()
    db.add(m.PatchGroupRecord(
        group_id=group.id, line_id=line_23.id, state="valid",
        evidence_note="已在 2.3 兼容环境整组验证：保 P/F/Q/R 组内关系，可免组合取证",
        created_at=6))


if __name__ == "__main__":
    seed()
    print("seed done")
