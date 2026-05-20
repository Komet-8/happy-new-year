"""内存任务队列：用单线程后台 worker 串行跑（GPU 同一时间只能跑一个）。

每个任务的生命周期：queued -> running -> done | failed
状态对外暴露给 Web UI 轮询。重启服务后队列丢失（这是单机工具，可接受）。
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("dhp.jobs")


@dataclass
class LogLine:
    ts: float
    stage: str
    text: str


@dataclass
class JobRecord:
    id: str
    script: str
    avatar_id: str | None
    voice_id: str | None
    background_id: str | None
    bgm_id: str | None
    encrypt: bool
    resolution: str = "1080x1920"
    status: str = "queued"   # queued | running | done | failed
    progress: float = 0.0
    stage: str = ""          # 当前阶段名
    output: str | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    # 实时状态消息流：每条带时间戳和当时阶段
    messages: list[LogLine] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d


# 流水线阶段进度权重，加起来 = 1.0
_STAGE_WEIGHTS: list[tuple[str, float]] = [
    ("tts", 0.25),
    ("align", 0.10),
    ("lipsync", 0.50),
    ("compose", 0.15),
]


class JobStore:
    def __init__(self, runner: Callable[[JobRecord], None]) -> None:
        self._runner = runner
        self._jobs: dict[str, JobRecord] = {}
        self._queue: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        self._worker = threading.Thread(target=self._loop, daemon=True)
        self._worker.start()

    def submit(self, **kwargs: Any) -> JobRecord:
        jid = uuid.uuid4().hex[:10]
        rec = JobRecord(id=jid, **kwargs)
        with self._lock:
            self._jobs[jid] = rec
        self._queue.put(jid)
        return rec

    def get(self, jid: str) -> JobRecord | None:
        with self._lock:
            return self._jobs.get(jid)

    def list(self) -> list[JobRecord]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda r: r.created_at, reverse=True)

    def update(self, jid: str, **fields: Any) -> None:
        with self._lock:
            rec = self._jobs.get(jid)
            if not rec:
                return
            for k, v in fields.items():
                setattr(rec, k, v)

    def set_stage(self, jid: str, stage_name: str) -> None:
        """切换到某个阶段，进度推进到该阶段起点。"""
        acc = 0.0
        for name, w in _STAGE_WEIGHTS:
            if name == stage_name:
                break
            acc += w
        self.update(jid, stage=stage_name, progress=round(acc, 3))

    def log(self, jid: str, text: str, *, stage: str | None = None) -> None:
        """记一条状态消息（前端实时滚动展示）。"""
        with self._lock:
            rec = self._jobs.get(jid)
            if not rec:
                return
            rec.messages.append(LogLine(ts=time.time(), stage=stage or rec.stage, text=text))
            # 保留最近 200 条，避免长任务内存爆
            if len(rec.messages) > 200:
                rec.messages = rec.messages[-200:]
        log.info("[%s/%s] %s", jid, stage or rec.stage, text)

    def _loop(self) -> None:
        while True:
            jid = self._queue.get()
            rec = self.get(jid)
            if not rec:
                continue
            self.update(jid, status="running", started_at=time.time())
            try:
                self._runner(rec)
                self.update(
                    jid, status="done", progress=1.0,
                    finished_at=time.time(), stage="",
                )
            except Exception as e:
                log.exception("job %s failed", jid)
                self.update(
                    jid, status="failed", error=str(e),
                    finished_at=time.time(),
                )
