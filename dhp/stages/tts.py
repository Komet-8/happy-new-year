"""TTS adapters. Each function takes a Job + Config and returns an audio Artifact.

The adapters shell out to upstream tooling rather than importing the heavy
ML frameworks directly — this keeps the orchestrator dependency-light and
lets the GPU work happen in its own Python env.
"""

from __future__ import annotations

import sys
from pathlib import Path

from ..config import Config
from ..job import Artifact, Job
from ._shell import run


def cosyvoice2(job: Job, cfg: Config) -> Artifact:
    cb = cfg.backend("cosyvoice2")
    repo = Path(cb.get("repo", "/opt/CosyVoice"))
    out_wav = job.workdir / "voice.wav"
    text_file = job.workdir / "script.txt"
    text_file.write_text(job.script_text, encoding="utf-8")
    python = cb.get("python", sys.executable)
    run(
        [
            python, "-m", "cosyvoice.cli.infer",
            "--mode", "zero_shot",
            "--text_file", str(text_file),
            "--prompt_wav", cb["voice_prompt"],
            "--prompt_text", cb["voice_text"],
            "--out", str(out_wav),
        ],
        cwd=repo,
    )
    return Artifact(out_wav, "audio", {"backend": "cosyvoice2"})


def indextts2(job: Job, cfg: Config) -> Artifact:
    cb = cfg.backend("indextts2")
    repo = Path(cb.get("repo", "/opt/IndexTTS2"))
    out_wav = job.workdir / "voice.wav"
    python = cb.get("python", sys.executable)
    run(
        [
            python, "-m", "indextts.cli",
            "--speaker", cb.get("speaker", "default"),
            "--text", job.script_text,
            "--out", str(out_wav),
        ],
        cwd=repo,
    )
    return Artifact(out_wav, "audio", {"backend": "indextts2"})


def edge_tts(job: Job, cfg: Config) -> Artifact:
    """Lightweight fallback that needs no GPU — useful for smoke-testing the pipeline."""
    cb = cfg.backend("edge_tts")
    out_wav = job.workdir / "voice.wav"
    run(
        [
            "edge-tts",
            "--voice", cb.get("voice", "zh-CN-XiaoxiaoNeural"),
            "--text", job.script_text,
            "--write-media", str(out_wav),
        ]
    )
    return Artifact(out_wav, "audio", {"backend": "edge_tts"})
