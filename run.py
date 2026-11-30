"""Start everything with one command: ``python run.py``.

1. Builds the storage (SQLite stock base + Chroma RAG index) if it is missing,
   empty or left by a failed build.
2. Starts the API with the agent and the RAG (FastAPI, http://localhost:8000).
3. Waits until the API is ready (the embedding model is loaded), then starts the
   page (Streamlit, http://localhost:8501) on another port.

Ctrl+C stops both. Options: ``--rebuild``, ``--offline`` (no LLM), ``--api-port``,
``--ui-port``, ``--api-only``, ``--host``, ``--seed``. Both servers listen only on this machine
(``127.0.0.1``) unless ``--host`` names another address: ``--host 0.0.0.0`` opens them
to the network.

Each setting comes from, in this order: a command-line option, a variable exported in the
shell, the repository's ``.env`` (loaded before anything is read), then the default. So
``API_PORT``, ``UI_PORT``, ``DATA_DIR``, ``STORAGE_DIR`` and ``ADMIN_PASSWORD`` work the same
written in ``.env`` or exported. ``--seed`` always runs the benchmark seed: ``DATA_DIR=data``
and ``STORAGE_DIR=storage``, whatever the shell or ``.env`` say.
"""
from __future__ import annotations

import argparse
import ipaddress
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from src.infra.config import load_env_file, load_settings

ROOT = Path(__file__).resolve().parent
PAGE_WAIT_SECONDS = 60
"""How long ``run.py`` waits for the page before it says so and keeps running."""


def storage_ready() -> bool:
    from src.infra import build

    return build.storage_ready(load_settings())


def is_loopback(host: str) -> bool:
    """Whether only this machine can reach a server listening on ``host``."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def url_host(host: str) -> str:
    """The host run.py reaches its own servers at when they listen on ``host``.

    ``localhost`` for this machine and for every address (``0.0.0.0``, ``::``). A server bound
    to one specific address answers only there, so that address is used as given.
    """
    if is_loopback(host) or host in ("0.0.0.0", "::"):
        return "localhost"
    return f"[{host}]" if ":" in host else host


def admin_password_set() -> bool:
    """Whether the API will ask for a password: ``ADMIN_PASSWORD`` as its process will see it.

    ``main`` loads ``.env`` first, so the file's value is already in ``os.environ``. An exported
    value wins, even an empty one, because loading ``.env`` never overrides it.
    """
    return bool(os.environ.get("ADMIN_PASSWORD"))


def wait_until_ready(url: str, process: subprocess.Popen, seconds: int) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if process.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(url, timeout=3) as response:
                if response.status == 200:
                    return True
        except OSError:
            time.sleep(1.5)
    return False


def stop(processes: list[subprocess.Popen]) -> None:
    for process in processes:
        if process.poll() is None:
            process.terminate()
    for process in processes:
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


def main(argv: list[str] | None = None) -> int:
    """Start the storage, the API and the page; return the exit code.

    ``.env`` is loaded before the options are parsed, so the port defaults and the dataset see
    it. The dataset is ``DATA_DIR`` from the shell or ``.env``, else the full installation catalog
    (data/full/); the storage follows it unless ``STORAGE_DIR`` is set (``src/infra/config.py``),
    so each dataset runs on its own generated storage. ``--seed`` sets both to the benchmark
    seed (data/ and storage/). A blank port or ``DATA_DIR`` falls back to the default.
    """
    load_env_file()
    parser = argparse.ArgumentParser(description="Start the outfit assistant: API (agent + RAG) and page.")
    parser.add_argument("--api-port", type=int, default=os.environ.get("API_PORT") or "8000",
                        help="API port (default: API_PORT, else 8000)")
    parser.add_argument("--ui-port", type=int, default=os.environ.get("UI_PORT") or "8501",
                        help="page port (default: UI_PORT, else 8501)")
    parser.add_argument("--rebuild", action="store_true", help="rebuild the stock base and the RAG index first")
    parser.add_argument("--offline", action="store_true", help="never call the LLM (AGENT_LLM=off)")
    parser.add_argument("--api-only", action="store_true", help="start only the API")
    parser.add_argument("--host", default="127.0.0.1",
                        help="address the API and the page listen on (0.0.0.0 opens them to the network)")
    parser.add_argument("--seed", action="store_true",
                        help="use the 17-product benchmark seed (data/) instead of the full catalog (data/full/)")
    args = parser.parse_args(argv)
    if not is_loopback(args.host) and not admin_password_set():
        print(f"✘ --host {args.host} opens the API and the page to the network, but ADMIN_PASSWORD is not set: "
              "anyone who reaches them could change the catalog and the prompts. "
              "Set ADMIN_PASSWORD in .env, or leave --host at 127.0.0.1.", file=sys.stderr)
        return 2

    if args.seed:
        os.environ.update(DATA_DIR="data", STORAGE_DIR="storage")
    else:
        os.environ["DATA_DIR"] = os.environ.get("DATA_DIR") or "data/full"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    if args.offline:
        env["AGENT_LLM"] = "off"

    if args.rebuild or not storage_ready():
        print("» Building the stock base and the RAG index (python -m src.infra.build)…", flush=True)
        subprocess.run([sys.executable, "-m", "src.infra.build"], cwd=ROOT, env=env, check=True)

    reach = url_host(args.host)
    api_url = f"http://{reach}:{args.api_port}"
    processes: list[subprocess.Popen] = []
    signal.signal(signal.SIGTERM, lambda *_: (stop(processes), sys.exit(0)))
    try:
        print(f"» Starting the API (agent + RAG) on {api_url} …", flush=True)
        api = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "src.api.server:app", "--host", args.host,
             "--port", str(args.api_port), "--log-level", "warning"],
            cwd=ROOT, env=env,
        )
        processes.append(api)
        if not wait_until_ready(f"{api_url}/health", api, seconds=300):
            print("✘ The API did not start: see the error above.", file=sys.stderr)
            stop(processes)
            return 1
        print(f"✔ API ready: {api_url}", flush=True)

        if not args.api_only:
            ui_env = {**env, "API_URL": api_url}
            ui = subprocess.Popen(
                [sys.executable, "-m", "streamlit", "run", str(ROOT / "src" / "ui" / "main.py"),
                 "--server.port", str(args.ui_port), "--server.address", args.host, "--server.headless", "true",
                 "--browser.gatherUsageStats", "false", "--client.toolbarMode", "minimal"],
                cwd=ROOT, env=ui_env,
            )
            processes.append(ui)
            if wait_until_ready(f"http://{reach}:{args.ui_port}/_stcore/health", ui, seconds=PAGE_WAIT_SECONDS):
                print(f"✔ Page ready: http://{reach}:{args.ui_port}", flush=True)
            elif ui.poll() is None:
                print(f"⚠ The page did not answer within {PAGE_WAIT_SECONDS} seconds; it may still be loading. "
                      f"Try http://{reach}:{args.ui_port} in a moment.", file=sys.stderr, flush=True)
        print("Ctrl+C to stop.", flush=True)

        while all(p.poll() is None for p in processes):
            time.sleep(1)
        print("✘ A process stopped; shutting down the rest.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopping…", flush=True)
        return 0
    finally:
        stop(processes)


if __name__ == "__main__":
    raise SystemExit(main())
