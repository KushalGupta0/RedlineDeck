"""Lifecycle hooks (shell commands or HTTP webhooks) for pipeline automation."""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import urllib.request
from typing import Any


def fire_hook(
    event: str,
    hooks: dict[str, str],
    context: dict[str, Any],
    *,
    log: Any = None,
) -> None:
    """
    Trigger a configured hook ('on_start', 'on_item_done', 'on_item_failed', 'on_complete').
    Supports HTTP(S) webhook POSTs and shell commands with RLD_* environment variables.
    """
    target = hooks.get(event)
    if not target:
        return

    safe_payload = {
        "event": event,
        "job_id": str(context.get("job_id", "")),
        "status": str(context.get("status", "")),
        "source": str(context.get("source", "")),
        "output": str(context.get("output", "")),
        "error": str(context.get("error", "")),
    }

    if target.startswith(("http://", "https://")):
        data = json.dumps(safe_payload).encode("utf-8")
        req = urllib.request.Request(
            target,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with contextlib.suppress(Exception), urllib.request.urlopen(req, timeout=5):
            pass
        return

    env = dict(os.environ)
    env.update(
        {
            "RLD_EVENT": event,
            "RLD_JOB_ID": safe_payload["job_id"],
            "RLD_STATUS": safe_payload["status"],
            "RLD_SOURCE": safe_payload["source"],
            "RLD_OUTPUT": safe_payload["output"],
            "RLD_ERROR": safe_payload["error"],
        }
    )
    res = subprocess.run(
        target,
        shell=True,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0 and log is not None:
        log(f"Hook '{event}' exited with code {res.returncode}")
