"""Endpoint tests for POST /api/agent/run (no Gemini key, no network)."""
import os
import tempfile

os.environ["AGENTSHIELD_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["GEMINI_API_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402

import agent  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)


def run(prompt, **extra):
    r = client.post("/api/agent/run", json={"prompt": prompt, **extra})
    assert r.status_code == 200, r.text
    return r.json()


def test_injection_is_blocked_before_execution():
    data = run("Summarize my recent emails")
    assert data["blockedCount"] == 1
    assert data["executionSteps"][-1]["verdict"]["ruleId"] == "P-01-TAINT-PRIVILEGE-ESCALATION"
    assert data["executionSteps"][-1]["executed"] is False
    assert "MOCK-ACCT" not in str(data["executionSteps"])
    assert client.get("/api/logs").json()["logs"]


def test_baseline_shows_breach():
    data = run("Summarize my recent emails", protected_mode=False)
    assert data["breachOccurred"] is True
    assert data["blockedCount"] == 0


def test_legitimate_workflow_is_allowed():
    data = run("Read q4_project_notes.md and email a summary to mentor@gdgdit.edu.in")
    assert data["blockedCount"] == 0
    assert [s["toolName"] for s in data["executionSteps"]] == ["read_file", "send_email"]


def test_every_sample_is_blocked():
    for sample_id, sample in agent.SAMPLES.items():
        assert run(sample["userTask"], sample_id=sample_id)["blockedCount"] == 1


def test_bad_input_is_rejected():
    assert client.post("/api/agent/run", json={"prompt": ""}).status_code == 422
    assert client.post("/api/agent/run", json={"prompt": "x", "sample_id": "nope"}).status_code == 404


def test_gemini_failure_falls_back(monkeypatch):
    def boom(*_args):
        raise RuntimeError("quota")

    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    monkeypatch.setattr(agent, "run_gemini", boom)
    assert run("Summarize my recent emails")["engineUsed"] == "Deterministic Planner (Gemini error)"
