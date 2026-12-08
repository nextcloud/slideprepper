# SPDX-FileCopyrightText: 2026 WSHAPER <42714629+WSHAPER@users.noreply.github.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The container image must run an init as PID 1.

Every headless Chromium run (the PDF render, the overflow measurement)
orphans the browser's helper processes: they re-parent to PID 1 when
they die, and an app process as PID 1 never reaps, so the orphans pile
up as zombies until the container's pid budget is exhausted. The image
therefore runs tini as PID 1 ahead of ``python3 main.py``. This test
pins that contract against the Dockerfile, so a later edit cannot
silently drop the init and reintroduce the leak.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _last_instruction(dockerfile: str, instruction: str) -> str:
    """The payload of the last ``instruction`` line (the effective one);
    Dockerfile instruction keywords are case-insensitive, so the match
    is too."""
    matches = re.findall(
        rf"^{instruction}\s+(.+)$", dockerfile, re.MULTILINE | re.IGNORECASE
    )
    assert matches, f"the Dockerfile must declare {instruction}"
    return matches[-1]


def _exec_form(dockerfile: str, instruction: str) -> list[str]:
    """The effective ``instruction`` as the JSON list the exec form
    requires (a shell-form ENTRYPOINT would put a shell, not the init,
    at PID 1, so neither zombie reaping nor signal forwarding would be
    guaranteed)."""
    try:
        payload = json.loads(_last_instruction(dockerfile, instruction))
    except json.JSONDecodeError:
        payload = None
    assert isinstance(payload, list), f"{instruction} must use the exec (JSON) form"
    return payload


def test_entrypoint_runs_the_init_as_pid_1() -> None:
    dockerfile = (REPO_ROOT / "Dockerfile").read_text()
    entrypoint = _exec_form(dockerfile, "ENTRYPOINT")
    assert entrypoint == ["/usr/bin/tini", "--"], (
        "the image must run 'tini --' as PID 1 so the Chromium processes "
        "headless browser runs orphan are reaped and signals are "
        "forwarded; a bare python3 PID 1 accumulates zombies until the "
        "pid budget is exhausted"
    )
    # the entrypoint binary must actually be installed: an entrypoint
    # naming a missing binary bricks every container start
    non_comment = "\n".join(
        line for line in dockerfile.splitlines() if not line.lstrip().startswith("#")
    )
    assert re.search(
        r"apt-get install -y --no-install-recommends[^\n]*\btini\b", non_comment
    ), "the tini entrypoint needs tini installed in the image"
    assert _exec_form(dockerfile, "CMD") == ["python3", "main.py"], (
        "the init is a wrapper: the app command stays python3 main.py"
    )
    assert _last_instruction(dockerfile, "USER") == "marp", (
        "the effective user must stay non-root: the init and the app both "
        "run as the image's marp user"
    )
