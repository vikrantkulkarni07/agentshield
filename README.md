# AgentShield — AI Agent Security Firewall
**Team:** ByteNova | **Event:** GDG DIT Incursion 2027 (RP-2)  
**College:** Dr. D. Y. Patil Institute of Technology, Pune

## Architecture
`User Input → AI Agent (Gemini) → AgentShield Security Layer (Taint Tracker + Policy Engine + Tool Interceptor + Audit Logger) → Mock Tools`

## Security Guarantee
AgentShield enforces **deterministic pre-execution policy verification**. Untrusted emails or documents monotonically taint the session context and can never authorize access to CONFIDENTIAL/RESTRICTED files or external data exfiltration.

## Local Setup
Backend (Python 3.11+), from the repo root:

```bash
cp .env.example .env          # GEMINI_API_KEY is optional
cd backend
python -m venv venv && source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
pytest -v
uvicorn main:app --reload
```

Frontend (Node 22.12+), in a second terminal:

```bash
cd frontend
cp .env.example .env
npm ci
npm run dev
```

## API
| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Status and whether a Gemini key is set |
| POST | `/api/agent/run` | `{"prompt", "protected_mode", "sample_id"}`; every tool call is checked |
| POST | `/api/intercept` | Check a single proposed tool call |
| GET | `/api/logs` | Recent audit events |

Without `GEMINI_API_KEY` (or if Gemini fails) the agent uses a scripted planner.
The response field `engineUsed` says which one ran. All tools are simulated.

## Deploy
**Render:** New > Blueprint > select this repo. Enter `GEMINI_API_KEY` when asked (may be blank).

**Vercel (frontend only):** import the repo, set Root Directory to `frontend`, add
`VITE_API_BASE_URL`, then add the Vercel URL to the backend's `CORS_ORIGINS`.

## Known Limitations
- Prototype with synthetic data. The API has no authentication.
- `/api/intercept` trusts the caller's `user_prompt` and `control_tainted` values.
- A file named explicitly in the user prompt can be read even after the session is tainted.
- The browser and Python engines are separate copies. Settings toggles change only the browser one.
- The evaluation suite runs scripted tool calls in the browser. It measures the policy rules,
  not how often a real model is fooled.
- Attack Simulator replays scripted chains. An uploaded `.eml` file's text is not fed to the agent.
