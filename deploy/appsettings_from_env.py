"""Turn your four local .env files into App Settings for the Azure web app.

    python deploy/appsettings_from_env.py            # writes deploy/out/appsettings.json
    az webapp config appsettings set -g <group> -n <app> --settings "@deploy/out/appsettings.json"

Each service's settings get its prefix (ORCH__, LOGS__, DOCS__, CODE__; see deploy/azure_start.py), so
services that use the same setting name keep their own values. Settings that only make sense on your
computer are left out: the agent URLs and ORCHESTRATOR_MODE (the startup script sets them). Values are
never printed. The output file contains your keys: delete it after running the command above. It is in
deploy/out/, which git ignores.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {"ORCH__": ROOT / "orchestrator" / ".env", "LOGS__": ROOT / "logs_agent" / ".env",
           "DOCS__": ROOT / "docs_agent" / ".env", "CODE__": ROOT / "code_agent" / ".env"}
SET_BY_STARTUP = {"ORCHESTRATOR_MODE", "LOGS_AGENT_URL", "DOCS_AGENT_URL", "CODE_AGENT_URL"}
LOCAL_ONLY_HINTS = ("localhost", "127.0.0.1", "C:\\", "/Users/", "/home/")
PLATFORM = {"SCM_DO_BUILD_DURING_DEPLOYMENT": "true"}   # install requirements.txt during deployment


def collect(sources=SOURCES) -> tuple[list[dict], list[str]]:
    settings, warnings = [], []
    for prefix, path in sources.items():
        if not path.is_file():
            warnings.append(f"{path.relative_to(ROOT) if path.is_relative_to(ROOT) else path} not found; "
                            f"no {prefix} settings were added.")
            continue
        for key, value in dotenv_values(path).items():
            value = (value or "").strip()
            if not value or key in SET_BY_STARTUP:
                continue
            if any(hint in value for hint in LOCAL_ONLY_HINTS):
                warnings.append(f"{prefix}{key} points at something on your computer; change it for Azure.")
            if key == "LOG_CONNECTOR" and value.lower() == "local":
                warnings.append(f"{prefix}LOG_CONNECTOR=local reads log files on your computer; use azure.")
            settings.append({"name": prefix + key, "value": value, "slotSetting": False})
    settings += [{"name": key, "value": value, "slotSetting": False} for key, value in PLATFORM.items()]
    return settings, warnings


def main() -> int:
    settings, warnings = collect()
    out = ROOT / "deploy" / "out" / "appsettings.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    print(f"Wrote {len(settings)} settings to {out.relative_to(ROOT)} (values not shown):")
    for item in settings:
        print("  " + item["name"])
    for warning in warnings:
        print("WARN  " + warning)
    print("Delete the file after you run az webapp config appsettings set; it contains your keys.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
