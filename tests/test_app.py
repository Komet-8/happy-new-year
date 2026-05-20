"""Web 应用集成测试：上传素材、跑端到端任务、下载结果。

所有外部 stage 用假实现，验证 API + 任务队列 + 素材库的串联。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dhp.config import Config
from dhp.job import Artifact, Job


@pytest.fixture
def app_client(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DHP_API_TOKEN", "test-token")
    cfg = Config()
    cfg.paths.library = str(tmp_path / "assets")

    def fake_tts(job: Job, c: Config) -> Artifact:
        p = job.workdir / "voice.wav"; p.write_bytes(b"WAV"); return Artifact(p, "audio")

    def fake_align(job: Job, c: Config) -> Artifact:
        p = job.workdir / "captions.srt"
        p.write_text("1\n00:00:00,000 --> 00:00:01,000\nhi\n", encoding="utf-8")
        return Artifact(p, "subtitles")

    def fake_lipsync(job: Job, c: Config) -> Artifact:
        p = job.workdir / "lipsync.mp4"; p.write_bytes(b"\x00" * 64)
        return Artifact(p, "video", {"chroma_key": False})

    def fake_compose(job: Job, c: Config) -> Artifact:
        p = job.out_dir / f"{job.id}.mp4"
        p.write_bytes(b"FINALMP4" * 32)
        return Artifact(p, "final")

    from dhp import pipeline as pl
    monkeypatch.setattr(pl, "resolve", lambda reg, name: {
        "cosyvoice2": fake_tts, "edge_tts": fake_tts,
        "whisperx": fake_align,
        "musetalk": fake_lipsync,
        "ffmpeg": fake_compose,
    }[name])

    from dhp.app import build_app
    return TestClient(build_app(cfg)), cfg


def _auth() -> dict:
    return {"Authorization": "Bearer test-token"}


def test_index_html(app_client) -> None:
    client, _ = app_client
    r = client.get("/")
    assert r.status_code == 200
    assert "数字人工作台" in r.text


def test_auth_required(app_client) -> None:
    client, _ = app_client
    assert client.get("/api/library/avatars").status_code == 401
    assert client.get("/api/library/avatars", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_upload_list_delete_asset(app_client) -> None:
    client, _ = app_client
    r = client.post(
        "/api/library/avatars",
        headers=_auth(),
        files={"file": ("doc.png", b"\x89PNG\r\nfake", "image/png")},
        data={"chroma_key": "true"},
    )
    assert r.status_code == 200
    aid = r.json()["id"]
    listed = client.get("/api/library/avatars", headers=_auth()).json()
    assert any(a["id"] == aid for a in listed)
    assert listed[0]["extra"]["chroma_key"] is True

    # 取媒体文件
    f = client.get(f"/api/library/avatars/{aid}/file", headers=_auth())
    assert f.status_code == 200 and f.content == b"\x89PNG\r\nfake"

    # 删除
    d = client.delete(f"/api/library/avatars/{aid}", headers=_auth())
    assert d.status_code == 200
    assert client.get("/api/library/avatars", headers=_auth()).json() == []


def test_unknown_kind_404(app_client) -> None:
    client, _ = app_client
    r = client.get("/api/library/not_a_kind", headers=_auth())
    assert r.status_code == 404


def test_mime_mismatch_rejected(app_client) -> None:
    client, _ = app_client
    r = client.post(
        "/api/library/bgm",
        headers=_auth(),
        files={"file": ("bad.png", b"\x00", "image/png")},
    )
    assert r.status_code == 400


def test_end_to_end_job(app_client) -> None:
    client, _ = app_client
    # 先上传一个数字人和一个背景
    av = client.post(
        "/api/library/avatars", headers=_auth(),
        files={"file": ("a.png", b"\x89PNG", "image/png")},
    ).json()
    bg = client.post(
        "/api/library/backgrounds", headers=_auth(),
        files={"file": ("b.jpg", b"\xff\xd8\xff", "image/jpeg")},
    ).json()

    r = client.post(
        "/api/jobs",
        headers=_auth(),
        data={
            "script": "你好，这是测试。",
            "avatar_id": av["id"],
            "background_id": bg["id"],
            "encrypt": "false",
        },
    )
    assert r.status_code == 200
    jid = r.json()["id"]

    # 等任务跑完
    for _ in range(200):
        rec = client.get(f"/api/jobs/{jid}", headers=_auth()).json()
        if rec["status"] in {"done", "failed"}:
            break
        time.sleep(0.02)
    assert rec["status"] == "done", rec
    assert rec["progress"] == 1.0

    # 下载
    d = client.get(f"/api/jobs/{jid}/download", headers=_auth())
    assert d.status_code == 200
    assert d.content.startswith(b"FINALMP4")


def test_job_empty_script_rejected(app_client) -> None:
    client, _ = app_client
    r = client.post("/api/jobs", headers=_auth(), data={"script": "   "})
    assert r.status_code == 400


def test_encrypt_requires_passphrase(app_client) -> None:
    client, _ = app_client
    r = client.post(
        "/api/jobs", headers=_auth(),
        data={"script": "x", "encrypt": "true"},
    )
    assert r.status_code == 400


def test_setup_status_returns_checks(app_client) -> None:
    client, _ = app_client
    r = client.get("/api/setup/status", headers=_auth())
    assert r.status_code == 200
    body = r.json()
    assert "ok" in body and "checks" in body
    assert len(body["checks"]) >= 5
    for c in body["checks"]:
        assert "name" in c and "ok" in c
