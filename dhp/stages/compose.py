"""FFmpeg compose: burn subtitles, append visible end card, mix BGM."""

from __future__ import annotations

import shlex
from pathlib import Path

from ..config import Config
from ..job import Artifact, Job
from ._shell import run


def _ass_style(cfg: Config) -> str:
    r = cfg.render
    # libass force_style — large, high-contrast, outlined captions
    return (
        f"FontName={r.subtitle_font},"
        f"FontSize={r.subtitle_size},"
        f"PrimaryColour=&H00FFFFFF,"
        f"OutlineColour=&H00000000,"
        f"BorderStyle=1,"
        f"Outline={r.subtitle_outline},"
        f"Shadow=0,"
        f"Alignment=2,"
        f"MarginV=180"
    )


def _make_endcard(job: Job, cfg: Config) -> Path:
    """Render a static end card with summary text using FFmpeg's lavfi+drawtext."""
    out = job.workdir / "endcard.mp4"
    w, h = cfg.render.resolution.split("x")
    dur = cfg.render.endcard_seconds
    # Strip script to a short summary (first sentence) to surface on the card
    summary = job.script_text.split("。")[0][:40]
    # Escape for drawtext: backslashes, colons, single quotes
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\\\'")
    text = esc(summary)
    run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi",
            "-i", f"color=c=black:s={w}x{h}:d={dur}:r={cfg.render.fps}",
            "-vf",
            (
                f"drawtext=fontfile=/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc:"
                f"text='{text}':fontcolor=white:fontsize=72:x=(w-text_w)/2:y=(h-text_h)/2-100,"
                f"drawtext=fontfile=/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc:"
                f"text='了解更多请关注主页':fontcolor=#cccccc:fontsize=48:x=(w-text_w)/2:y=(h-text_h)/2+100"
            ),
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            str(out),
        ]
    )
    return out


def ffmpeg(job: Job, cfg: Config) -> Artifact:
    video = job.artifacts["video"].path
    srt = job.artifacts["subtitles"].path
    bgm = job.variation.bgm
    # 1) burn captions onto the lip-sync video
    subbed = job.workdir / "subbed.mp4"
    vf = f"subtitles='{srt}':force_style='{_ass_style(cfg)}'"
    inputs = ["-i", str(video)]
    audio_filter: list[str] = []
    if bgm:
        inputs += ["-stream_loop", "-1", "-i", bgm]
        audio_filter = [
            "-filter_complex",
            "[0:a]volume=1.0[a0];[1:a]volume=0.12[a1];"
            "[a0][a1]amix=inputs=2:duration=first:dropout_transition=0[aout]",
            "-map", "0:v", "-map", "[aout]",
        ]
    run(
        ["ffmpeg", "-y", *inputs, "-vf", vf, *audio_filter,
         "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest",
         str(subbed)]
    )
    # 2) endcard concat
    endcard = _make_endcard(job, cfg)
    concat_list = job.workdir / "concat.txt"
    concat_list.write_text(f"file '{subbed}'\nfile '{endcard}'\n", encoding="utf-8")
    final = job.out_dir / f"{job.id}.mp4"
    run(
        [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0",
            "-i", str(concat_list),
            "-c", "copy",
            str(final),
        ]
    )
    return Artifact(final, "final", {"variation_fp": job.variation.fingerprint()})
