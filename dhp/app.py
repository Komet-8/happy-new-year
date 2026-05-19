"""Small FastAPI web UI: paste a script, get back a sealed video.

Designed for single-operator local use, not multi-tenant — auth is a single
shared bearer token from DHP_API_TOKEN. Encrypted outputs are streamed back
as .dhp blobs.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Config
from .pipeline import run_job

INDEX_HTML = """<!doctype html>
<meta charset="utf-8">
<title>DHP</title>
<style>
  body{font:14px/1.5 system-ui;margin:2rem auto;max-width:720px;padding:0 1rem}
  textarea{width:100%;height:240px;font:13px ui-monospace,monospace}
  button{padding:.5rem 1rem;font:14px system-ui}
  .row{margin:.75rem 0}
  .out{margin-top:1rem;padding:1rem;background:#f5f5f5;border-radius:6px;display:none}
</style>
<h1>Digital Human Pipeline</h1>
<form id="f">
  <div class="row"><label>Bearer token<br>
    <input name="token" type="password" style="width:100%"></label></div>
  <div class="row"><label>Script (one video per submit)<br>
    <textarea name="script" placeholder="今天聊一个常见问题..."></textarea></label></div>
  <div class="row"><label><input type="checkbox" name="encrypt" checked> Encrypt output (.dhp)</label></div>
  <div class="row"><label>Passphrase (if encrypting)<br>
    <input name="passphrase" type="password" style="width:100%"></label></div>
  <button>Render</button>
</form>
<div class="out" id="o"></div>
<script>
document.getElementById('f').addEventListener('submit', async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  const token = f.get('token');
  const res = await fetch('/render', {
    method: 'POST',
    headers: { 'Authorization': 'Bearer ' + token },
    body: f,
  });
  const o = document.getElementById('o');
  o.style.display = 'block';
  if (!res.ok) { o.textContent = 'error: ' + res.status + ' ' + await res.text(); return; }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const cd = res.headers.get('content-disposition') || '';
  const name = (cd.match(/filename="?([^";]+)/) || [,'output.bin'])[1];
  o.innerHTML = '<a href="' + url + '" download="' + name + '">download ' + name + '</a>';
});
</script>
"""


def build_app(cfg: Config) -> FastAPI:
    api = FastAPI(title="dhp")
    bearer = HTTPBearer(auto_error=False)
    token_env = os.environ.get("DHP_API_TOKEN")

    def auth(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
        if not token_env:
            raise HTTPException(503, "DHP_API_TOKEN not set; refusing to serve")
        if not creds or creds.credentials != token_env:
            raise HTTPException(401, "bad token")

    @api.get("/", response_class=HTMLResponse)
    def index() -> str:
        return INDEX_HTML

    @api.post("/render")
    def render(
        _: None = Depends(auth),
        script: str = Form(...),
        encrypt: bool = Form(False),
        passphrase: str = Form(""),
    ) -> FileResponse:
        # Each request gets a private temp workspace
        tmp = Path(tempfile.mkdtemp(prefix="dhp-"))
        script_path = tmp / "script.txt"
        script_path.write_text(script, encoding="utf-8")
        # apply per-request encryption knobs without mutating shared cfg
        local = cfg.model_copy(deep=True)
        local.encryption.enabled = encrypt
        if encrypt:
            if not passphrase:
                raise HTTPException(400, "passphrase required when encrypt=true")
            local.encryption.passphrase = passphrase
        job = run_job(script_path, tmp / "out", local)
        final = job.artifacts["final"].path
        return FileResponse(final, filename=final.name, media_type="application/octet-stream")

    return api
