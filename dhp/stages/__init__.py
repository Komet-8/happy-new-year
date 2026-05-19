from __future__ import annotations

from typing import Callable

from ..job import Artifact, Job
from ..config import Config

StageFn = Callable[[Job, Config], Artifact]


def _load(module: str, attr: str) -> StageFn:
    from importlib import import_module

    return getattr(import_module(module), attr)


TTS_REGISTRY: dict[str, str] = {
    "cosyvoice2": "dhp.stages.tts:cosyvoice2",
    "indextts2":  "dhp.stages.tts:indextts2",
    "edge_tts":   "dhp.stages.tts:edge_tts",
}

ALIGN_REGISTRY: dict[str, str] = {
    "whisperx": "dhp.stages.align:whisperx",
    "aeneas":   "dhp.stages.align:aeneas",
}

LIPSYNC_REGISTRY: dict[str, str] = {
    "musetalk":  "dhp.stages.lipsync:musetalk",
    "sadtalker": "dhp.stages.lipsync:sadtalker",
    "heygem":    "dhp.stages.lipsync:heygem",
}

COMPOSE_REGISTRY: dict[str, str] = {
    "ffmpeg": "dhp.stages.compose:ffmpeg",
}


def resolve(registry: dict[str, str], name: str) -> StageFn:
    try:
        spec = registry[name]
    except KeyError as exc:
        raise ValueError(f"unknown backend '{name}'. options: {sorted(registry)}") from exc
    mod, attr = spec.split(":")
    return _load(mod, attr)
