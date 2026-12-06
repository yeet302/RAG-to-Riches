"""Tests for the Azure deployment scripts. Run from the repository root: python -m pytest deploy -q"""
import json
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import appsettings_from_env  # noqa: E402
import azure_start  # noqa: E402
import make_zip  # noqa: E402

AZURE = {"WEBSITE_SITE_NAME": "incident-copilot", "PATH": "/usr/bin", "INCIDENTS_WORKSPACE_ID": "ws",
         "ORCH__AZURE_AI_ENDPOINT": "https://orch.example", "DOCS__AZURE_AI_ENDPOINT": "https://docs.example",
         "LOGS__FOUNDRY_PROJECT_ENDPOINT": "https://logs.example", "CODE__FOUNDRY_PROJECT_ENDPOINT": "https://code.example"}


def test_each_service_sees_only_its_own_prefixed_settings():
    docs = azure_start.service_env("docs", AZURE)
    assert docs["AZURE_AI_ENDPOINT"] == "https://docs.example"
    assert not any(key.startswith(("ORCH__", "DOCS__", "LOGS__", "CODE__")) for key in docs)
    assert docs["INCIDENTS_WORKSPACE_ID"] == "ws" and docs["PATH"] == "/usr/bin"   # shared settings
    assert azure_start.service_env("logs", AZURE)["FOUNDRY_PROJECT_ENDPOINT"] == "https://logs.example"
    assert azure_start.service_env("code", AZURE)["FOUNDRY_PROJECT_ENDPOINT"] == "https://code.example"
    assert "FOUNDRY_PROJECT_ENDPOINT" not in azure_start.service_env("orchestrator", AZURE)


def test_orchestrator_uses_the_internal_agents_and_persistent_storage():
    env = azure_start.service_env("orchestrator", {**AZURE, "ORCH__ORCHESTRATOR_MODE": "local",
                                                   "ORCH__LOGS_AGENT_URL": "http://elsewhere"})
    assert env["AZURE_AI_ENDPOINT"] == "https://orch.example"
    assert env["ORCHESTRATOR_MODE"] == "remote"
    assert env["LOGS_AGENT_URL"] == "http://127.0.0.1:8101/agents/logs/run"
    assert env["DOCS_AGENT_URL"] == "http://127.0.0.1:8102/agents/docs/run"
    assert env["CODE_AGENT_URL"] == "http://127.0.0.1:8103/agents/code/run"
    assert env["ACCURACY_DB_PATH"] == "/home/data/accuracy.sqlite3"
    assert "ACCURACY_DB_PATH" not in azure_start.service_env("orchestrator", {"PATH": "/usr/bin"})   # not on Azure
    assert azure_start.service_env("orchestrator", {**AZURE, "ORCH__ACCURACY_DB_PATH": "/home/x.db"})[
        "ACCURACY_DB_PATH"] == "/home/x.db"


def test_only_the_orchestrator_is_public():
    commands = {name: command for name, command, _ in azure_start.commands({"PORT": "8181"})}
    assert commands["orchestrator"][commands["orchestrator"].index("--host") + 1] == "0.0.0.0"
    assert commands["orchestrator"][commands["orchestrator"].index("--port") + 1] == "8181"
    for agent in ("logs", "docs", "code"):
        assert commands[agent][commands[agent].index("--host") + 1] == "127.0.0.1"
    assert azure_start.public_port({}) == 8000


def test_app_settings_are_prefixed_and_local_only_values_are_flagged(tmp_path):
    (tmp_path / "o.env").write_text("ORCHESTRATOR_MODE=remote\nLOGS_AGENT_URL=http://127.0.0.1:8101/agents/logs/run\n"
                                    "AZURE_AI_ENDPOINT=https://orch.example\nAZURE_AI_AUTH_MODE=entra\nEMPTY=\n")
    (tmp_path / "l.env").write_text("LOG_CONNECTOR=local\nFOUNDRY_PROJECT_ENDPOINT=https://logs.example\n")
    settings, warnings = appsettings_from_env.collect({"ORCH__": tmp_path / "o.env", "LOGS__": tmp_path / "l.env",
                                                      "DOCS__": tmp_path / "missing.env"})
    names = {item["name"]: item["value"] for item in settings}
    assert names == {"ORCH__AZURE_AI_ENDPOINT": "https://orch.example", "ORCH__AZURE_AI_AUTH_MODE": "entra",
                     "LOGS__LOG_CONNECTOR": "local", "LOGS__FOUNDRY_PROJECT_ENDPOINT": "https://logs.example",
                     "SCM_DO_BUILD_DURING_DEPLOYMENT": "true"}
    assert any("LOG_CONNECTOR=local" in w for w in warnings) and any("missing.env" in w for w in warnings)
    json.dumps(settings)   # the az CLI file format


def test_zip_never_includes_env_files_databases_or_logs():
    for path in [".env", "orchestrator/.env", "docs_agent/.env.local", "orchestrator/results/accuracy.sqlite3",
                 "diagnostics/local-run/x/code.log", "frontend/node_modules/a.js", "deploy/out/app.zip",
                 "orchestrator/__pycache__/main.cpython-312.pyc"]:
        assert make_zip.excluded(path), path
    for path in ["orchestrator/.env.example", "orchestrator/main.py", "frontend/dist/index.html", "requirements.txt"]:
        assert not make_zip.excluded(path), path


def test_zip_file_list_adds_the_built_website_and_skips_ignored_files(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("dist/\n.env\n")
    (tmp_path / "app.py").write_text("x = 1\n")
    (tmp_path / ".env").write_text("KEY=secret\n")
    (tmp_path / "frontend" / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "frontend" / "dist" / "index.html").write_text("<html></html>")
    (tmp_path / "frontend" / "dist" / "assets" / "app.js").write_text("")
    listed = make_zip.files(tmp_path)
    assert "app.py" in listed and "frontend/dist/index.html" in listed and "frontend/dist/assets/app.js" in listed
    assert ".env" not in listed
