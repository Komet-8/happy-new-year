# Digital Human Pipeline (DHP)

An end-to-end orchestrator that chains open-source digital human tooling into
a single batch-capable app:

```
script.txt ──► TTS (CosyVoice2 / IndexTTS2)
            │
            ├──► forced alignment (WhisperX / aeneas)   # uses your script,
            │                                            # no ASR errors
            │
            ├──► lip-sync video (MuseTalk / SadTalker / HeyGem)
            │
            └──► FFmpeg compose (burn subtitles + end card) ──► mp4
                                                                │
                                                                └─► AES-GCM
                                                                    encrypted
                                                                    .dhp file
```

Each stage is a thin adapter so you can swap backends (CosyVoice2 ↔ IndexTTS2,
WhisperX ↔ aeneas, MuseTalk ↔ HeyGem) without touching the orchestrator.

## Why this design

- **Forced alignment, not ASR.** You already have the script — running it
  through Whisper just introduces transcription errors on medical terminology.
  WhisperX/aeneas take your original text + the generated audio and emit
  precise per-character timing, which is both faster and 100% accurate.
- **Decoupled render queue.** Avatar rendering is the bottleneck; the pipeline
  writes a job manifest so you can run TTS + alignment during the day and
  queue the GPU-heavy MuseTalk passes overnight on a DGX Spark.
- **Encryption at rest.** Every intermediate (wav, srt, mp4) and the final
  deliverable is sealed with AES-256-GCM. Keys are derived per-project from
  a passphrase via scrypt; no plaintext leaks to disk once `--encrypt` is on.
- **Variation manifest.** Batch mode records the avatar, opening line,
  background, and BGM choice for every output so you can audit duplicates
  before upload — platform dedup filters will flag identical templates.

## Quick start

```bash
pip install -r requirements.txt
# point dhp at your local model checkouts
cp dhp.example.toml dhp.toml
$EDITOR dhp.toml

# single script
dhp run examples/scripts/sample.txt --out out/

# batch a folder
dhp batch examples/scripts/ --out out/ --workers 2 --encrypt

# small web UI for non-CLI use
dhp serve --port 8765
```

## Backends

| Stage     | Default     | Alternatives                            |
|-----------|-------------|-----------------------------------------|
| TTS       | CosyVoice2  | IndexTTS2, edge-tts (fallback)          |
| Align     | WhisperX    | aeneas, MFA                             |
| Lip-sync  | MuseTalk    | SadTalker, EchoMimic V2, HeyGem, AIGCPanel |
| Compose   | FFmpeg      | —                                       |

Each adapter lives in `dhp/stages/` and exposes a `run(job, ctx) -> Artifact`
interface. To add a new backend, drop a module in there and register it in
`dhp/stages/__init__.py`.
