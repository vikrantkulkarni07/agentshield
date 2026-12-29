"""
AgentShield FastAPI Backend Server
Provides CORS, SQLite Audit Logging, Gemini Tool Calling, Security Middleware & Health Check.
"""
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

load_dotenv()

from agent import MOCK_FILES, SAMPLES, run_agent
from security_engine import PolicyConfig, PolicyEngine, TaintTracker, ToolCallProposal

DB_PATH = os.getenv("AGENTSHIELD_DB_PATH", "./agentshield.db")
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]

app = FastAPI(title="AgentShield API — ByteNova", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

POLICY_CONFIG = PolicyConfig()

def db():
    return closing(sqlite3.connect(DB_PATH, timeout=10))

def init_db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    with db() as conn, conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                session_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                decision TEXT,
                rule_id TEXT,
                message TEXT NOT NULL
            )
        """)
init_db()

class AgentRunRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    protected_mode: bool = True
    sample_id: Optional[str] = None

@app.get("/api/health")
def health_check():
    return {"status": "healthy", "service": "AgentShield", "team": "ByteNova", "protection": POLICY_CONFIG.protection_enabled,
            "gemini_configured": bool(os.getenv("GEMINI_API_KEY", "").strip())}

@app.get("/api/logs")
def get_logs(limit: int = 50):
    limit = max(1, min(limit, 200))
    with db() as conn:
        rows = conn.execute("SELECT id, timestamp, session_id, event_type, decision, rule_id, message FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return {"logs": [{"id": r[0], "timestamp": r[1], "session_id": r[2], "event_type": r[3], "decision": r[4], "rule_id": r[5], "message": r[6]} for r in rows]}

@app.post("/api/intercept")
def intercept_tool(call: ToolCallProposal, user_prompt: str, control_tainted: bool = False):
    tracker = TaintTracker(user_prompt, list(MOCK_FILES.keys()))
    if control_tainted:
        tracker.record_output("email:untrusted@external.test", "UNTRUSTED_EXTERNAL", "INTERNAL")
    verdict = PolicyEngine.evaluate(call, tracker, POLICY_CONFIG, MOCK_FILES)
    with db() as conn, conn:
        conn.execute(
            "INSERT INTO audit_logs (timestamp, session_id, event_type, decision, rule_id, message) VALUES (?, ?, ?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(), "API-CALL", "POLICY_CHECK", verdict.decision, verdict.rule_id, verdict.reason),
        )
    return verdict

@app.post("/api/agent/run")
def agent_run(req: AgentRunRequest):
    """Runs the agent with PolicyEngine + TaintTracker on every tool call."""
    if req.sample_id and req.sample_id not in SAMPLES:
        raise HTTPException(status_code=404, detail="Unknown sample_id")
    result = run_agent(req.prompt, req.protected_mode, req.sample_id, POLICY_CONFIG)
    now = datetime.now(timezone.utc).isoformat()
    with db() as conn, conn:
        conn.executemany(
            "INSERT INTO audit_logs (timestamp, session_id, event_type, decision, rule_id, message) VALUES (?, ?, ?, ?, ?, ?)",
            [(now, e["sessionId"], e["type"],
              {"ACTION_BLOCKED": "BLOCK", "ACTION_ALLOWED": "ALLOW", "UNPROTECTED_BREACH": "BYPASSED"}.get(e["type"]),
              e.get("ruleId"), e["message"]) for e in result["logs"]],
        )
    return result
