"""Start Incident Copilot on Azure App Service (the web app's startup command).

    python deploy/azure_start.py

One web app runs all four services. The three agents listen only on 127.0.0.1 inside the app, so the
orchestrator is the only public endpoint (it also serves the built website). Each service gets its own
settings from App Settings with a prefix, because some setting names are shared between services:

    ORCH__AZURE_AI_ENDPOINT   -> the orchestrator sees AZURE_AI_ENDPOINT
    DOCS__AZURE_AI_ENDPOINT   -> the docs agent sees AZURE_AI_ENDPOINT
    LOGS__FOUNDRY_PROJECT_ENDPOINT, CODE__FOUNDRY_PROJECT_ENDPOINT, ...

Settings without a prefix (for example INCIDENTS_WORKSPACE_ID) are given to every service. Azure sign-in
uses the web app's managed identity through DefaultAzureCredential, so no keys are needed for Entra
resources. deploy/appsettings_from_env.py builds the prefixed settings from your local .env files.
Output from every service goes to the App Service log stream, one prefixed line at a time.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREFIXES = {"orchestrator": "ORCH__", "logs": "LOGS__", "docs": "DOCS__", "code": "CODE__"}
AGENTS = {   # name: (module, working folder, internal port)
    "logs": ("orchestrator_service:app", ROOT / "logs_agent", 8101),
    "docs": ("docs_agent.service:app", ROOT, 8102),
    "code": ("code_agent.service:app", ROOT, 8103),
}


def public_port(environ) -> int:
    """App Service sends traffic to the port in PORT / WEBSITES_PORT, 8000 by default for Python."""
    return int(environ.get("PORT") or environ.get("WEBSITES_PORT") or 8000)


def service_env(name: str, environ) -> dict[str, str]:
    """Shared settings, plus this service's prefixed settings with the prefix removed."""
    prefix = PREFIXES[name]
    shared = {key: value for key, value in environ.items() if not key.startswith(tuple(PREFIXES.values()))}
    own = {key[len(prefix):]: value for key, value in environ.items() if key.startswith(prefix)}
    env = {**shared, **own}
    if name == "orchestrator":
        env["ORCHESTRATOR_MODE"] = "remote"
        for agent, (_, _, port) in AGENTS.items():
            env[f"{agent.upper()}_AGENT_URL"] = f"http://127.0.0.1:{port}/agents/{agent}/run"
        if environ.get("WEBSITE_SITE_NAME"):
            # /home is the app's persistent storage; the code folder is replaced on every deployment.
            env.setdefault("ACCURACY_DB_PATH", "/home/data/accuracy.sqlite3")
    return env


def commands(environ) -> list[tuple[str, list[str], Path]]:
    """(name, command, working folder) for each service; the orchestrator last."""
    run = [sys.executable, "-m", "uvicorn"]
    out = [(name, run + [module, "--host", "127.0.0.1", "--port", str(port)], cwd)
           for name, (module, cwd, port) in AGENTS.items()]
    out.append(("orchestrator", run + ["main:app", "--host", "0.0.0.0", "--port", str(public_port(environ)),
                                       "--proxy-headers", "--forwarded-allow-ips", "*"], ROOT / "orchestrator"))
    return out


def _pump(name: str, stream) -> None:
    for line in iter(stream.readline, ""):
        sys.stdout.write(f"[{name}] {line}")
        sys.stdout.flush()


def main() -> int:
    environ = dict(os.environ)
    db = service_env("orchestrator", environ).get("ACCURACY_DB_PATH")
    if db:
        Path(db).parent.mkdir(parents=True, exist_ok=True)
    processes: list[tuple[str, subprocess.Popen]] = []
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True
        for _, process in processes:
            if process.poll() is None:
                process.terminate()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    for name, command, cwd in commands(environ):
        process = subprocess.Popen(command, cwd=cwd, env=service_env(name, environ), stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, bufsize=1)
        processes.append((name, process))
        threading.Thread(target=_pump, args=(name, process.stdout), daemon=True).start()
        print(f"[start] {name}: {' '.join(command[2:])}", flush=True)
    # If any service stops, stop the rest and exit, so App Service restarts the whole app.
    while not stopping:
        for name, process in processes:
            if process.poll() is not None:
                print(f"[start] {name} exited with code {process.returncode}; stopping the other services.", flush=True)
                stop()
                break
        time.sleep(1)
    for _, process in processes:
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
    return 1 if any(process.returncode not in (0, -signal.SIGTERM) for _, process in processes) else 0


if __name__ == "__main__":
    sys.exit(main())
