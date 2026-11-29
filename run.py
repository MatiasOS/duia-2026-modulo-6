"""Start everything with one command: ``python run.py``.

1. Builds the storage (SQLite stock base + Chroma RAG index) if it is missing,
   empty or left by a failed build.
2. Starts the API with the agent and the RAG (FastAPI, http://localhost:8000).
3. Waits until the API is ready (the embedding model is loaded), then starts the
   page (Streamlit, http://localhost:8501) on another port.

Ctrl+C stops both. Options: ``--rebuild``, ``--offline`` (no LLM), ``--api-port``,
``--ui-port``, ``--api-only``, ``--host``. Both servers listen only on this machine
(``127.0.0.1``) unless ``--host`` names another address: ``--host 0.0.0.0`` opens them
to the network.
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

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent
ENV_FILE = ROOT / ".env"
"""The ``.env`` the API process loads when it starts (``src/infra/config.py``)."""


def storage_ready() -> bool:
    sys.path.insert(0, str(ROOT))
    from src.infra import build
    from src.infra.config import load_settings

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

    An exported value wins, even an empty one, because ``load_dotenv`` never overrides it;
    otherwise the value in ``ENV_FILE``. It reads ``.env`` without loading it into ``os.environ``.
    """
    if "ADMIN_PASSWORD" in os.environ:
        return bool(os.environ["ADMIN_PASSWORD"])
    return bool(dotenv_values(ENV_FILE).get("ADMIN_PASSWORD"))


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

    The full installation catalog (data/full/) is the default, each dataset with its own
    generated storage; ``--seed`` uses the benchmark seed (data/).
    """
    parser = argparse.ArgumentParser(description="Start the outfit assistant: API (agent + RAG) and page.")
    parser.add_argument("--api-port", type=int, default=int(os.environ.get("API_PORT", 8000)))
    parser.add_argument("--ui-port", type=int, default=int(os.environ.get("UI_PORT", 8501)))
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
        os.environ.setdefault("DATA_DIR", "data")
        os.environ.setdefault("STORAGE_DIR", "storage")
    else:
        os.environ.setdefault("DATA_DIR", "data/full")
        os.environ.setdefault("STORAGE_DIR", "storage/full")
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
            if wait_until_ready(f"http://{reach}:{args.ui_port}/_stcore/health", ui, seconds=60):
                print(f"✔ Page ready: http://{reach}:{args.ui_port}", flush=True)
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
