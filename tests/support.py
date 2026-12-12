"""Shared helpers for the QNXPulse test suite."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

EXAMPLES = REPO_ROOT / "examples"
LEGACY = EXAMPLES / "legacy-linux-daemon"
PORTED = EXAMPLES / "legacy-linux-daemon-qnx"
SENSOR = EXAMPLES / "sensor-fusion-node"


def finding(report: dict, rule: str) -> list[dict]:
    return [item for item in report["findings"] if item["rule"] == rule]


def rules_hit(report: dict) -> set[str]:
    return {item["rule"] for item in report["findings"]}
