"""FastAPI Web 应用：素材库 + 渲染 + 任务队列。

权限：单一 bearer token，从环境变量 DHP_API_TOKEN 读，不设置就拒绝启动。
所有 /api/* 路径都要带 Authorization: Bearer <token>。
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles

from .config import Config
from .job import Variation
from .jobs_store import JobRecord, JobStore
from .library import KINDS, Library
from .setup_check import check_all


WEB_DIR = Path(__file__).parent / "web"


def _run_record(cfg: Config, lib: Library, store: JobStore, rec: JobRecord) -> None:
    """把一个 JobRecord 转成 pipeline 调用，逐阶段汇报进度。"""
    from . import pipeline as pl
    from .crypto import ScryptParams, seal_inplace
    from .job import Artifact, Job

    tmp = Path(tempfile.mkdtemp(prefix=f"dhp-{rec.id}-"))
    script_path = tmp / "script.txt"
    script_path.write_text(rec.script, encoding="utf-8")

    def resolve_asset(kind: str, aid: str | None) -> str | None:
        if not aid:
            return None
        a = lib.get(kind, aid)  # type: ignore[arg-type]
        if not a:
            raise ValueError(f"素材不存在：{kind}/{aid}")
        return str(a.path)

    variation = Variation(
        avatar=resolve_asset("avatars", rec.avatar_id),
        background=resolve_asset("backgrounds", rec.background_id),
        bgm=resolve_asset("bgm", rec.bgm_id),
    )

    local = cfg.model_copy(deep=True)
    local.encryption.enabled = rec.encrypt

    job = Job.new(script_path, tmp / "out")
    job.variation = variation
    pl._apply_opening(job)  # 注入开场白（如果有）

    tts     = pl.resolve(pl.TTS_REGISTRY,     local.pipeline.tts)
    align   = pl.resolve(pl.ALIGN_REGISTRY,   local.pipeline.align)
    lipsync = pl.resolve(pl.LIPSYNC_REGISTRY, local.pipeline.lipsync)
    compose = pl.resolve(pl.COMPOSE_REGISTRY, local.pipeline.compose)

    store.set_stage(rec.id, "tts");      job.stash("audio",     tts(job, local))
    store.set_stage(rec.id, "align");    job.stash("subtitles", align(job, local))
    store.set_stage(rec.id, "lipsync");  job.stash("video",     lipsync(job, local))
    store.set_stage(rec.id, "compose");  final = compose(job, local)
    job.stash("final", final)

    if local.encryption.enabled:
        params = ScryptParams(local.encryption.n, local.encryption.r, local.encryption.p)
        sealed = seal_inplace(final.path, local.encryption.passphrase, params)
        job.artifacts["final"] = Artifact(sealed, "final", {**final.meta, "encrypted": True})

    job.write_manifest()
    store.update(rec.id, output=str(job.artifacts["final"].path))


def build_app(cfg: Config) -> FastAPI:
    api = FastAPI(title="DHP")
    bearer = HTTPBearer(auto_error=False)
    token_env = os.environ.get("DHP_API_TOKEN")
    lib = Library(cfg.paths.library)
    store = JobStore(lambda rec: _run_record(cfg, lib, store, rec))

    def auth(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
        if not token_env:
            raise HTTPException(503, "DHP_API_TOKEN 未设置，拒绝启动 Web 服务")
        if not creds or creds.credentials != token_env:
            raise HTTPException(401, "token 错误")

    # ---------- 静态资源 + 主页 ----------
    if (WEB_DIR / "static").is_dir():
        api.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")

    @api.get("/", response_class=HTMLResponse)
    def index() -> str:
        return (WEB_DIR / "templates" / "index.html").read_text(encoding="utf-8")

    # ---------- 素材库 ----------
    @api.get("/api/library/{kind}")
    def list_assets(kind: str, _: None = Depends(auth)) -> list[dict]:
        if kind not in KINDS:
            raise HTTPException(404, f"unknown kind {kind}")
        return [a.to_dict() for a in lib.list(kind)]  # type: ignore[arg-type]

    @api.post("/api/library/{kind}")
    async def upload_asset(
        kind: str,
        file: UploadFile = File(...),
        chroma_key: bool = Form(False),
        prompt_text: str = Form(""),
        _: None = Depends(auth),
    ) -> dict:
        if kind not in KINDS:
            raise HTTPException(404, f"unknown kind {kind}")
        data = await file.read()
        extra: dict = {}
        if kind == "avatars":
            extra["chroma_key"] = chroma_key
        if kind == "voices" and prompt_text:
            extra["prompt_text"] = prompt_text
        try:
            asset = lib.add(
                kind, file.filename or "unknown",  # type: ignore[arg-type]
                data, file.content_type or "application/octet-stream",
                extra=extra,
            )
        except ValueError as e:
            raise HTTPException(400, str(e))
        return asset.to_dict()

    @api.delete("/api/library/{kind}/{asset_id}")
    def delete_asset(kind: str, asset_id: str, _: None = Depends(auth)) -> dict:
        if kind not in KINDS:
            raise HTTPException(404, f"unknown kind {kind}")
        ok = lib.delete(kind, asset_id)  # type: ignore[arg-type]
        if not ok:
            raise HTTPException(404, "asset not found")
        return {"deleted": asset_id}

    @api.get("/api/library/{kind}/{asset_id}/file")
    def get_asset_file(kind: str, asset_id: str, _: None = Depends(auth)) -> FileResponse:
        if kind not in KINDS:
            raise HTTPException(404, f"unknown kind {kind}")
        a = lib.get(kind, asset_id)  # type: ignore[arg-type]
        if not a:
            raise HTTPException(404, "asset not found")
        return FileResponse(a.path, media_type=a.mime)

    # ---------- 环境检查 ----------
    @api.get("/api/setup/status")
    def setup_status(_: None = Depends(auth)) -> dict:
        results = [r.to_dict() for r in check_all(cfg)]
        return {
            "ok": all(r["ok"] for r in results),
            "checks": results,
        }

    # ---------- 任务 ----------
    @api.post("/api/jobs")
    def create_job(
        script: str = Form(...),
        avatar_id: str = Form(""),
        voice_id: str = Form(""),
        background_id: str = Form(""),
        bgm_id: str = Form(""),
        encrypt: bool = Form(False),
        passphrase: str = Form(""),
        _: None = Depends(auth),
    ) -> dict:
        if not script.strip():
            raise HTTPException(400, "脚本不能为空")
        if encrypt and not passphrase:
            raise HTTPException(400, "加密时必须提供密码")
        # 加密用的密码只放在 cfg 的 deep copy 里，不入库
        if encrypt:
            cfg.encryption.passphrase = passphrase  # 仅当前进程
        rec = store.submit(
            script=script,
            avatar_id=avatar_id or None,
            voice_id=voice_id or None,
            background_id=background_id or None,
            bgm_id=bgm_id or None,
            encrypt=encrypt,
        )
        return rec.to_dict()

    @api.get("/api/jobs")
    def list_jobs(_: None = Depends(auth)) -> list[dict]:
        return [r.to_dict() for r in store.list()]

    @api.get("/api/jobs/{jid}")
    def get_job(jid: str, _: None = Depends(auth)) -> dict:
        rec = store.get(jid)
        if not rec:
            raise HTTPException(404, "job not found")
        return rec.to_dict()

    @api.get("/api/jobs/{jid}/download")
    def download(jid: str, _: None = Depends(auth)) -> FileResponse:
        rec = store.get(jid)
        if not rec or not rec.output:
            raise HTTPException(404, "成片还没好")
        p = Path(rec.output)
        return FileResponse(p, filename=p.name, media_type="application/octet-stream")

    return api
