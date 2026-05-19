from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Iterable

from .config import Config
from .job import Job
from .pipeline import run_job

log = logging.getLogger("dhp.batch")


def _scripts(src: Path) -> Iterable[Path]:
    if src.is_file():
        yield src
        return
    for p in sorted(src.iterdir()):
        if p.suffix.lower() in {".txt", ".md"} and p.is_file():
            yield p


def run_batch(src: str | Path, out_dir: str | Path, cfg: Config) -> list[Job]:
    src = Path(src)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    jobs: list[Job] = []
    fps_seen: set[str] = set()

    with ThreadPoolExecutor(max_workers=max(1, cfg.batch.workers)) as ex:
        futs = {ex.submit(run_job, s, out_dir, cfg): s for s in _scripts(src)}
        for fut in as_completed(futs):
            script = futs[fut]
            try:
                job = fut.result()
            except Exception:
                log.exception("script failed: %s", script)
                continue
            fp = job.variation.fingerprint()
            if fp in fps_seen:
                log.warning(
                    "[%s] duplicate variation fingerprint %s — consider widening "
                    "the avatar/opening/bgm pools to avoid platform dedup flags",
                    job.id, fp,
                )
            fps_seen.add(fp)
            jobs.append(job)
    return jobs
