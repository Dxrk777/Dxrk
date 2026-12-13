# SPDX-License-Identifier: MIT
"""OpenCode version detection used by install/sync and doctor."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from dxrk import opencode_version


def _done(stdout: str = "", stderr: str = "") -> SimpleNamespace:
    return SimpleNamespace(stdout=stdout, stderr=stderr)


def test_missing_binary_is_not_an_error(monkeypatch):
    monkeypatch.setattr(opencode_version.shutil, "which", lambda name: None)
    assert opencode_version.policy_support_error() is None


def test_exec_oserror_warns(monkeypatch):
    monkeypatch.setattr(opencode_version.shutil, "which", lambda name: "/usr/bin/opencode")

    def _raise(*args, **kwargs):
        raise OSError("boom")

    monkeypatch.setattr(opencode_version.subprocess, "run", _raise)
    message = opencode_version.policy_support_error()
    assert message is not None
    assert "no se pudo ejecutar OpenCode" in message


def test_exec_timeout_warns(monkeypatch):
    monkeypatch.setattr(opencode_version.shutil, "which", lambda name: "/usr/bin/opencode")

    def _raise(*args, **kwargs):
        raise opencode_version.subprocess.TimeoutExpired("opencode", 5)

    monkeypatch.setattr(opencode_version.subprocess, "run", _raise)
    message = opencode_version.policy_support_error()
    assert message is not None
    assert "no se pudo ejecutar OpenCode" in message


def test_unparseable_version_warns(monkeypatch):
    monkeypatch.setattr(opencode_version.shutil, "which", lambda name: "/usr/bin/opencode")
    monkeypatch.setattr(opencode_version.subprocess, "run", lambda *a, **kw: _done(stdout="not-a-version\n"))
    message = opencode_version.policy_support_error()
    assert message is not None
    assert "no se pudo determinar" in message


@pytest.mark.parametrize("version", ["2.5.0", "2.4.9", "1.99.99"])
def test_old_version_warns(monkeypatch, version):
    monkeypatch.setattr(opencode_version.shutil, "which", lambda name: "/usr/bin/opencode")
    monkeypatch.setattr(
        opencode_version.subprocess,
        "run",
        lambda *a, **kw: _done(stdout=f"opencode v{version}\n"),
    )
    message = opencode_version.policy_support_error()
    assert message is not None
    assert version in message
    assert "no soporta policies tool.use" in message


@pytest.mark.parametrize("version", ["2.5.1", "2.5.2", "2.6.0", "3.0.0"])
def test_supported_version_passes(monkeypatch, version):
    monkeypatch.setattr(opencode_version.shutil, "which", lambda name: "/usr/bin/opencode")
    monkeypatch.setattr(
        opencode_version.subprocess,
        "run",
        lambda *a, **kw: _done(stdout=f"opencode v{version}\n"),
    )
    assert opencode_version.policy_support_error() is None


def test_version_can_come_from_stderr(monkeypatch):
    monkeypatch.setattr(opencode_version.shutil, "which", lambda name: "/usr/bin/opencode")
    monkeypatch.setattr(
        opencode_version.subprocess,
        "run",
        lambda *a, **kw: _done(stderr="opencode v2.5.1\n"),
    )
    assert opencode_version.policy_support_error() is None
