"""SQLite 引擎、会话与模拟时钟。

平台使用一个**模拟时钟**驱动环境执行：安装/清场与测试都按模拟分钟计时，
这样 6 分钟、18 分钟一类的时间约束可以在演示中被压缩到秒级，同时仍然
如实记录“开始时间/结束时间/等待时长”。模拟时钟只能向前推进（tick），
由后台调度循环按固定节拍推进，保证所有事实的时间顺序可解释、可回放。
"""
from __future__ import annotations

import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase

DB_PATH = os.environ.get("APP_DB_PATH", "/workspace/165/data/app.db")
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

engine = create_engine(
    f"sqlite:///{DB_PATH}",
    connect_args={"check_same_thread": False},
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 模拟时钟（进程内单例）。单位：模拟分钟，初始为 0。
# 节拍由 worker 推进；TICK_SECONDS 是每个模拟分钟对应的真实秒数。
# ---------------------------------------------------------------------------
TICK_SECONDS = float(os.environ.get("APP_TICK_SECONDS", "1"))


class SimClock:
    def __init__(self) -> None:
        self._now = 0

    def now(self) -> int:
        return self._now

    def tick(self) -> int:
        self._now += 1
        return self._now

    def reset(self) -> None:
        self._now = 0


clock = SimClock()
