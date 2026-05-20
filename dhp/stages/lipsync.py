"""Lip-sync video adapters.

All adapters expect an audio artifact already in `job.artifacts["audio"]`
and produce a silent-or-mixed mp4. The compose stage handles subtitles and
the end card.
"""

from __future__ import annotations

import sys
from pathlib import Path

from ..config import Config
from ..job import Artifact, Job
from ._shell import run


def _avatar_for(job: Job, cfg: Config, default: str) -> str:
    return job.variation.avatar or default


def musetalk(job: Job, cfg: Config) -> Artifact:
    cb = cfg.backend("musetalk")
    repo = Path(cb.get("repo", "/opt/MuseTalk"))
    avatar = _avatar_for(job, cfg, cb.get("avatar_image", "avatars/default.png"))
    audio = job.artifacts["audio"].path
    out_mp4 = job.workdir / "lipsync.mp4"
    # MuseTalk 通常装在独立 venv（依赖 mmpose / mmdet），通过 python 字段指定
    python = cb.get("python", sys.executable)
    run(
        [
            python, "-m", "scripts.inference",
            "--video_path", avatar,
            "--audio_path", str(audio),
            "--bbox_shift", str(cb.get("bbox_shift", 0)),
            "--result_dir", str(job.workdir),
            "--output_name", out_mp4.name,
        ],
        cwd=repo,
    )
    return Artifact(out_mp4, "video", {"backend": "musetalk", "avatar": avatar})


def sadtalker(job: Job, cfg: Config) -> Artifact:
    cb = cfg.backend("sadtalker")
    repo = Path(cb.get("repo", "/opt/SadTalker"))
    avatar = _avatar_for(job, cfg, cb.get("avatar_image", "avatars/default.png"))
    audio = job.artifacts["audio"].path
    python = cb.get("python", sys.executable)
    run(
        [
            python, "inference.py",
            "--source_image", avatar,
            "--driven_audio", str(audio),
            "--result_dir", str(job.workdir),
        ],
        cwd=repo,
    )
    out_mp4 = next(job.workdir.glob("*.mp4"))
    return Artifact(out_mp4, "video", {"backend": "sadtalker", "avatar": avatar})


def heygem(job: Job, cfg: Config) -> Artifact:
    cb = cfg.backend("heygem")
    cli = cb.get("cli", "/opt/HeyGem/heygem-cli")
    audio = job.artifacts["audio"].path
    out_mp4 = job.workdir / "lipsync.mp4"
    run(
        [
            cli, "render",
            "--avatar", _avatar_for(job, cfg, cb.get("avatar", "default")),
            "--audio", str(audio),
            "--out", str(out_mp4),
            "--offline",
        ]
    )
    return Artifact(out_mp4, "video", {"backend": "heygem"})
