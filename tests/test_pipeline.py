"""End-to-end pipeline test with all stages mocked.

Verifies orchestration, variation selection, manifest writing, and
optional encryption — without needing CosyVoice/MuseTalk/FFmpeg.
"""

from __future__ import annotations

from pathlib import Path

from dhp.config import Config
from dhp.crypto import ScryptParams, decrypt_file
from dhp.job import Artifact, Job
from dhp.pipeline import run_job


def _fake_tts(job: Job, cfg: Config) -> Artifact:
    p = job.workdir / "voice.wav"
    p.write_bytes(b"RIFFfake")
    return Artifact(p, "audio", {"backend": "fake"})


def _fake_align(job: Job, cfg: Config) -> Artifact:
    p = job.workdir / "captions.srt"
    p.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n\n", encoding="utf-8")
    return Artifact(p, "subtitles", {"backend": "fake"})


def _fake_lipsync(job: Job, cfg: Config) -> Artifact:
    p = job.workdir / "lipsync.mp4"
    p.write_bytes(b"\x00" * 256)
    return Artifact(p, "video", {"backend": "fake"})


def _fake_compose(job: Job, cfg: Config) -> Artifact:
    p = job.out_dir / f"{job.id}.mp4"
    p.write_bytes(b"FAKEMP4" * 100)
    return Artifact(p, "final", {"variation_fp": job.variation.fingerprint()})


def _patch_registries(monkeypatch) -> None:
    from dhp import pipeline as pl

    monkeypatch.setattr(pl, "resolve", lambda reg, name: {
        "cosyvoice2": _fake_tts, "edge_tts": _fake_tts, "indextts2": _fake_tts,
        "whisperx": _fake_align, "aeneas": _fake_align,
        "musetalk": _fake_lipsync, "sadtalker": _fake_lipsync, "heygem": _fake_lipsync,
        "ffmpeg": _fake_compose,
    }[name])


def test_pipeline_runs_end_to_end(monkeypatch, tmp_path: Path) -> None:
    _patch_registries(monkeypatch)
    script = tmp_path / "s.txt"
    script.write_text("今天聊一个常见问题。", encoding="utf-8")
    cfg = Config()
    job = run_job(script, tmp_path / "out", cfg)
    assert job.artifacts["final"].path.exists()
    assert (job.out_dir / "manifest.json").exists()


def test_pipeline_encrypts_when_enabled(monkeypatch, tmp_path: Path) -> None:
    _patch_registries(monkeypatch)
    script = tmp_path / "s.txt"
    script.write_text("body", encoding="utf-8")
    cfg = Config()
    cfg.encryption.enabled = True
    cfg.encryption.passphrase = "pw"
    cfg.encryption.n = 1024
    job = run_job(script, tmp_path / "out", cfg)
    sealed = job.artifacts["final"].path
    assert sealed.suffix == ".dhp"
    assert sealed.exists()
    # ciphertext must not contain our plaintext fake mp4 marker
    assert b"FAKEMP4" not in sealed.read_bytes()
    # round-trip
    plain = tmp_path / "round.mp4"
    decrypt_file(sealed, plain, "pw")
    assert b"FAKEMP4" in plain.read_bytes()


def test_pipeline_applies_opening_variation(monkeypatch, tmp_path: Path) -> None:
    _patch_registries(monkeypatch)
    script = tmp_path / "s.txt"
    script.write_text("正文。", encoding="utf-8")
    cfg = Config()
    cfg.batch.openings = ["开场白："]
    captured: dict = {}

    def grab(job: Job, c: Config) -> Artifact:
        captured["text"] = job.script_text
        return _fake_tts(job, c)

    from dhp import pipeline as pl
    monkeypatch.setattr(pl, "resolve", lambda reg, name: {
        "cosyvoice2": grab, "whisperx": _fake_align,
        "musetalk": _fake_lipsync, "ffmpeg": _fake_compose,
    }[name])
    run_job(script, tmp_path / "out", cfg)
    assert captured["text"].startswith("开场白：")
