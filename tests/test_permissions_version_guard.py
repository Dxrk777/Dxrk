# SPDX-License-Identifier: MIT
"""Install/sync must refuse OpenCode versions that ignore hard policies."""

from __future__ import annotations

from types import SimpleNamespace

from dxrk.cli.install_steps_components import ComponentApplyStep
from dxrk.cli.runtime_sync import ComponentSyncStep
from dxrk.models import AgentID, ComponentID, Selection
from dxrk.system import PlatformProfile


def _apply_step() -> ComponentApplyStep:
    return ComponentApplyStep(
        step_id="component:permissions",
        component=ComponentID.PERMISSIONS,
        home_dir="/tmp/home",
        workspace_dir="/tmp/ws",
        agents=[AgentID.OPENCODE],
        selection=Selection(agents=[AgentID.OPENCODE], components=[ComponentID.PERMISSIONS]),
        profile=PlatformProfile(os="linux", package_manager="apt", supported=True),
    )


def _sync_step() -> ComponentSyncStep:
    return ComponentSyncStep(
        step_id="sync:permissions",
        component=ComponentID.PERMISSIONS,
        home_dir="/tmp/h",
        workspace_dir="/tmp/w",
        agents=[AgentID.OPENCODE],
        selection=Selection(agents=[AgentID.OPENCODE], components=[ComponentID.PERMISSIONS]),
        files_changed=[0],
    )


def test_install_blocks_opencode_without_policy_support(monkeypatch):
    injected: list[int] = []
    monkeypatch.setattr(
        "dxrk.cli.install_steps_components._resolve_adapters",
        lambda agents: [SimpleNamespace(agent=AgentID.OPENCODE)],
    )
    monkeypatch.setattr(
        "dxrk.components.permissions.policy_version_error",
        lambda agent: "OpenCode 2.5.0 no soporta policies tool.use",
    )
    monkeypatch.setattr(
        "dxrk.components.permissions.inject",
        lambda home, adapter: injected.append(1),
    )

    error = _apply_step().run()

    assert error is not None
    assert "no soporta policies tool.use" in error
    assert injected == []


def test_sync_blocks_opencode_without_policy_support(monkeypatch):
    injected: list[int] = []
    monkeypatch.setattr(
        "dxrk.cli.runtime_sync._resolve_adapters",
        lambda agents: [SimpleNamespace(agent=AgentID.OPENCODE)],
    )
    monkeypatch.setattr(
        "dxrk.components.permissions.policy_version_error",
        lambda agent: "OpenCode 2.5.0 no soporta policies tool.use",
    )
    monkeypatch.setattr(
        "dxrk.components.permissions.inject",
        lambda home, adapter: injected.append(1),
    )

    error = _sync_step().run()

    assert error is not None
    assert "no soporta policies tool.use" in error
    assert injected == []
