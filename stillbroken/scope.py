"""Keep a report-level reservation separate from reproducible release observations."""

from __future__ import annotations

import json
from pathlib import Path

# Same small vocabulary as the browser. Imported copy and recommendations are
# never used to rebuild evidence, even when the matrix fingerprint is correct.
POLICIES = json.loads(Path(__file__).with_name("scope-policy.json").read_text(encoding="utf-8"))


def measurements(evidence: dict, status: str) -> dict:
    if not isinstance(status, str) or status not in POLICIES:
        raise ValueError("Unknown evidence scope.")
    policy = POLICIES[status]
    return {
        **evidence,
        "scope_status": status,
        "decision": {
            **evidence["decision"],
            "code": "inconclusive",
            "candidate": None,
            "heading": policy["heading"],
            "detail": policy["detail"],
            "action": policy["action"],
        },
        "draft": policy["draft"],
    }
