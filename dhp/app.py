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
from .diagnose import diagnose
from .job import Variation
from .jobs_store import JobRecord, JobStore
from .library import KINDS, Library, classify
from .setup_check import check_all


WEB_DIR = Path(__file__).parent / "web"


def _run_record(cfg: Config, lib: Library, store: JobStore, rec: JobRecord) -> None:
    """把一个 JobRecord 转成 pipeline 调用，逐阶段汇报进度 + 实时消息。"""
    from . import pipeline as pl
    from .crypto import ScryptParams, seal_inplace
    from .job import Artifact, Job

    tmp = Path(tempfile.mkdtemp(prefix=f"dhp-{rec.id}-"))
    script_path = tmp / "script.txt"
    script_path.write_text(rec.script, encoding="utf-8")
    store.log(rec.id, f"任务开始 · 脚本 {len(rec.script)} 字 · 输出 {rec.resolution}")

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
    store.log(rec.id, f"素材就绪 · 数字人={Path(variation.avatar).name if variation.avatar else '无'}"
                       f" · 背景={Path(variation.background).name if variation.background else '无'}"
                       f" · BGM={Path(variation.bgm).name if variation.bgm else '无'}")

    local = cfg.model_copy(deep=True)
    local.encryption.enabled = rec.encrypt
    local.render.resolution = rec.resolution

    job = Job.new(script_path, tmp / "out")
    job.variation = variation
    pl._apply_opening(job)

    tts     = pl.resolve(pl.TTS_REGISTRY,     local.pipeline.tts)
    align   = pl.resolve(pl.ALIGN_REGISTRY,   local.pipeline.align)
    lipsync = pl.resolve(pl.LIPSYNC_REGISTRY, local.pipeline.lipsync)
    compose = pl.resolve(pl.COMPOSE_REGISTRY, local.pipeline.compose)

    def run_stage(name: str, fn, kind: str) -> None:
        store.set_stage(rec.id, name)
        store.log(rec.id, f"{name} 开始（后端：{getattr(local.pipeline, name)}）", stage=name)
        import time as _t
        t0 = _t.time()
        art = fn(job, local)
        job.stash(kind, art)
        store.log(rec.id, f"{name} 完成 · 用时 {_t.time() - t0:.1f}s", stage=name)

    run_stage("tts", tts, "audio")
    run_stage("align", align, "subtitles")
    run_stage("lipsync", lipsync, "video")

    store.set_stage(rec.id, "compose")
    store.log(rec.id, "compose 开始（FFmpeg 抠像/烧字幕/拼片尾）", stage="compose")
    import time as _t
    t0 = _t.time()
    final = compose(job, local)
    job.stash("final", final)
    store.log(rec.id, f"compose 完成 · 用时 {_t.time() - t0:.1f}s", stage="compose")

    if local.encryption.enabled:
        params = ScryptParams(local.encryption.n, local.encryption.r, local.encryption.p)
        sealed = seal_inplace(final.path, local.encryption.passphrase, params)
        job.artifacts["final"] = Artifact(sealed, "final", {**final.meta, "encrypted": True})
        store.log(rec.id, f"成片已加密 → {sealed.name}")

    job.write_manifest()
    store.update(rec.id, output=str(job.artifacts["final"].path))
    store.log(rec.id, f"任务完成 → {job.artifacts['final'].path}")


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

    @api.post("/api/upload")
    async def upload_smart(
        files: list[UploadFile] = File(...),
        _: None = Depends(auth),
    ) -> dict:
        """通用上传：一次传多个文件，按 mime + 文件名自动分到 avatars/voices/backgrounds/bgm。"""
        accepted: list[dict] = []
        rejected: list[dict] = []
        for f in files:
            mime = f.content_type or "application/octet-stream"
            name = f.filename or "unknown"
            kind = classify(mime, name)
            if not kind:
                rejected.append({"name": name, "reason": f"无法识别的文件类型 {mime}"})
                continue
            try:
                data = await f.read()
                asset = lib.add(kind, name, data, mime, extra={})
                accepted.append({"kind": kind, "asset": asset.to_dict()})
            except ValueError as e:
                rejected.append({"name": name, "reason": str(e)})
        return {"accepted": accepted, "rejected": rejected}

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

    # ---------- 环境检查 + 运行时诊断 ----------
    @api.get("/api/setup/status")
    def setup_status(_: None = Depends(auth)) -> dict:
        results = [r.to_dict() for r in check_all(cfg)]
        return {
            "ok": all(r["ok"] for r in results),
            "checks": results,
        }

    @api.get("/api/diagnose")
    def diagnose_runtime(_: None = Depends(auth)) -> dict:
        """运行时诊断：PyTorch、GPU 显存/利用率、配置摘要、问题提示。
        排查"GPU 没动"用这个接口看一眼最快。"""
        return diagnose(cfg)

    # ---------- 任务 ----------
    @api.post("/api/jobs")
    def create_job(
        script: str = Form(...),
        avatar_id: str = Form(""),
        voice_id: str = Form(""),
        background_id: str = Form(""),
        bgm_id: str = Form(""),
        resolution: str = Form("1080x1920"),
        encrypt: bool = Form(False),
        passphrase: str = Form(""),
        _: None = Depends(auth),
    ) -> dict:
        if not script.strip():
            raise HTTPException(400, "脚本不能为空")
        if encrypt and not passphrase:
            raise HTTPException(400, "加密时必须提供密码")
        # 简单校验 resolution 格式 "WxH"
        try:
            w, h = resolution.split("x")
            int(w); int(h)
        except (ValueError, AttributeError):
            raise HTTPException(400, f"分辨率格式错误：{resolution}（期望 WxH）")
        if encrypt:
            cfg.encryption.passphrase = passphrase
        rec = store.submit(
            script=script,
            avatar_id=avatar_id or None,
            voice_id=voice_id or None,
            background_id=background_id or None,
            bgm_id=bgm_id or None,
            resolution=resolution,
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
        # 让浏览器走"另存为"对话框（Save As）而不是直接落到下载目录
        return FileResponse(
            p,
            filename=p.name,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{p.name}"'},
        )

    @api.get("/api/jobs/{jid}/messages")
    def job_messages(jid: str, since: int = 0, _: None = Depends(auth)) -> dict:
        """返回任务消息流（since 之后的所有消息）。前端轮询用。"""
        rec = store.get(jid)
        if not rec:
            raise HTTPException(404, "job not found")
        msgs = rec.messages[since:]
        return {
            "total": len(rec.messages),
            "messages": [
                {"ts": m.ts, "stage": m.stage, "text": m.text} for m in msgs
            ],
        }

    return api
