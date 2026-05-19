from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any


@dataclass
class Artifact:
    """Output of a single pipeline stage."""
    path: Path
    kind: str  # "audio" | "subtitles" | "video" | "final"
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class Variation:
    """The per-job choices the orchestrator made to avoid duplicate detection."""
    avatar: str | None = None
    background: str | None = None
    opening: str | None = None
    bgm: str | None = None

    def fingerprint(self) -> str:
        blob = json.dumps(asdict(self), sort_keys=True, ensure_ascii=False).encode()
        return hashlib.sha1(blob).hexdigest()[:12]


@dataclass
class Job:
    id: str
    script_path: Path
    script_text: str
    workdir: Path
    out_dir: Path
    variation: Variation = field(default_factory=Variation)
    artifacts: dict[str, Artifact] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    @classmethod
    def new(cls, script_path: str | Path, out_dir: str | Path) -> "Job":
        script_path = Path(script_path)
        text = script_path.read_text(encoding="utf-8").strip()
        jid = f"{int(time.time())}-{uuid.uuid4().hex[:6]}"
        out = Path(out_dir) / jid
        wd = out / "work"
        wd.mkdir(parents=True, exist_ok=True)
        return cls(
            id=jid,
            script_path=script_path,
            script_text=text,
            workdir=wd,
            out_dir=out,
        )

    def stash(self, name: str, art: Artifact) -> Artifact:
        self.artifacts[name] = art
        return art

    def manifest(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "script": str(self.script_path),
            "created_at": self.created_at,
            "variation": asdict(self.variation),
            "variation_fp": self.variation.fingerprint(),
            "artifacts": {
                k: {"path": str(a.path), "kind": a.kind, "meta": a.meta}
                for k, a in self.artifacts.items()
            },
        }

    def write_manifest(self) -> Path:
        p = self.out_dir / "manifest.json"
        p.write_text(json.dumps(self.manifest(), ensure_ascii=False, indent=2))
        return p
