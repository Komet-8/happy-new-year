"""素材库：管理数字人形象、声音样本、背景、BGM。

目录布局：
    assets/
        avatars/       数字人形象（png/jpg/mp4），同名 .json 存元数据
        voices/        声音样本（wav，CosyVoice2 零样本克隆用）
        backgrounds/   背景（jpg/png/mp4）
        bgm/           背景音乐（m4a/mp3/wav）

每个素材有一个稳定 id（哈希前 12 位），元数据存在同名 .json 里：
    {
      "id": "...", "name": "原文件名", "kind": "avatar",
      "mime": "image/png", "size": 1234, "created_at": ...,
      "chroma_key": true,           # 仅 avatar：是否是绿幕素材
      "prompt_text": "...",         # 仅 voice：声音对应的提示文本
    }
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Literal


def _to_wav(data: bytes, filename: str) -> tuple[bytes, str, str]:
    """用 ffmpeg 把任意音频转成 16kHz 单声道 WAV（CosyVoice2 的常用输入格式）。"""
    if not shutil.which("ffmpeg"):
        raise ValueError("需要 ffmpeg 把音频转 wav，但系统找不到 ffmpeg")
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / ("in" + Path(filename).suffix.lower() or ".bin")
        dst = Path(td) / "out.wav"
        src.write_bytes(data)
        proc = subprocess.run(
            ["ffmpeg", "-y", "-i", str(src),
             "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(dst)],
            capture_output=True,
        )
        if proc.returncode != 0:
            raise ValueError(
                f"音频转 wav 失败：{proc.stderr.decode('utf-8', errors='ignore')[-300:]}"
            )
        return dst.read_bytes(), Path(filename).stem + ".wav", "audio/wav"

Kind = Literal["avatars", "voices", "backgrounds", "bgm"]
KINDS: tuple[Kind, ...] = ("avatars", "voices", "backgrounds", "bgm")

# 允许的 MIME 前缀，按类目限制
_ALLOWED: dict[Kind, tuple[str, ...]] = {
    "avatars":     ("image/", "video/"),
    "voices":      ("audio/",),
    "backgrounds": ("image/", "video/"),
    "bgm":         ("audio/",),
}


def classify(mime: str, filename: str = "") -> Kind | None:
    """按 mime 推断该文件应该进哪个素材类目。

    avatars/backgrounds 都接受 image+video，规则：
    - 视频 mp4/mov 默认进 avatars（人物视频驱动用），除非文件名包含 bg/背景
    - 图片默认进 backgrounds，除非文件名包含 face/portrait/avatar/数字人
    - 音频按文件名包含 voice/clone/样本 进 voices，否则 bgm
    """
    name = filename.lower()
    if mime.startswith("video/"):
        if any(kw in name for kw in ("bg", "background", "背景")):
            return "backgrounds"
        return "avatars"
    if mime.startswith("image/"):
        if any(kw in name for kw in ("face", "portrait", "avatar", "数字人", "人物", "头像")):
            return "avatars"
        if any(kw in name for kw in ("bg", "background", "背景")):
            return "backgrounds"
        # 默认走 backgrounds（图片通常做背景多）；用户可以在上传后改类目
        return "backgrounds"
    if mime.startswith("audio/"):
        if any(kw in name for kw in ("voice", "clone", "样本", "人声", "提示")):
            return "voices"
        return "bgm"
    return None


@dataclass
class Asset:
    id: str
    name: str
    kind: Kind
    path: Path
    mime: str
    size: int
    created_at: float
    extra: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["path"] = str(self.path)
        return d


class Library:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        for k in KINDS:
            (self.root / k).mkdir(parents=True, exist_ok=True)

    def _dir(self, kind: Kind) -> Path:
        if kind not in KINDS:
            raise ValueError(f"unknown asset kind: {kind}")
        return self.root / kind

    @staticmethod
    def _allowed(kind: Kind, mime: str) -> bool:
        return any(mime.startswith(p) for p in _ALLOWED[kind])

    def add(
        self,
        kind: Kind,
        filename: str,
        data: bytes,
        mime: str,
        extra: dict[str, Any] | None = None,
    ) -> Asset:
        if kind not in KINDS:
            raise ValueError(f"unknown asset kind: {kind}")
        if not self._allowed(kind, mime):
            raise ValueError(f"mime {mime} not allowed for {kind}")
        # 声音样本（voices）只能是 wav，CosyVoice2 不接受 mp3。
        # 用户传 mp3 时，自动用 ffmpeg 转码为 wav，再存盘
        if kind == "voices" and (mime != "audio/wav" or not filename.lower().endswith(".wav")):
            data, filename, mime = _to_wav(data, filename)
        # id = 内容哈希前缀，相同内容自动去重
        h = hashlib.sha256(data).hexdigest()[:12]
        suffix = Path(filename).suffix.lower() or ""
        target = self._dir(kind) / f"{h}{suffix}"
        target.write_bytes(data)
        meta = {
            "id": h,
            "name": filename,
            "kind": kind,
            "mime": mime,
            "size": len(data),
            "created_at": time.time(),
            "extra": extra or {},
        }
        (self._dir(kind) / f"{h}.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2)
        )
        return Asset(
            id=h, name=filename, kind=kind, path=target,
            mime=mime, size=len(data),
            created_at=meta["created_at"], extra=meta["extra"],
        )

    def get(self, kind: Kind, asset_id: str) -> Asset | None:
        meta_path = self._dir(kind) / f"{asset_id}.json"
        if not meta_path.exists():
            return None
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        # 找到媒体文件（与 .json 同名前缀）
        for p in self._dir(kind).iterdir():
            if p.stem == asset_id and p.suffix != ".json":
                return Asset(
                    id=asset_id, name=meta["name"], kind=kind, path=p,
                    mime=meta["mime"], size=meta["size"],
                    created_at=meta["created_at"], extra=meta.get("extra", {}),
                )
        return None

    def list(self, kind: Kind) -> list[Asset]:
        out: list[Asset] = []
        for meta_path in self._dir(kind).glob("*.json"):
            a = self.get(kind, meta_path.stem)
            if a:
                out.append(a)
        out.sort(key=lambda a: a.created_at, reverse=True)
        return out

    def delete(self, kind: Kind, asset_id: str) -> bool:
        a = self.get(kind, asset_id)
        if not a:
            return False
        a.path.unlink(missing_ok=True)
        (self._dir(kind) / f"{asset_id}.json").unlink(missing_ok=True)
        return True
