"""智能上传分类 + 多文件上传 + 任务日志 + 诊断端点测试。"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dhp.config import Config
from dhp.job import Artifact, Job
from dhp.library import classify


def test_classify_video_default_to_avatars() -> None:
    assert classify("video/mp4", "speaker.mp4") == "avatars"


def test_classify_video_with_bg_keyword() -> None:
    assert classify("video/mp4", "office_bg_loop.mp4") == "backgrounds"
    assert classify("video/mp4", "背景视频.mp4") == "backgrounds"


def test_classify_image_default_to_backgrounds() -> None:
    assert classify("image/jpeg", "random.jpg") == "backgrounds"


def test_classify_image_with_face_keyword() -> None:
    assert classify("image/png", "doctor_face.png") == "avatars"
    assert classify("image/jpeg", "数字人A.jpg") == "avatars"
    assert classify("image/png", "portrait_01.png") == "avatars"


def test_classify_audio_default_to_bgm() -> None:
    assert classify("audio/mpeg", "song.mp3") == "bgm"


def test_classify_audio_voice_keyword() -> None:
    assert classify("audio/wav", "voice_sample.wav") == "voices"
    assert classify("audio/wav", "声音样本.wav") == "voices"
    assert classify("audio/wav", "提示音.wav") == "voices"


def test_classify_unknown() -> None:
    assert classify("application/pdf", "x.pdf") is None


# ---------- Web 集成测试 ----------

@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DHP_API_TOKEN", "tok")
    cfg = Config()
    cfg.paths.library = str(tmp_path / "assets")

    def _tts(j: Job, c: Config) -> Artifact:
        p = j.workdir / "v.wav"; p.write_bytes(b"x"); return Artifact(p, "audio")
    def _align(j: Job, c: Config) -> Artifact:
        p = j.workdir / "c.srt"; p.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")
        return Artifact(p, "subtitles")
    def _lip(j: Job, c: Config) -> Artifact:
        p = j.workdir / "v.mp4"; p.write_bytes(b"\x00" * 64); return Artifact(p, "video")
    def _comp(j: Job, c: Config) -> Artifact:
        p = j.out_dir / f"{j.id}.mp4"; p.write_bytes(b"MP4OUT" * 32); return Artifact(p, "final")

    from dhp import pipeline as pl
    monkeypatch.setattr(pl, "resolve", lambda reg, name: {
        "cosyvoice2": _tts, "whisperx": _align,
        "musetalk": _lip, "ffmpeg": _comp,
    }[name])

    from dhp.app import build_app
    return TestClient(build_app(cfg))


def _hdr() -> dict:
    return {"Authorization": "Bearer tok"}


def test_smart_upload_classifies_multiple_files(client) -> None:
    r = client.post(
        "/api/upload",
        headers=_hdr(),
        files=[
            ("files", ("doctor_face.png", b"\x89PNG", "image/png")),
            ("files", ("office_bg.jpg", b"\xff\xd8\xff", "image/jpeg")),
            ("files", ("voice_sample.wav", b"RIFF", "audio/wav")),
            ("files", ("song.mp3", b"ID3", "audio/mpeg")),
        ],
    )
    assert r.status_code == 200
    body = r.json()
    assert len(body["accepted"]) == 4
    assert len(body["rejected"]) == 0
    kinds = [it["kind"] for it in body["accepted"]]
    assert "avatars" in kinds
    assert "backgrounds" in kinds
    assert "voices" in kinds
    assert "bgm" in kinds


def test_smart_upload_skips_unknown_mime(client) -> None:
    r = client.post(
        "/api/upload",
        headers=_hdr(),
        files=[("files", ("notes.pdf", b"%PDF", "application/pdf"))],
    )
    body = r.json()
    assert len(body["accepted"]) == 0
    assert len(body["rejected"]) == 1
    assert "pdf" in body["rejected"][0]["reason"].lower() or "application/pdf" in body["rejected"][0]["reason"]


def test_job_carries_resolution(client) -> None:
    r = client.post(
        "/api/jobs",
        headers=_hdr(),
        data={"script": "hello", "resolution": "1920x1080"},
    )
    assert r.status_code == 200
    assert r.json()["resolution"] == "1920x1080"


def test_invalid_resolution_rejected(client) -> None:
    r = client.post(
        "/api/jobs",
        headers=_hdr(),
        data={"script": "hello", "resolution": "garbage"},
    )
    assert r.status_code == 400


def test_job_messages_endpoint(client) -> None:
    r = client.post("/api/jobs", headers=_hdr(), data={"script": "hello there"})
    jid = r.json()["id"]
    # 等任务跑完
    for _ in range(200):
        rec = client.get(f"/api/jobs/{jid}", headers=_hdr()).json()
        if rec["status"] in {"done", "failed"}:
            break
        time.sleep(0.02)
    assert rec["status"] == "done"
    # 应该至少有几条日志记录每个阶段
    msgs = client.get(f"/api/jobs/{jid}/messages", headers=_hdr()).json()
    texts = [m["text"] for m in msgs["messages"]]
    assert any("tts" in t for t in texts)
    assert any("compose" in t for t in texts)
    assert any("任务完成" in t for t in texts)


def test_messages_since_returns_only_new(client) -> None:
    r = client.post("/api/jobs", headers=_hdr(), data={"script": "x"})
    jid = r.json()["id"]
    for _ in range(200):
        rec = client.get(f"/api/jobs/{jid}", headers=_hdr()).json()
        if rec["status"] in {"done", "failed"}:
            break
        time.sleep(0.02)
    all_msgs = client.get(f"/api/jobs/{jid}/messages", headers=_hdr()).json()
    total = all_msgs["total"]
    # since=2 应该返回 total - 2 条
    partial = client.get(f"/api/jobs/{jid}/messages?since=2", headers=_hdr()).json()
    assert len(partial["messages"]) == total - 2


def test_diagnose_endpoint(client) -> None:
    r = client.get("/api/diagnose", headers=_hdr())
    assert r.status_code == 200
    body = r.json()
    assert "torch" in body
    assert "gpus" in body
    assert "system" in body
    assert "config" in body
    assert "hints" in body
    # 沙箱里没装 torch → hints 应该提示
    assert any("PyTorch" in h or "CUDA" in h for h in body["hints"])


def test_download_has_attachment_header(client) -> None:
    r = client.post("/api/jobs", headers=_hdr(), data={"script": "x"})
    jid = r.json()["id"]
    for _ in range(200):
        rec = client.get(f"/api/jobs/{jid}", headers=_hdr()).json()
        if rec["status"] in {"done", "failed"}:
            break
        time.sleep(0.02)
    d = client.get(f"/api/jobs/{jid}/download", headers=_hdr())
    assert d.status_code == 200
    cd = d.headers.get("content-disposition", "")
    assert "attachment" in cd
    assert ".mp4" in cd
