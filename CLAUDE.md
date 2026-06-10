# CLAUDE.md

Guidance for AI assistants (and humans) working in this repository.

## What this is

**Digital Human Pipeline (DHP)** — an orchestrator that chains open-source
digital-human tooling into one batch-capable app. Given a `script.txt`, it
produces a finished short-form vertical video (and optionally an encrypted
`.dhp` container):

```
script.txt → TTS → forced alignment → lip-sync video → FFmpeg compose → mp4 [→ AES-GCM .dhp]
```

The defining design choice is that each stage is a **thin adapter that shells
out to upstream ML tooling** rather than importing heavy frameworks. The
orchestrator itself stays dependency-light (pydantic / typer / fastapi /
cryptography only); the GPU work runs in the upstream tools' own Python envs,
selected per-backend via a `python` config field.

## Repository layout

```
dhp/
  __init__.py        __version__ lives here ("0.1.0")
  __main__.py        `python -m dhp` entry → cli.main
  cli.py             Typer CLI: run / batch / decrypt / serve / app / fingerprint
  config.py          pydantic models + TOML loading (Config.load)
  job.py             Job / Artifact / Variation dataclasses + manifest
  pipeline.py        run_job() — the core orchestration loop (CLI path)
  batch.py           run_batch() — ThreadPoolExecutor over a folder of scripts
  crypto.py          AES-256-GCM .dhp file container (scrypt-derived keys)
  library.py         Asset library (avatars/voices/backgrounds/bgm) on disk
  jobs_store.py      In-memory job queue + single background worker (web path)
  app.py             FastAPI app: library CRUD, job submit/poll, diagnostics
  desktop.py         pywebview native window + embedded uvicorn + license gate
  license.py         RSA-PSS signed, AES-GCM wrapped license (.dhpl) + hardware fp
  setup_check.py     Startup environment checks (PyTorch/FFmpeg/fonts/repos)
  diagnose.py        Runtime GPU/CPU diagnostics ("why isn't the GPU moving?")
  stages/
    __init__.py      Stage registries (TTS/ALIGN/LIPSYNC/COMPOSE) + resolve()
    tts.py           cosyvoice2 / indextts2 / edge_tts adapters
    align.py         whisperx / aeneas forced-alignment adapters
    lipsync.py       musetalk / sadtalker / heygem adapters
    compose.py       ffmpeg adapter (chromakey/overlay bg, subtitles, endcard, BGM)
    _shell.py        run() — subprocess wrapper, raises RuntimeError on nonzero exit
    _whisperx_runner.py  WhisperX wrapper that patches PyTorch 2.6+ weights_only
  web/
    templates/index.html
    static/app.js, style.css
build/               Nuitka packaging + RSA keygen + license signing
tests/               pytest suite (77 tests, all stages mocked)
examples/scripts/    sample.txt / sample2.txt
dhp.example.toml     config template → copy to dhp.toml (gitignored)
INSTALL.md           RTX 5080 / Blackwell deployment guide
README.md            project overview + backend table
```

## Core architecture & data flow

1. **Job** (`job.py`) — created from a script path. Holds `script_text`, a
   `workdir`, an `out_dir`, a `Variation`, and an `artifacts` dict keyed by
   stage output (`"audio"`, `"subtitles"`, `"video"`, `"final"`). Each job gets
   a unique id `{epoch}-{uuid6}` and writes a `manifest.json`.
2. **Variation** — per-job choices (avatar / background / opening / bgm) picked
   to make each output structurally distinct so platform dedup filters don't
   flag duplicates. `fingerprint()` is a sha1 prefix of the choices; `batch.py`
   warns when two jobs collide.
3. **Stage registries** (`stages/__init__.py`) — each stage maps a backend name
   to a `"module:attr"` string, lazily imported by `resolve()`. A stage fn has
   the signature `(job: Job, cfg: Config) -> Artifact`. Stages read their input
   from `job.artifacts[...]` and stash output back via `job.stash()`.
4. **pipeline.run_job** is the CLI orchestration path; **app._run_record** is
   the web path (same stages, but reports per-stage progress/log lines to the
   `JobStore`). Keep these two in sync when changing the stage sequence.
5. **Encryption** — when enabled, the final mp4 is sealed in place to a `.dhp`
   sibling (`crypto.seal_inplace`) and the plaintext is unlinked.

### Adding a new backend

Drop a `(job, cfg) -> Artifact` function in the relevant `stages/*.py` module,
then register it in `stages/__init__.py`'s registry dict. Read backend-specific
options from `cfg.backend("<name>")` (returns the `[backends.<name>]` TOML
table). For GPU tools that live in their own venv, honor a `python` key so the
adapter shells out to the right interpreter (see `tts.cosyvoice2`).

## Conventions

- **Python 3.11+.** Uses `tomllib` (stdlib), `from __future__ import
  annotations` at the top of every module, PEP 604 unions (`X | None`), and
  `pathlib.Path` everywhere.
- **Comments and user-facing strings are bilingual.** Newer
  modules/UI/errors are written in **Chinese**; older core modules in English.
  Match the surrounding file. The product targets Chinese medical short-form
  video, so subtitles, fonts (Noto/Source Han CJK), and TTS default to zh.
- **Config is pydantic v2.** All settings flow through `Config` (see
  `config.py`). Don't read env vars or files ad hoc in stages — add a field.
  `DHP_PASSPHRASE` env overrides the encryption passphrase; `DHP_API_TOKEN`
  gates the web API; `DHP_PUBKEY_PEM` carries the license public key into the
  built binary.
- **Subprocess discipline.** Always go through `stages/_shell.run()` so failures
  raise `RuntimeError` with captured stdout/stderr tails. Never use `shell=True`
  with interpolated input.
- **Crypto invariants.** `.dhp` files: `DHP1` magic, the scrypt params + salt +
  nonce form the GCM AAD (tampering fails auth), fresh salt+nonce per file.
  `.dhpl` licenses: inner RSA-PSS signature is the real anti-forgery; the v2
  AES-GCM wrapper is only obfuscation. Don't weaken either.
- **No secrets in git.** `dhp.toml`, `*.dhp`, `build/keys/dhp_private.pem`,
  `out/`, `work/`, and build artifacts are gitignored. Never commit a
  passphrase or private key.

## Build / test / run

```bash
# install (orchestrator deps only; ML backends install separately — see INSTALL.md)
pip install -r requirements.txt

# configure
cp dhp.example.toml dhp.toml && $EDITOR dhp.toml

# run the test suite (all stages are mocked — no GPU/FFmpeg needed)
python -m pytest -q            # 77 tests

# CLI
dhp run examples/scripts/sample.txt --out out/
dhp batch examples/scripts/ --out out/ --workers 2 --encrypt
dhp decrypt out/<id>.mp4.dhp out/plain.mp4
dhp serve --port 8765          # FastAPI web UI (requires DHP_API_TOKEN)
dhp app                        # native desktop window (pywebview)
dhp fingerprint                # print hardware id for license requests

# package a signed desktop binary (see build/README.md)
python build/keygen.py
python build/build.py --pubkey build/keys/dhp_public.pem
```

Notes:
- The test suite has **no real model/FFmpeg dependency** — every stage is
  monkeypatched. Web tests need `fastapi`, `httpx`/testclient, `python-multipart`.
- `serve` refuses to start without `DHP_API_TOKEN`; the desktop app generates
  and persists a token under the per-user config dir automatically.
- There is no linter/formatter config checked in and no CI workflow. Keep
  changes idiomatic to the surrounding code; run pytest before pushing.

## Things to watch out for

- **Two orchestration paths.** `pipeline.run_job` (CLI) and `app._run_record`
  (web) duplicate the stage sequence. A change to staging logic usually needs
  both.
- **WhisperX + PyTorch 2.6.** `_whisperx_runner.py` exists solely to work around
  `weights_only=True` rejecting pyannote/OmegaConf checkpoints. WhisperX is
  always launched through this wrapper, not its CLI directly.
- **In-memory job queue.** `JobStore` runs one background worker (GPU is
  serial) and loses all state on restart — acceptable for a single-machine tool.
- **Voice assets are coerced to 16 kHz mono WAV** on upload (CosyVoice2 won't
  take mp3); this needs FFmpeg on PATH.
- **Hardware-bound licenses.** A `.dhpl` is signed for one machine fingerprint;
  copying it elsewhere fails verification by design.

## Git workflow for this environment

Active development branch: **`claude/claude-md-docs-1cx048`**. Commit with clear
messages and push with `git push -u origin <branch>`. Do **not** open a PR
unless explicitly asked.
