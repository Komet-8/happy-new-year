from __future__ import annotations

import getpass
import logging
from pathlib import Path

import typer
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from . import __version__
from .batch import run_batch
from .config import Config
from .crypto import ScryptParams, decrypt_file
from .pipeline import run_job

app = typer.Typer(add_completion=False, no_args_is_help=True)
console = Console()


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(message)s",
        handlers=[RichHandler(console=console, show_time=False, show_path=False)],
    )


def _load(cfg_path: Path | None, encrypt: bool) -> Config:
    cfg = Config.load(cfg_path)
    if encrypt:
        cfg.encryption.enabled = True
    if cfg.encryption.enabled and not cfg.encryption.passphrase:
        cfg.encryption.passphrase = getpass.getpass("DHP passphrase: ")
    return cfg


@app.callback(invoke_without_command=True)
def _root(
    ctx: typer.Context,
    version: bool = typer.Option(False, "--version"),
) -> None:
    if version:
        console.print(f"dhp {__version__}")
        raise typer.Exit()
    if ctx.invoked_subcommand is None:
        console.print(ctx.get_help())
        raise typer.Exit()


@app.command()
def run(
    script: Path = typer.Argument(..., exists=True, readable=True),
    out: Path = typer.Option(Path("out"), "--out", "-o"),
    config: Path = typer.Option(None, "--config", "-c"),
    encrypt: bool = typer.Option(False, "--encrypt/--no-encrypt"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Render a single script into a digital-human video."""
    _setup_logging(verbose)
    cfg = _load(config, encrypt)
    job = run_job(script, out, cfg)
    console.print(f"[green]done[/] -> {job.artifacts['final'].path}")


@app.command()
def batch(
    src: Path = typer.Argument(..., exists=True),
    out: Path = typer.Option(Path("out"), "--out", "-o"),
    config: Path = typer.Option(None, "--config", "-c"),
    encrypt: bool = typer.Option(False, "--encrypt/--no-encrypt"),
    workers: int = typer.Option(None, "--workers", "-w"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
) -> None:
    """Process a folder of scripts in parallel."""
    _setup_logging(verbose)
    cfg = _load(config, encrypt)
    if workers:
        cfg.batch.workers = workers
    jobs = run_batch(src, out, cfg)
    table = Table(title=f"{len(jobs)} jobs")
    table.add_column("id"); table.add_column("script"); table.add_column("variation")
    table.add_column("output")
    for j in jobs:
        table.add_row(j.id, j.script_path.name, j.variation.fingerprint(),
                      str(j.artifacts["final"].path))
    console.print(table)


@app.command()
def decrypt(
    src: Path = typer.Argument(..., exists=True),
    out: Path = typer.Argument(...),
    config: Path = typer.Option(None, "--config", "-c"),
) -> None:
    """Decrypt a .dhp sealed video to plain mp4."""
    cfg = _load(config, encrypt=True)
    decrypt_file(src, out, cfg.encryption.passphrase)
    console.print(f"[green]decrypted[/] -> {out}")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1"),
    port: int = typer.Option(8765),
    config: Path = typer.Option(None, "--config", "-c"),
    encrypt: bool = typer.Option(False, "--encrypt/--no-encrypt"),
) -> None:
    """Run a small browser UI for non-CLI use."""
    import uvicorn

    from .app import build_app

    cfg = _load(config, encrypt)
    uvicorn.run(build_app(cfg), host=host, port=port, log_level="info")


@app.command(name="app")
def app_cmd(
    config: Path = typer.Option(None, "--config", "-c"),
    license_file: Path = typer.Option(None, "--license"),
) -> None:
    """启动桌面 App（原生窗口）。"""
    from .desktop import run_desktop

    cfg = _load(config, encrypt=False)
    # 构建时若启用 license，公钥会通过环境变量编进 binary；运行期读 env 即可
    import os as _os
    pk = _os.environ.get("DHP_PUBKEY_PEM", "").encode() or None
    run_desktop(cfg, public_key_pem=pk, license_path=str(license_file) if license_file else None)


@app.command()
def fingerprint() -> None:
    """打印本机硬件指纹，用来申请 license。"""
    from .license import fingerprint as fp
    console.print(fp())


def main() -> None:
    app()


if __name__ == "__main__":
    main()
