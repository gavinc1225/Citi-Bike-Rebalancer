"""Cross-platform task runner: python tasks.py setup | data | dev | test."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"


def tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        sys.exit(f"`{name}` not found on PATH; see README.md prerequisites")
    return path


def run(args: list[str], cwd: Path) -> None:
    subprocess.run(args, cwd=cwd, check=True)


def setup() -> None:
    run([tool("uv"), "sync"], BACKEND)
    if FRONTEND.exists():
        run([tool("npm"), "install"], FRONTEND)


def data() -> None:
    run([tool("uv"), "run", "python", "-m", "pipeline.build"], BACKEND)
    run([tool("uv"), "run", "python", "-m", "pipeline.history_build"], BACKEND)  # newest trip month -> 15-minute history


def audit() -> None:
    run([tool("uv"), "run", "python", "-m", "app.audit_report"], BACKEND)


def collect() -> None:
    run([tool("uv"), "run", "python", "-m", "app.collector"], BACKEND)


def test() -> None:
    run([tool("uv"), "run", "pytest", "-q"], BACKEND)


def dev() -> None:
    procs = [
        subprocess.Popen(
            [tool("uv"), "run", "uvicorn", "app.main:app", "--reload", "--port", "8000"], cwd=BACKEND
        ),
    ]
    procs.append(subprocess.Popen([tool("uv"), "run", "python", "-m", "app.collector"], cwd=BACKEND))  # records the feed: powers pace
    if FRONTEND.exists():
        procs.append(subprocess.Popen([tool("npm"), "run", "dev"], cwd=FRONTEND))
    print("backend  http://localhost:8000/docs\nfrontend http://localhost:5173\ncollector recording the live feed to data/live.sqlite")
    try:
        for p in procs:
            p.wait()
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            stop_tree(p)


def stop_tree(proc: subprocess.Popen) -> None:
    """Stop a process and its children (uvicorn --reload spawns a worker that would keep :8000)."""
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.terminate()


TASKS = {"setup": setup, "data": data, "dev": dev, "test": test, "audit": audit, "collect": collect}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in TASKS:
        sys.exit(f"usage: python tasks.py {{{'|'.join(TASKS)}}}")
    TASKS[sys.argv[1]]()
