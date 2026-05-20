"""Forced alignment: take the original script text + generated audio, emit SRT.

This is deliberately not transcription. The user already has the script, so
ASR would only add errors on domain-specific vocabulary. WhisperX and aeneas
both support text-anchored alignment.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ..config import Config
from ..job import Artifact, Job
from ._shell import run

_RUNNER = Path(__file__).parent / "_whisperx_runner.py"


def _seconds_to_srt(t: float) -> str:
    if t < 0:
        t = 0
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = int(t % 60)
    ms = int((t - int(t)) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _segments_to_srt(segments: list[dict], srt_path: Path) -> Path:
    lines = []
    for idx, seg in enumerate(segments, start=1):
        lines.append(str(idx))
        lines.append(f"{_seconds_to_srt(seg['start'])} --> {_seconds_to_srt(seg['end'])}")
        lines.append(seg["text"].strip())
        lines.append("")
    srt_path.write_text("\n".join(lines), encoding="utf-8")
    return srt_path


def _chunk_text(text: str, max_chars: int = 18) -> list[str]:
    """Split a long line into short on-screen captions."""
    # split on Chinese punctuation first, then on length
    import re

    chunks: list[str] = []
    for piece in re.split(r"(?<=[。！？!?；;，,])", text):
        piece = piece.strip()
        if not piece:
            continue
        while len(piece) > max_chars:
            chunks.append(piece[:max_chars])
            piece = piece[max_chars:]
        if piece:
            chunks.append(piece)
    return chunks


def whisperx(job: Job, cfg: Config) -> Artifact:
    cb = cfg.backend("whisperx")
    audio = job.artifacts["audio"].path
    out_dir = job.workdir / "align"
    out_dir.mkdir(exist_ok=True)
    # 用 wrapper 启动 whisperx，规避 PyTorch 2.6+ 的 weights_only 默认 True
    # 导致 pyannote checkpoint 加载失败的问题
    python = cb.get("python", sys.executable)
    run(
        [
            python, str(_RUNNER),
            str(audio),
            "--model", cb.get("model", "large-v3"),
            "--language", cb.get("language", "zh"),
            "--device", cb.get("device", "cuda"),
            "--output_format", "json",
            "--output_dir", str(out_dir),
        ]
    )
    raw = next(out_dir.glob("*.json"))
    data = json.loads(raw.read_text(encoding="utf-8"))
    # re-chunk Whisper's segments against the script for clean captions
    chunks = _chunk_text(job.script_text)
    word_ts = [w for seg in data.get("segments", []) for w in seg.get("words", [])]
    segments = _redistribute(chunks, word_ts)
    srt = job.workdir / "captions.srt"
    _segments_to_srt(segments, srt)
    return Artifact(srt, "subtitles", {"backend": "whisperx"})


def aeneas(job: Job, cfg: Config) -> Artifact:
    cb = cfg.backend("aeneas")
    audio = job.artifacts["audio"].path
    lines_file = job.workdir / "lines.txt"
    chunks = _chunk_text(job.script_text)
    lines_file.write_text("\n".join(chunks), encoding="utf-8")
    sync_json = job.workdir / "sync.json"
    run(
        [
            "python", "-m", "aeneas.tools.execute_task",
            str(audio), str(lines_file),
            f"task_language={cb.get('language', 'zho')}|"
            "os_task_file_format=json|is_text_type=plain",
            str(sync_json),
        ]
    )
    data = json.loads(sync_json.read_text(encoding="utf-8"))
    segments = [
        {"start": float(f["begin"]), "end": float(f["end"]), "text": " ".join(f["lines"])}
        for f in data["fragments"]
    ]
    srt = job.workdir / "captions.srt"
    _segments_to_srt(segments, srt)
    return Artifact(srt, "subtitles", {"backend": "aeneas"})


def _redistribute(chunks: list[str], words: list[dict]) -> list[dict]:
    """Assign word-level timestamps from WhisperX to our preferred chunking."""
    if not words:
        return []
    # word lengths weight the time allocation
    out = []
    wi = 0
    for chunk in chunks:
        if wi >= len(words):
            break
        start = words[wi].get("start", 0.0)
        # consume words until their cumulative chars roughly match the chunk
        consumed_chars = 0
        target = len(chunk)
        while wi < len(words) and consumed_chars < target:
            consumed_chars += len(words[wi].get("word", ""))
            wi += 1
        end = words[wi - 1].get("end", start + 1.5)
        out.append({"start": start, "end": end, "text": chunk})
    return out
