from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class EncryptionCfg(BaseModel):
    enabled: bool = False
    passphrase: str = ""
    n: int = 16384
    r: int = 8
    p: int = 1


class PipelineCfg(BaseModel):
    tts: str = "cosyvoice2"
    align: str = "whisperx"
    lipsync: str = "musetalk"
    compose: str = "ffmpeg"


class RenderCfg(BaseModel):
    fps: int = 30
    resolution: str = "1080x1920"
    subtitle_font: str = "Source Han Sans SC Bold"
    subtitle_size: int = 64
    subtitle_outline: int = 4
    endcard_seconds: int = 3


class BatchCfg(BaseModel):
    workers: int = 2
    avatars: list[str] = Field(default_factory=list)
    backgrounds: list[str] = Field(default_factory=list)
    openings: list[str] = Field(default_factory=list)
    bgm: list[str] = Field(default_factory=list)


class PathsCfg(BaseModel):
    library: str = "assets"
    output: str = "out"


class Config(BaseModel):
    pipeline: PipelineCfg = Field(default_factory=PipelineCfg)
    encryption: EncryptionCfg = Field(default_factory=EncryptionCfg)
    render: RenderCfg = Field(default_factory=RenderCfg)
    batch: BatchCfg = Field(default_factory=BatchCfg)
    paths: PathsCfg = Field(default_factory=PathsCfg)
    backends: dict[str, dict[str, Any]] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        if path is None:
            for cand in ("dhp.toml", "dhp.example.toml"):
                if Path(cand).exists():
                    path = cand
                    break
        if path is None:
            return cls()
        with open(path, "rb") as fh:
            raw = tomllib.load(fh)
        # passphrase env override wins
        env_pw = os.environ.get("DHP_PASSPHRASE")
        if env_pw:
            raw.setdefault("encryption", {})["passphrase"] = env_pw
        return cls.model_validate(raw)

    def backend(self, name: str) -> dict[str, Any]:
        return self.backends.get(name, {})
