"""FFmpeg compose: 抠像换背景 + 烧字幕 + 拼片尾卡 + 混 BGM。

背景切换两种策略：
- chromakey:  数字人视频本身是绿幕，用 FFmpeg chromakey 抠绿
- overlay:    数字人已是透明 PNG 序列 / 带 alpha 通道，直接 overlay
- none:       不换背景（默认，沿用 lip-sync 原背景）

策略由 job.variation.background 是否存在 + avatar 元数据里的 chroma_key
共同决定。
"""

from __future__ import annotations

from pathlib import Path

from ..config import Config
from ..job import Artifact, Job
from ._shell import run


def _ass_style(cfg: Config) -> str:
    r = cfg.render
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


def _composite_background(
    video: Path,
    background: str,
    out: Path,
    cfg: Config,
    mode: str = "chromakey",
) -> Path:
    """把数字人视频抠像后叠到背景上。

    mode:
      chromakey  绿幕抠像（默认 0x00B140 容差 0.18，柔边 0.10）
      overlay    直接 alpha overlay（用于已是透明的素材）
    """
    w, h = cfg.render.resolution.split("x")
    bg_path = Path(background)
    bg_is_image = bg_path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}

    bg_input = (
        ["-loop", "1", "-i", str(bg_path)] if bg_is_image
        else ["-stream_loop", "-1", "-i", str(bg_path)]
    )
    if mode == "chromakey":
        fc = (
            f"[1:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h}[bg];"
            f"[0:v]chromakey=0x00B140:0.18:0.10,"
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x00000000[fg];"
            f"[bg][fg]overlay=shortest=1:format=auto[v]"
        )
    else:  # overlay
        fc = (
            f"[1:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h}[bg];"
            f"[bg][0:v]overlay=shortest=1:format=auto[v]"
        )
    run(
        [
            "ffmpeg", "-y",
            "-i", str(video),
            *bg_input,
            "-filter_complex", fc,
            "-map", "[v]", "-map", "0:a?",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-shortest",
            str(out),
        ]
    )
    return out


def _make_endcard(job: Job, cfg: Config) -> Path:
    out = job.workdir / "endcard.mp4"
    w, h = cfg.render.resolution.split("x")
    dur = cfg.render.endcard_seconds
    summary = job.script_text.split("。")[0][:40]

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
    background = job.variation.background

    # 1) 抠像换背景（若有）
    if background:
        chroma = bool(job.artifacts["video"].meta.get("chroma_key", False))
        switched = job.workdir / "bg_switched.mp4"
        _composite_background(
            video, background, switched, cfg,
            mode="chromakey" if chroma else "overlay",
        )
        video = switched

    # 2) 烧字幕 + 混 BGM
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

    # 3) 拼片尾卡片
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
    return Artifact(final, "final", {
        "variation_fp": job.variation.fingerprint(),
        "background": background,
    })
