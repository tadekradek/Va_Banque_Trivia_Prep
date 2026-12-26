import os
from pathlib import Path
import json
import secrets
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen
from uuid import uuid4

from dotenv import load_dotenv


PROJECT_DIR = Path(__file__).resolve().parent
VENV_PYTHON = PROJECT_DIR / ".venv" / (
    "Scripts/python.exe" if os.name == "nt" else "bin/python"
)
if not VENV_PYTHON.is_file():
    VENV_PYTHON = PROJECT_DIR.parent / ".venv" / (
        "Scripts/python.exe" if os.name == "nt" else "bin/python"
    )


def _stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _wait_for_backend(
    process: subprocess.Popen[bytes],
    api_port: int,
    app_run_id: str,
) -> None:
    health_url = f"http://127.0.0.1:{api_port}/health"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(
                "The Vabanque API server exited before becoming ready."
            )
        try:
            with urlopen(health_url, timeout=1) as response:
                body = json.loads(response.read().decode("utf-8"))
            if body.get("app_run_id") == app_run_id:
                return
        except (OSError, URLError, json.JSONDecodeError):
            time.sleep(0.25)
    raise RuntimeError("The Vabanque API server did not become ready in time.")


def _run_application() -> int:
    if VENV_PYTHON.is_file() and Path(sys.executable).resolve() != VENV_PYTHON.resolve():
        subprocess.run(
            [str(VENV_PYTHON), str(Path(__file__).resolve())],
            cwd=PROJECT_DIR,
            check=True,
        )
        return 0

    if sys.version_info[:2] != (3, 14):
        raise SystemExit("This project requires Python 3.14. Run: py -3.14 -m venv .venv")

    load_dotenv(PROJECT_DIR / ".env", override=True)
    load_dotenv(PROJECT_DIR.parent / ".env", override=True)
    environment = os.environ.copy()
    app_run_id = uuid4().hex
    environment["VABANQUE_APP_RUN_ID"] = app_run_id
    environment["VABANQUE_HOST_TOKEN"] = (
        environment.get("VABANQUE_HOST_TOKEN") or secrets.token_urlsafe(32)
    )
    api_host = environment.get("VABANQUE_API_HOST", "0.0.0.0")
    api_port = int(environment.get("VABANQUE_API_PORT", "8765"))
    environment.setdefault("VABANQUE_API_URL", f"http://127.0.0.1:{api_port}")
    environment.setdefault(
        "VABANQUE_DISPLAY_BASE_URL",
        f"http://localhost:{api_port}",
    )

    api_process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "features.vabanque_game.api:app",
            "--host",
            api_host,
            "--port",
            str(api_port),
        ],
        cwd=PROJECT_DIR,
        env=environment,
    )
    try:
        _wait_for_backend(api_process, api_port, app_run_id)
        streamlit_process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "streamlit",
                "run",
                str(PROJECT_DIR / "app.py"),
            ],
            cwd=PROJECT_DIR,
            env=environment,
        )
        try:
            return streamlit_process.wait()
        except KeyboardInterrupt:
            return 0
        finally:
            _stop_process(streamlit_process) 
    finally:
        _stop_process(api_process)


if __name__ == "__main__":
    raise SystemExit(_run_application())

