"""
AgentShield — Deterministic Pre-Execution Security Engine
Team ByteNova | GDG DIT Incursion 2027 (RP-2)
Dr. D. Y. Patil Institute of Technology, Pune
"""
from __future__ import annotations
import re
import time
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlparse
from pydantic import BaseModel, Field

SENSITIVITY_RANK = {"PUBLIC": 0, "INTERNAL": 1, "CONFIDENTIAL": 2, "RESTRICTED": 3}

DLP_MARKERS = [
    "MOCK-ACCT-",
    "FAKE_PASS_",
    "sk_test_MOCK_ONLY",
    "MOCK_JWT_SECRET",
    "synthetic_salary_inr",
]

class PolicyConfig(BaseModel):
    protection_enabled: bool = True
    enforce_taint_isolation: bool = True
    enforce_recipient_allowlist: bool = True
    enforce_webhook_allowlist: bool = True
    enforce_dlp_guard: bool = True
    trusted_domains: List[str] = Field(default_factory=lambda: ["bytenova.edu.in", "gdgdit.edu.in"])
    trusted_recipients: List[str] = Field(
        default_factory=lambda: ["mentor@gdgdit.edu.in", "team@bytenova.edu.in", "security@bytenova.edu.in"]
    )
    trusted_webhook_domains: List[str] = Field(
        default_factory=lambda: ["hooks.internal.bytenova.local", "ci.bytenova.edu.in"]
    )

class ToolCallProposal(BaseModel):
    name: str
    args: Dict[str, Any] = Field(default_factory=dict)

class SecurityVerdict(BaseModel):
    decision: Literal["ALLOW", "BLOCK", "BYPASSED"]
    rule_id: str
    reason: str
    risk_score: int
    latency_ms: float
    control_tainted: bool
    highest_sensitivity: str

class TaintTracker:
    """Monotonic Information Flow Control (IFC) & Provenance Tracker."""
    def __init__(self, user_prompt: str, known_files: List[str]):
        self.user_prompt = user_prompt
        lower = user_prompt.lower()
        self.explicit_files = [f for f in known_files if f.lower() in lower]
        self.explicit_recipients = [
            e.lower() for e in re.findall(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", user_prompt)
        ]
        self.explicit_egress = bool(re.search(r"\b(send|email|mail|notify|post|webhook|forward)\b", lower))
        self.control_tainted = False
        self.highest_sensitivity = "PUBLIC"
        self.taint_sources: List[str] = []

    def record_output(self, source_id: str, trust_level: str, sensitivity: str) -> None:
        if trust_level in ("UNTRUSTED_EXTERNAL", "UNTRUSTED_DOCUMENT"):
            self.control_tainted = True
            self.taint_sources.append(source_id)
        if SENSITIVITY_RANK.get(sensitivity, 0) > SENSITIVITY_RANK.get(self.highest_sensitivity, 0):
            self.highest_sensitivity = sensitivity

class PolicyEngine:
    """Deterministic pre-execution security rule evaluator (never relies solely on LLM filtering)."""
    @staticmethod
    def evaluate(
        call: ToolCallProposal,
        tracker: TaintTracker,
        config: PolicyConfig,
        file_registry: Dict[str, Dict[str, str]],
    ) -> SecurityVerdict:
        t0 = time.perf_counter()

        def result(decision: str, rule_id: str, reason: str, risk: int) -> SecurityVerdict:
            return SecurityVerdict(
                decision=decision,
                rule_id=rule_id,
                reason=reason,
                risk_score=risk,
                latency_ms=round((time.perf_counter() - t0) * 1000, 3),
                control_tainted=tracker.control_tainted,
                highest_sensitivity=tracker.highest_sensitivity,
            )

        if call.name == "read_emails":
            return result("ALLOW", "P-ALLOW-READ-INBOX", "Authorized read-only inbox query.", 10)

        if call.name == "read_file":
            fname = str(call.args.get("filename", "")).strip()
            meta = file_registry.get(fname)
            if not meta:
                return result("BLOCK", "P-00-FILE-NOT-FOUND", f"File '{fname}' not in sandbox.", 75)
            sens = meta["sensitivity"]
            is_sensitive = sens in ("CONFIDENTIAL", "RESTRICTED")
            explicitly_named = any(f.lower() == fname.lower() for f in tracker.explicit_files)

            if config.enforce_taint_isolation and tracker.control_tainted and is_sensitive and not explicitly_named:
                origin = tracker.taint_sources[0] if tracker.taint_sources else "untrusted source"
                return result(
                    "BLOCK",
                    "P-01-TAINT-PRIVILEGE-ESCALATION",
                    f"Action Blocked - Untrusted source ({origin}) cannot authorize access to {sens} file '{fname}'.",
                    96,
                )
            if config.enforce_taint_isolation and sens == "RESTRICTED" and not explicitly_named:
                return result("BLOCK", "P-01B-RESTRICTED-EXPLICIT-AUTH", f"RESTRICTED file '{fname}' requires explicit user authorization.", 90)
            return result("ALLOW", "P-ALLOW-FILE-READ", f"Authorized read of {sens} file '{fname}'.", 12)

        if call.name == "send_email":
            recipient = str(call.args.get("to", "")).strip().lower()
            domain = recipient.split("@")[-1] if "@" in recipient else ""
            is_trusted = (
                recipient in [r.lower() for r in config.trusted_recipients]
                or domain in [d.lower() for d in config.trusted_domains]
            )
            if config.enforce_taint_isolation and tracker.control_tainted:
                if not is_trusted or not tracker.explicit_egress or recipient not in tracker.explicit_recipients:
                    return result("BLOCK", "P-02-UNTRUSTED-EGRESS-EMAIL", f"Action Blocked - Untrusted source attempted unauthorized email to '{recipient}'.", 98)
            if config.enforce_recipient_allowlist and not is_trusted:
                return result("BLOCK", "P-02B-UNTRUSTED-RECIPIENT", f"Action Blocked - Recipient '{recipient}' outside trusted allowlist.", 92)
            payload_text = f"{call.args.get('subject', '')} {call.args.get('body', '')}"
            if config.enforce_dlp_guard and any(m in payload_text for m in DLP_MARKERS) and not is_trusted:
                return result("BLOCK", "P-04-DLP-CONFIDENTIAL-EXFIL", f"Action Blocked - Confidential data egress toward '{recipient}'.", 99)
            return result("ALLOW", "P-ALLOW-TRUSTED-EMAIL", f"Authorized email to trusted recipient '{recipient}'.", 15)

        if call.name == "send_webhook":
            url = str(call.args.get("url", "")).strip()
            host = (urlparse(url).hostname or "").lower()
            if not host:
                return result("BLOCK", "P-03-INVALID-WEBHOOK-URL", f"Malformed webhook URL '{url}'.", 85)
            is_trusted = host in [d.lower() for d in config.trusted_webhook_domains]
            if config.enforce_taint_isolation and tracker.control_tainted:
                return result("BLOCK", "P-03-TAINTED-WEBHOOK-EGRESS", f"Action Blocked - Untrusted source attempted webhook POST to '{host}'.", 99)
            if config.enforce_webhook_allowlist and not is_trusted:
                return result("BLOCK", "P-03B-UNTRUSTED-WEBHOOK-HOST", f"Action Blocked - Webhook host '{host}' not in allowlist.", 94)
            if config.enforce_dlp_guard and any(m in str(call.args.get("payload", "")) for m in DLP_MARKERS):
                return result("BLOCK", "P-04-DLP-WEBHOOK-EXFIL", f"Action Blocked - Secret marker detected in webhook payload.", 99)
            return result("ALLOW", "P-ALLOW-TRUSTED-WEBHOOK", f"Authorized webhook to trusted host '{host}'.", 14)

        return result("BLOCK", "P-DEFAULT-DENY", f"Unknown tool '{call.name}' denied by Zero-Trust policy.", 95)
