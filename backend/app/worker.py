"""后台节拍 worker：按真实秒推进模拟分钟，并驱动共享串行调度器。"""
from __future__ import annotations

import threading
import time

from .db import SessionLocal, clock, TICK_SECONDS
from .services import runner
from .services import maintenance as svc_maint


class TickWorker(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True, name="sim-tick-worker")
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        while not self._stop.is_set():
            time.sleep(TICK_SECONDS)
            db = SessionLocal()
            try:
                clock.tick()
                runner.schedule(db)
                svc_maint.schedule(db)
            except Exception as exc:  # 节拍异常不致死循环
                db.rollback()
                print(f"[worker] tick error: {exc!r}")
            finally:
                db.close()


_worker: TickWorker | None = None


def start_worker() -> TickWorker:
    global _worker
    if _worker is None or not _worker.is_alive():
        _worker = TickWorker()
        _worker.start()
    return _worker


def stop_worker() -> None:
    if _worker is not None:
        _worker.stop()
        _worker = None
