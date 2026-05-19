from __future__ import annotations

import logging
import random
from pathlib import Path

from .config import Config
from .crypto import ScryptParams, seal_inplace
from .job import Artifact, Job, Variation
from .stages import (
    ALIGN_REGISTRY,
    COMPOSE_REGISTRY,
    LIPSYNC_REGISTRY,
    TTS_REGISTRY,
    resolve,
)

log = logging.getLogger("dhp.pipeline")


def _pick(pool: list[str]) -> str | None:
    return random.choice(pool) if pool else None


def _variation_for(cfg: Config) -> Variation:
    """Pick avatar/background/opening/BGM so each output is structurally distinct."""
    b = cfg.batch
    return Variation(
        avatar=_pick(b.avatars),
        background=_pick(b.backgrounds),
        opening=_pick(b.openings),
        bgm=_pick(b.bgm),
    )


def _apply_opening(job: Job) -> None:
    if job.variation.opening and not job.script_text.startswith(job.variation.opening):
        job.script_text = f"{job.variation.opening}{job.script_text}"


def run_job(script_path: str | Path, out_dir: str | Path, cfg: Config) -> Job:
    job = Job.new(script_path, out_dir)
    job.variation = _variation_for(cfg)
    _apply_opening(job)
    log.info("[%s] start variation=%s", job.id, job.variation.fingerprint())

    tts = resolve(TTS_REGISTRY, cfg.pipeline.tts)
    align = resolve(ALIGN_REGISTRY, cfg.pipeline.align)
    lipsync = resolve(LIPSYNC_REGISTRY, cfg.pipeline.lipsync)
    compose = resolve(COMPOSE_REGISTRY, cfg.pipeline.compose)

    job.stash("audio", tts(job, cfg))
    log.info("[%s] tts ok -> %s", job.id, job.artifacts["audio"].path.name)

    job.stash("subtitles", align(job, cfg))
    log.info("[%s] align ok -> %s", job.id, job.artifacts["subtitles"].path.name)

    job.stash("video", lipsync(job, cfg))
    log.info("[%s] lipsync ok -> %s", job.id, job.artifacts["video"].path.name)

    final = compose(job, cfg)
    job.stash("final", final)
    log.info("[%s] compose ok -> %s", job.id, final.path.name)

    if cfg.encryption.enabled:
        params = ScryptParams(cfg.encryption.n, cfg.encryption.r, cfg.encryption.p)
        sealed = seal_inplace(final.path, cfg.encryption.passphrase, params)
        job.artifacts["final"] = Artifact(sealed, "final", {**final.meta, "encrypted": True})
        log.info("[%s] sealed -> %s", job.id, sealed.name)

    job.write_manifest()
    return job
