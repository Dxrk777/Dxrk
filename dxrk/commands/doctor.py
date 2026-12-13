# SPDX-License-Identifier: MIT
"""Doctor command"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field

from dxrk.verify import Check, build_report, render_report, run_checks

from .gitutil import detect_gh, git_dir
from .registry import Command, CommandContext, Registry

_OPENCODE_MIN_POLICY_VERSION = (2, 5, 1)
_OPENCODE_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


@dataclass
class DoctorReport:
    """Aggregated doctor output."""

    checks: list[str] = field(default_factory=list)

    def add(self, line: str) -> None:
        self.checks.append(line)


def _opencode_version_check() -> str | None:
    """Warn when OpenCode is too old to enforce Dxrk's tool.use policies."""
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
    match = _OPENCODE_VERSION_RE.search((proc.stdout or "") + (proc.stderr or ""))
    if match is None:
        return "no se pudo determinar la versión de OpenCode"
    version = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    if version < _OPENCODE_MIN_POLICY_VERSION:
        current = ".".join(str(part) for part in version)
        minimum = ".".join(str(part) for part in _OPENCODE_MIN_POLICY_VERSION)
        return f"OpenCode {current} no soporta policies tool.use; actualizá a {minimum} o superior"
    return None


def run_doctor(ctx: CommandContext, report: DoctorReport | None = None) -> DoctorReport:
    """Runs all health checks and appends their output to the report."""
    if report is None:
        report = DoctorReport()

    wd = ctx.cwd

    def check_git() -> str | None:
        if not git_dir(wd).ok:
            return "no es un repositorio git"
        return None

    def check_gh() -> str | None:
        if not detect_gh():
            return "CLI gh no encontrada"
        return None

    def check_python() -> str | None:
        return None

    def check_config() -> str | None:
        path = os.path.join(os.path.expanduser("~"), ".dxrk", "config.yaml")
        if not os.path.exists(path):
            return "no hay configuración de usuario en ~/.dxrk/config.yaml"
        return None

    checks = [
        Check(id="git", description="Repositorio git disponible", run=check_git, soft=False),
        Check(id="gh", description="CLI de GitHub instalada", run=check_gh, soft=True),
        Check(id="python", description="Runtime de Python", run=check_python, soft=False),
        Check(id="config", description="Configuración presente", run=check_config, soft=True),
        Check(
            id="opencode",
            description="OpenCode con soporte de policies (>= 2.5.1)",
            run=_opencode_version_check,
            soft=True,
        ),
    ]
    for line in render_report(build_report(run_checks(checks))).splitlines():
        report.add(line)
    return report


def register_doctor_command(reg: Registry) -> None:
    """Registers the `dxrk doctor` command."""

    def run(ctx: CommandContext) -> int:
        out = ctx.out
        report = run_doctor(ctx)
        if not report.checks:
            out.write("No se ejecutó ninguna revisión.\n")
            return 0
        for line in report.checks:
            out.write(line + "\n")
        return 0

    cmd = Command(
        name="doctor",
        short="Ejecutar revisiones de estado",
        run=run,
    )
    reg.add_command(cmd)
