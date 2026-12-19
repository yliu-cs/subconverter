"""Optional, explicit Codex handoff. Only numerical evidence and fixed enums leave this process."""

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from ..settings import ConfigError

PROMPT = """Assess routing policies using only the supplied anonymized statistics. Do not use tools.
Each ID represents one destination in this window. Never infer the destination.
direct and proxy count routing events. They cannot confirm HTTP success.
direct_error and proxy_error count dial failures. fallback counts catch-all matches.
Never treat bytes as requests. Investigate or keep routes on conflicting device data,
widespread failures, node issues or insufficient evidence. Only recommend try_direct
or try_proxy when the matching signal has multi-day evidence on one device and a
clearly better alternative. Do not edit files or run commands. Return only schema-valid JSON."""
ACTIONS = ("keep", "investigate", "try_direct", "try_proxy")
MAX_CASES = 80
REASONS = (
    "insufficient_data",
    "network_or_node",
    "device_conflict",
    "route_difference",
    "fallback",
    "no_change",
)
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["decisions"],
    "properties": {
        "decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "action", "reason"],
                "properties": {
                    "id": {"type": "string"},
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "reason": {"type": "string", "enum": list(REASONS)},
                },
            },
        }
    },
}


def decision(result):
    actions = {item["action"] for item in result}
    if actions & {"try_direct", "try_proxy"}:
        return "consider_update"
    if "investigate" in actions:
        return "investigate"
    return "keep"


def local_decisions(items):
    return [
        {
            "id": row["id"],
            "action": row["signal"] if row["signal"].startswith("try_") else "investigate",
            "reason": {
                "frequent_fallback": "fallback",
                "device_conflict": "device_conflict",
                "connection_failures": "network_or_node",
            }.get(row["signal"], "route_difference"),
        }
        for row in items
    ]


def codex_decisions(evidence):
    if not evidence["cases"]:
        return []
    binary = shutil.which("codex")
    if not binary:
        raise ConfigError("Codex CLI unavailable. Statistics retained.")
    results = []
    items = evidence["cases"][:MAX_CASES]
    for start in range(0, len(items), 40):
        batch = items[start : start + 40]
        expected = {item["id"]: item["signal"] for item in batch}
        payload = {"summary": evidence["summary"], "devices": evidence["devices"], "cases": batch}
        with tempfile.TemporaryDirectory() as tmp:
            schema = Path(tmp, "schema.json")
            schema.write_text(json.dumps(SCHEMA))
            output = Path(tmp, "result.json")
            try:
                subprocess.run(
                    [
                        binary,
                        "exec",
                        "--sandbox",
                        "read-only",
                        "--ephemeral",
                        "--skip-git-repo-check",
                        "--ignore-user-config",
                        "--no-subagents",
                        "--disable",
                        "shell_tool",
                        "--disable",
                        "plugins",
                        "--disable",
                        "apps",
                        "-c",
                        'web_search="disabled"',
                        "--output-schema",
                        str(schema),
                        "--output-last-message",
                        str(output),
                        "-",
                    ],
                    input=PROMPT + "\n" + json.dumps(payload, ensure_ascii=True),
                    text=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=150,
                    cwd=tmp,
                    check=True,
                )
                parsed = json.loads(output.read_text())["decisions"]
                if not isinstance(parsed, list):
                    raise ValueError()
                for row in parsed:
                    code = row["id"]
                    action = row["action"]
                    if (
                        not re.fullmatch("H[0-9]+", code)
                        or code not in expected
                        or action not in ACTIONS
                        or row["reason"] not in REASONS
                        or action.startswith("try_")
                        and action != expected[code]
                    ):
                        raise ValueError()
                    expected.pop(code)
                    results.append({"id": code, "action": action, "reason": row["reason"]})
                if expected:
                    raise ValueError()
            except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
                raise ConfigError(
                    "Codex failed or returned incomplete results. Statistics and the last assessment were retained."
                ) from None
    # Keep all counts. Bound unattended model use to two batches per run.
    for row in evidence["cases"][MAX_CASES:]:
        results.append({"id": row["id"], "action": "investigate", "reason": "not_assessed"})
    return results
