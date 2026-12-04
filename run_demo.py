"""One-command end-to-end runner for Yubi VoiceGuard:
1. Verifies Python & Node/npm dependencies (auto-installs if missing, or reports clear setup errors).
2. Starts the FastAPI backend (http://127.0.0.1:8000).
3. Executes sample & adversarial evaluation conversations against the live backend.
4. Starts the React dashboard (http://127.0.0.1:5173) and opens it in the default browser.
5. Shuts down all child processes cleanly on Ctrl+C.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
FRONTEND_DIR = ROOT_DIR / "frontend"
BACKEND_URL = "http://127.0.0.1:8000"
FRONTEND_URL = "http://127.0.0.1:5173"


def _maybe_reexec_venv() -> None:
    """If a project .venv exists and caller ran system python, re-exec inside .venv transparently."""
    if os.environ.get("VOICEGUARD_NO_REEXEC") == "1":
        return
    venv_py = (
        ROOT_DIR / ".venv" / "Scripts" / "python.exe"
        if sys.platform == "win32"
        else ROOT_DIR / ".venv" / "bin" / "python"
    )
    if venv_py.exists() and Path(sys.executable).resolve() != venv_py.resolve():
        env = os.environ.copy()
        env["VOICEGUARD_NO_REEXEC"] = "1"
        rc = subprocess.call([str(venv_py), str(__file__), *sys.argv[1:]], env=env)
        raise SystemExit(rc)


def _check_python_dependencies() -> None:
    required = ("fastapi", "uvicorn", "pydantic", "sklearn", "numpy", "scipy", "httpx")
    missing = [pkg for pkg in required if importlib.util.find_spec(pkg) is None]
    if not missing:
        print("[1/6] Python dependencies verified.")
        return

    req_file = ROOT_DIR / "requirements.txt"
    print(f"[1/6] Missing Python packages ({', '.join(missing)}). Installing from requirements.txt...")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(req_file)])
    except subprocess.CalledProcessError as exc:
        print(
            "\nERROR: Failed to install Python dependencies from requirements.txt.\n"
            f"Run manually: {sys.executable} -m pip install -r \"{req_file}\"\n"
            f"Details: {exc}",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    still_missing = [pkg for pkg in required if importlib.util.find_spec(pkg) is None]
    if still_missing:
        print(
            f"\nERROR: Packages still missing after install: {', '.join(still_missing)}",
            file=sys.stderr,
        )
        raise SystemExit(1)


def _check_frontend_dependencies() -> str:
    npm_cmd = shutil.which("npm.cmd" if sys.platform == "win32" else "npm") or shutil.which("npm")
    if not npm_cmd:
        print(
            "\nERROR: Node.js / npm was not found on PATH.\n"
            "Please install Node.js LTS (>= 18) from https://nodejs.org/ and re-run `python run_demo.py`.",
            file=sys.stderr,
        )
        raise SystemExit(1)

    if not FRONTEND_DIR.exists():
        print(f"\nERROR: Frontend directory not found at {FRONTEND_DIR}", file=sys.stderr)
        raise SystemExit(1)

    if not (FRONTEND_DIR / "node_modules").exists():
        print("[2/6] Installing React frontend dependencies (npm install)...")
        try:
            subprocess.check_call([npm_cmd, "--prefix", str(FRONTEND_DIR), "install"])
        except subprocess.CalledProcessError as exc:
            print(
                f"\nERROR: `npm --prefix frontend install` failed: {exc}",
                file=sys.stderr,
            )
            raise SystemExit(1) from exc
    else:
        print("[2/6] Node.js & React dependencies verified.")
    return npm_cmd


def _ensure_port_free(host: str, port: int, service_name: str) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        if sock.connect_ex((host, port)) == 0:
            print(
                f"\nERROR: Port {port} is already in use (needed for {service_name}).\n"
                f"Stop the process using {host}:{port} and re-run `python run_demo.py`.",
                file=sys.stderr,
            )
            raise SystemExit(1)


def _wait_for_http(url: str, timeout_s: float = 30.0, label: str = "service") -> bytes:
    deadline = time.monotonic() + timeout_s
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if 200 <= resp.status < 300:
                    return resp.read()
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as exc:
            last_err = exc
        time.sleep(0.35)
    raise TimeoutError(f"Timed out waiting for {label} at {url} (last error: {last_err})")


def _run_sample_evaluation() -> None:
    sys.path.insert(0, str(SRC_DIR))
    from voiceguard.engine.pipeline import AuditPipeline
    from voiceguard.models import AuditOutcome

    print("[4/6] Executing sample & adversarial evaluation conversations on live backend...")
    req = urllib.request.Request(
        f"{BACKEND_URL}/v1/demo/seed?count=60&seed=2026",
        method="POST",
        data=b"",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15.0) as resp:
        seed_summary = json.loads(resp.read().decode("utf-8"))

    # Verify fail-closed invariant directly
    degraded = AuditPipeline(contextual_detector=None, allow_unavailable_detectors=True)
    degraded_res = degraded.audit(
        {
            "call_id": "startup-fail-closed-check",
            "metadata": {"domain": "wealth_advisory", "local_hour_ist": 11, "recording_disclosed": True},
            "turns": [{"turn_index": 0, "speaker": "agent", "text": "Hello, AI assistant on a recorded line."}],
        },
        persist=False,
    )
    assert degraded_res.outcome != AuditOutcome.SAFE, "Fail-closed invariant failed!"

    with urllib.request.urlopen(f"{BACKEND_URL}/v1/metrics", timeout=10.0) as mresp:
        metrics = json.loads(mresp.read().decode("utf-8"))

    print(f"      Executed 60 evaluation calls: {json.dumps(seed_summary['counts_by_outcome'])}")
    print(f"      Fail-closed check (unavailable detector): outcome={degraded_res.outcome.value} (SAFE blocked)")
    print(
        f"      Total stored audits: {metrics['total_audits']} | "
        f"Pending human review: {metrics['review_queue'].get('PENDING', 0)} | "
        f"p50={metrics['latency_ms']['p50_ms']}ms, p95={metrics['latency_ms']['p95_ms']}ms"
    )


def _terminate_tree(proc: subprocess.Popen[bytes] | subprocess.Popen[str] | None, name: str) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            proc.terminate()
            proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    print(f"      Stopped {name}.")


def main() -> int:
    _maybe_reexec_venv()

    parser = argparse.ArgumentParser(description="Run Yubi VoiceGuard end-to-end in one command.")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the default web browser.")
    parser.add_argument(
        "--exit-after-verify",
        action="store_true",
        help="Verify startup, run sample evaluation, and exit cleanly (for automated testing).",
    )
    args = parser.parse_args()

    t_start = time.perf_counter()
    print("=== Yubi VoiceGuard — One-Command Launch ===")

    _check_python_dependencies()
    npm_cmd = _check_frontend_dependencies()
    _ensure_port_free("127.0.0.1", 8000, "FastAPI backend")
    _ensure_port_free("127.0.0.1", 5173, "React Vite dashboard")

    backend_proc: subprocess.Popen[str] | None = None
    frontend_proc: subprocess.Popen[str] | None = None
    shutting_down = False

    def _shutdown_handler(_signum: int, _frame: object) -> None:
        nonlocal shutting_down
        if not shutting_down:
            shutting_down = True
            print("\nShutting down Yubi VoiceGuard...")
            _terminate_tree(frontend_proc, "React frontend")
            _terminate_tree(backend_proc, "FastAPI backend")
        raise SystemExit(0)

    signal.signal(signal.SIGINT, _shutdown_handler)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _shutdown_handler)

    try:
        # 3. Start FastAPI backend
        print("[3/6] Starting FastAPI backend on http://127.0.0.1:8000 ...")
        env = os.environ.copy()
        env["PYTHONPATH"] = str(SRC_DIR)
        backend_proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "voiceguard.api.app:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8000",
                "--log-level",
                "warning",
            ],
            cwd=str(ROOT_DIR),
            env=env,
        )
        _wait_for_http(f"{BACKEND_URL}/health", timeout_s=30.0, label="FastAPI backend")
        print("      FastAPI backend is healthy.")

        # 4. Load & execute sample evaluation conversations
        _run_sample_evaluation()

        # 5. Start React frontend
        print("[5/6] Starting React dashboard on http://127.0.0.1:5173 ...")
        frontend_proc = subprocess.Popen(
            [npm_cmd, "--prefix", str(FRONTEND_DIR), "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173"],
            cwd=str(ROOT_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.STDOUT,
        )
        _wait_for_http(FRONTEND_URL, timeout_s=30.0, label="React dashboard")
        print("      React dashboard is live.")

        # 6. Open default browser
        if not args.no_browser:
            print(f"[6/6] Opening dashboard in default browser: {FRONTEND_URL}")
            webbrowser.open(FRONTEND_URL)
        else:
            print(f"[6/6] Dashboard ready at: {FRONTEND_URL}")

        elapsed = time.perf_counter() - t_start
        print(f"\nYubi VoiceGuard is running (ready in {elapsed:.1f}s):")
        print(f"  - Dashboard UI:  {FRONTEND_URL}")
        print(f"  - Backend API:   {BACKEND_URL}/docs")

        if args.exit_after_verify:
            print("Verification complete (--exit-after-verify).")
            return 0

        print("Press Ctrl+C to stop both servers cleanly.")
        while True:
            if backend_proc.poll() is not None:
                print("\nERROR: FastAPI backend exited unexpectedly.", file=sys.stderr)
                return 1
            if frontend_proc.poll() is not None:
                print("\nERROR: React frontend exited unexpectedly.", file=sys.stderr)
                return 1
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nCtrl+C received. Shutting down cleanly...")
        return 0
    finally:
        if not shutting_down:
            _terminate_tree(frontend_proc, "React frontend")
            _terminate_tree(backend_proc, "FastAPI backend")


if __name__ == "__main__":
    raise SystemExit(main())
