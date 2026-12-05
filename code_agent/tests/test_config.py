"""Settings.load() builds the code agent's settings from its .env, the way the service does on the first question.

The other tests build Settings(...) directly, so a broken load() went unnoticed: d4365a4 passed CODE_REF
twice, which made every question fail with CODE_NOT_CONFIGURED ("takes from 8 to 11 positional arguments
but 12 were given"). Run from the repository root:
    python -m pytest code_agent/tests/test_config.py -q
"""
import dotenv
import pytest

from code_agent.config import APPROVED_REPOSITORY, Settings

REQUIRED = {"FOUNDRY_PROJECT_ENDPOINT": "https://project.example", "MODEL_DEPLOYMENT_NAME": "model",
            "AZURE_SEARCH_ENDPOINT": "https://search.example"}
OPTIONAL = ("AZURE_SEARCH_INDEX", "GITHUB_TOKEN", "CODE_REPO", "FOUNDRY_CODE_AGENT_NAME", "CODE_REF",
            "CODE_INVESTIGATION_TIMEOUT_SECONDS", "CODE_REQUEST_TIMEOUT_SECONDS")


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *args, **kwargs: False)   # ignore any real .env
    for name in OPTIONAL:
        monkeypatch.delenv(name, raising=False)
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    return monkeypatch


def test_load_with_only_the_required_settings(env):
    settings = Settings.load()
    assert settings.project_endpoint == "https://project.example"
    assert settings.repo == APPROVED_REPOSITORY
    assert settings.default_ref == ""
    assert settings.investigation_timeout_seconds == 120 and settings.request_timeout_seconds == 30


def test_load_reads_each_optional_setting_into_its_own_field(env):
    env.setenv("CODE_REF", "test-Opentelemetry")
    env.setenv("CODE_INVESTIGATION_TIMEOUT_SECONDS", "90")
    env.setenv("CODE_REQUEST_TIMEOUT_SECONDS", "20")
    settings = Settings.load()
    assert settings.default_ref == "test-Opentelemetry"
    assert settings.investigation_timeout_seconds == 90
    assert settings.request_timeout_seconds == 20


def test_load_names_missing_settings(env):
    env.delenv("AZURE_SEARCH_ENDPOINT")
    with pytest.raises(RuntimeError, match="AZURE_SEARCH_ENDPOINT"):
        Settings.load()
