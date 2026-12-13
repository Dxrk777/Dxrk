# SPDX-License-Identifier: MIT
"""OpenCode version detection for hard ``tool.use`` policy support."""

from __future__ import annotations

import re
import shutil
import subprocess

MIN_POLICY_VERSION = (2, 5, 1)
_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def policy_support_error() -> str | None:
    """Return a human-readable error when OpenCode cannot enforce policies.

    A missing binary is not an error: the rules are written for the moment the
    user installs OpenCode. Known-old versions, execution failures and
    unparseable output return a message so install/sync can fail closed.
    """
    binary = shutil.which("opencode")
    if binary is None:
        return None
    try:
        proc = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return f"no se pudo ejecutar OpenCode: {exc}"
    match = _VERSION_RE.search((proc.stdout or "") + (proc.stderr or ""))
    if match is None:
        return "no se pudo determinar la versión de OpenCode"
    version = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    if version < MIN_POLICY_VERSION:
        current = ".".join(str(part) for part in version)
        minimum = ".".join(str(part) for part in MIN_POLICY_VERSION)
        return f"OpenCode {current} no soporta policies tool.use; actualizá a {minimum} o superior"
    return None
