# SPDX-License-Identifier: MIT
"""OpenCode V2 integration contracts.

V2 reads ``opencode.json``/``opencode.jsonc`` and expects MCP servers under
``mcp.servers`` with an array ``command``. Markdown agents require V2
frontmatter (``description`` + ``mode``); V1 fields such as ``name``,
``tools`` and a literal ``{{CLAUDE_MODEL}}`` prevent the agent from loading.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dxrk.agents.interface import resolve_config_file_path
from dxrk.agents.opencode.adapter import OpenCodeAdapter
from dxrk.components import context7, memory, permissions, sdd, uninstall
from dxrk.models import AgentID, ComponentID, ModelAssignment, SDDModeID

ASSETS = Path(__file__).resolve().parents[1] / "dxrk" / "assets" / "opencode"
AGENT_TEMPLATES = [
    "sdd-apply",
    "sdd-archive",
    "sdd-design",
    "sdd-explore",
    "sdd-propose",
    "sdd-spec",
    "sdd-tasks",
    "sdd-verify",
]


def _config_path(home: Path) -> Path:
    return home / ".config" / "opencode" / "opencode.json"


def _write_config(home: Path, payload: dict) -> Path:
    path = _config_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_adapter_config_file_path(tmp_path):
    assert OpenCodeAdapter().config_file_path(str(tmp_path)) == str(_config_path(tmp_path))


def test_resolve_config_file_path_falls_back_to_settings_path():
    class LegacyAdapter:
        def settings_path(self, home_dir: str = "") -> str:
            return "/legacy/settings.json"

    assert resolve_config_file_path(LegacyAdapter(), "/home") == "/legacy/settings.json"


def test_policy_version_error_only_checks_opencode(monkeypatch):
    monkeypatch.setattr(permissions, "_opencode_policy_support_error", lambda: "actualizá OpenCode")
    assert permissions.policy_version_error(AgentID.OPENCODE) == "actualizá OpenCode"
    assert permissions.policy_version_error(AgentID.CLAUDE_CODE) is None


def test_policy_version_error_passes_when_supported(monkeypatch):
    monkeypatch.setattr(permissions, "_opencode_policy_support_error", lambda: None)
    assert permissions.policy_version_error(AgentID.OPENCODE) is None


def test_memory_injects_v2_mcp_server(tmp_path):
    memory.inject(str(tmp_path), OpenCodeAdapter())

    config = json.loads(_config_path(tmp_path).read_text(encoding="utf-8"))
    server = config["mcp"]["servers"]["DXRK_MEMORY"]
    assert server["type"] == "local"
    assert isinstance(server["command"], list)
    assert server["command"][1:] == ["-m", "dxrk.memory.mcp_server"]
    assert not (tmp_path / ".config" / "opencode" / "settings.json").exists()


def test_memory_injection_preserves_other_servers(tmp_path):
    path = _write_config(
        tmp_path,
        {"mcp": {"servers": {"keep": {"type": "remote", "url": "https://example.test/mcp"}}}},
    )

    memory.inject(str(tmp_path), OpenCodeAdapter())

    config = json.loads(path.read_text(encoding="utf-8"))
    assert "keep" in config["mcp"]["servers"]
    assert "DXRK_MEMORY" in config["mcp"]["servers"]


def test_memory_reads_existing_v2_command():
    raw = json.dumps(
        {"mcp": {"servers": {"DXRK_MEMORY": {"command": ["/bin/python", "-m", "dxrk.memory.mcp_server"]}}}}
    ).encode("utf-8")

    assert memory._existing_merged_DXRK_MEMORY_command(raw, AgentID.OPENCODE) == ("/bin/python", True)


def test_context7_injects_v2_mcp_server(tmp_path):
    context7.inject(str(tmp_path), OpenCodeAdapter())

    config = json.loads(_config_path(tmp_path).read_text(encoding="utf-8"))
    assert config["mcp"]["servers"]["context7"] == {
        "type": "remote",
        "url": "https://mcp.context7.com/mcp",
    }


def test_memory_uninstall_removes_v2_server(tmp_path):
    path = _write_config(
        tmp_path,
        {
            "mcp": {
                "servers": {
                    "DXRK_MEMORY": {"type": "local", "command": ["/bin/python"]},
                    "keep": {"type": "remote", "url": "https://example.test/mcp"},
                }
            }
        },
    )

    operations = uninstall._memory_operations(OpenCodeAdapter(), str(tmp_path))
    assert operations[0].path == str(path)
    operations[0].apply(str(path))

    config = json.loads(path.read_text(encoding="utf-8"))
    assert "DXRK_MEMORY" not in config["mcp"]["servers"]
    assert "keep" in config["mcp"]["servers"]


def test_context7_uninstall_removes_v2_server(tmp_path):
    path = _write_config(
        tmp_path,
        {
            "mcp": {
                "servers": {
                    "context7": {"type": "remote", "url": "https://mcp.context7.com/mcp"},
                    "keep": {"type": "remote", "url": "https://example.test/mcp"},
                }
            }
        },
    )

    operations = uninstall._context7_operations(OpenCodeAdapter(), str(tmp_path))
    assert operations[0].path == str(path)
    operations[0].apply(str(path))

    config = json.loads(path.read_text(encoding="utf-8"))
    assert "context7" not in config["mcp"]["servers"]
    assert "keep" in config["mcp"]["servers"]


def test_sdd_installs_markdown_agents_without_json_overlay(tmp_path):
    sdd.inject(str(tmp_path), OpenCodeAdapter(), SDDModeID.SINGLE)

    agents_dir = tmp_path / ".config" / "opencode" / "agents"
    content = (agents_dir / "sdd-apply.md").read_text(encoding="utf-8")
    frontmatter = content.split("---", 2)[1]

    assert "mode: subagent" in frontmatter
    assert "name:" not in frontmatter
    assert not (tmp_path / ".config" / "opencode" / "settings.json").exists()


def test_sdd_injects_opencode_model_assignment(tmp_path):
    options = sdd.InjectOptions(opencode_model_assignments={"sdd-apply": ModelAssignment("opencode", "deepseek-v4.1")})

    sdd.inject(str(tmp_path), OpenCodeAdapter(), SDDModeID.SINGLE, options)

    content = (tmp_path / ".config" / "opencode" / "agents" / "sdd-apply.md").read_text(encoding="utf-8")
    assert "model: opencode/deepseek-v4.1" in content


@pytest.mark.parametrize("name", AGENT_TEMPLATES)
def test_agent_templates_use_v2_frontmatter(name):
    content = (ASSETS / "agents" / f"{name}.md").read_text(encoding="utf-8")
    frontmatter = content.split("---", 2)[1]

    assert "mode: subagent" in frontmatter
    assert "\nname:" not in frontmatter
    assert "{{CLAUDE_MODEL}}" not in frontmatter
    assert "tools:" not in frontmatter
    assert "~/.claude/skills/" not in content
    assert "~/.config/opencode/skills/" in content


def test_resolve_config_file_path_handles_bare_object():
    assert resolve_config_file_path(object(), "/home") == ""


def test_resolve_config_file_path_handles_none_settings_path():
    class LegacyAdapter:
        def settings_path(self, home_dir: str = "") -> str | None:
            return None

    assert resolve_config_file_path(LegacyAdapter(), "/home") == ""


def test_memory_reads_legacy_shape_when_servers_missing():
    raw = json.dumps({"mcp": {"DXRK_MEMORY": {"command": ["/bin/python"]}}}).encode("utf-8")
    assert memory._existing_merged_DXRK_MEMORY_command(raw, AgentID.OPENCODE) == ("/bin/python", True)


def test_memory_reads_returns_empty_for_non_dict_mcp():
    raw = json.dumps({"mcp": "nope"}).encode("utf-8")
    assert memory._existing_merged_DXRK_MEMORY_command(raw, AgentID.OPENCODE) == ("", False)


def test_kilocode_memory_keeps_legacy_shape(tmp_path):
    from dxrk.agents.kilocode.adapter import KiloCodeAdapter

    memory.inject(str(tmp_path), KiloCodeAdapter())

    config = json.loads((tmp_path / ".config" / "kilo" / "opencode.json").read_text(encoding="utf-8"))
    server = config["mcp"]["DXRK_MEMORY"]
    assert server["type"] == "local"
    assert isinstance(server["command"], list)


def test_kilocode_context7_keeps_legacy_shape(tmp_path):
    from dxrk.agents.kilocode.adapter import KiloCodeAdapter

    context7.inject(str(tmp_path), KiloCodeAdapter())

    config = json.loads((tmp_path / ".config" / "kilo" / "opencode.json").read_text(encoding="utf-8"))
    assert config["mcp"]["context7"]["type"] == "remote"
    assert config["mcp"]["context7"]["enabled"] is True


def test_kilocode_multi_profiles_still_use_json_overlay(tmp_path):
    from dxrk.agents.kilocode.adapter import KiloCodeAdapter
    from dxrk.models import Profile

    settings = tmp_path / ".config" / "kilo" / "opencode.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(
        json.dumps(
            {
                "model": "kilo/root",
                "agent": {"dxrk": {"mode": "primary"}, "sdd-init": {"model": "kilo/keep-me"}},
            }
        ),
        encoding="utf-8",
    )
    options = sdd.InjectOptions(
        opencode_model_assignments={
            "sdd-orchestrator": ModelAssignment("kilo", "orch-x"),
            "sdd-init": ModelAssignment("kilo", "phase-y"),
        },
        profiles=[Profile(name="blue"), Profile(name="default"), Profile(name="")],
    )

    sdd.inject(str(tmp_path), KiloCodeAdapter(), SDDModeID.MULTI, options)

    merged = json.loads(settings.read_text(encoding="utf-8"))
    assert merged["agent"]["sdd-init"]["model"] == "kilo/phase-y"
    assert merged["agent"]["dxrk"]["model"] == "kilo/orch-x"
    assert "sdd-orchestrator-blue" in merged["agent"]
    assert (tmp_path / ".config" / "opencode" / "prompts" / "sdd" / "sdd-init.md").exists()


def test_opencode_model_frontmatter_edges():
    assignment = {"sdd-apply": ModelAssignment("open", "m")}

    assert sdd._inject_opencode_model_frontmatter("body", "sdd-apply", assignment) == "body"
    unterminated = "---\ndescription: x\n"
    assert sdd._inject_opencode_model_frontmatter(unterminated, "sdd-apply", assignment) == unterminated
    existing = "---\ndescription: x\nmodel: a/b\n---\n"
    assert sdd._inject_opencode_model_frontmatter(existing, "sdd-apply", assignment) == existing


def _apply_permissions_uninstall(home: Path) -> uninstall.Result:
    service = uninstall.Service(home_dir=str(home))
    operations, targets = service._component_operations(OpenCodeAdapter(), ComponentID.PERMISSIONS)
    return service._execute_plan((targets, operations), [])


class TestPermissionsUninstall:
    def test_install_then_uninstall_roundtrip(self, tmp_path):
        permissions.inject(str(tmp_path), OpenCodeAdapter())
        path = _config_path(tmp_path)
        assert path.exists()

        _apply_permissions_uninstall(tmp_path)

        assert not path.exists()

    def test_removes_dxrk_rules_and_preserves_user_config(self, tmp_path):
        user_rule = {"action": "edit", "resource": "src/**", "effect": "allow"}
        user_policy = {"action": "provider.use", "resource": "acme-*", "effect": "deny"}
        path = _write_config(
            tmp_path,
            {
                "$schema": "https://opencode.ai/config.json",
                "mcp": {"servers": {"keep": {"type": "remote", "url": "https://example.test/mcp"}}},
                "permissions": [user_rule, *permissions._OPENCODE_V2_PERMISSIONS],
                "policies": [user_policy, *permissions._OPENCODE_V2_POLICIES],
            },
        )

        _apply_permissions_uninstall(tmp_path)

        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["permissions"] == [user_rule]
        assert data["policies"] == [user_policy]
        assert data["$schema"] == "https://opencode.ai/config.json"
        assert data["mcp"]["servers"]["keep"]["url"] == "https://example.test/mcp"

    def test_deletes_permissions_key_when_no_rules_remain(self, tmp_path):
        path = _write_config(
            tmp_path,
            {
                "$schema": "https://opencode.ai/config.json",
                "permissions": list(permissions._OPENCODE_V2_PERMISSIONS),
            },
        )

        _apply_permissions_uninstall(tmp_path)

        data = json.loads(path.read_text(encoding="utf-8"))
        assert "permissions" not in data
        assert data["$schema"] == "https://opencode.ai/config.json"

    def test_deletes_policies_key_when_no_policies_remain(self, tmp_path):
        path = _write_config(
            tmp_path,
            {
                "$schema": "https://opencode.ai/config.json",
                "policies": list(permissions._OPENCODE_V2_POLICIES),
            },
        )

        _apply_permissions_uninstall(tmp_path)

        data = json.loads(path.read_text(encoding="utf-8"))
        assert "policies" not in data
        assert data["$schema"] == "https://opencode.ai/config.json"

    def test_removes_policies_when_permissions_key_is_absent(self, tmp_path):
        user_policy = {"action": "provider.use", "resource": "acme-*", "effect": "deny"}
        path = _write_config(
            tmp_path,
            {"policies": [user_policy, *permissions._OPENCODE_V2_POLICIES]},
        )

        _apply_permissions_uninstall(tmp_path)

        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["policies"] == [user_policy]

    def test_drops_file_when_only_managed_v2_entries_remain(self, tmp_path):
        path = _write_config(
            tmp_path,
            {
                "permissions": list(permissions._OPENCODE_V2_PERMISSIONS),
                "policies": list(permissions._OPENCODE_V2_POLICIES),
            },
        )

        _apply_permissions_uninstall(tmp_path)

        assert not path.exists()

    def test_legacy_settings_json_is_left_untouched(self, tmp_path):
        legacy = tmp_path / ".config" / "opencode" / "settings.json"
        legacy.parent.mkdir(parents=True)
        legacy.write_text('{"permission": {"bash": {"*": "allow"}}}', encoding="utf-8")
        permissions.inject(str(tmp_path), OpenCodeAdapter())

        _apply_permissions_uninstall(tmp_path)

        assert legacy.read_text(encoding="utf-8") == '{"permission": {"bash": {"*": "allow"}}}'

    def test_uninstall_is_idempotent(self, tmp_path):
        user_rule = {"action": "edit", "resource": "src/**", "effect": "allow"}
        user_policy = {"action": "provider.use", "resource": "acme-*", "effect": "deny"}
        path = _write_config(
            tmp_path,
            {
                "permissions": [user_rule, *permissions._OPENCODE_V2_PERMISSIONS],
                "policies": [user_policy, *permissions._OPENCODE_V2_POLICIES],
            },
        )

        _apply_permissions_uninstall(tmp_path)
        first = path.read_bytes()
        _apply_permissions_uninstall(tmp_path)

        assert path.read_bytes() == first
        assert json.loads(first) == {"permissions": [user_rule], "policies": [user_policy]}

    def test_missing_config_file_is_noop(self, tmp_path):
        path = _config_path(tmp_path)
        service = uninstall.Service(home_dir=str(tmp_path))
        operations, targets = service._component_operations(OpenCodeAdapter(), ComponentID.PERMISSIONS)

        assert str(path) in targets
        assert [op.apply(str(path)) for op in operations] == [(False, False, None)]
        assert not path.exists()

    @pytest.mark.parametrize(
        "payload",
        [
            b"{not valid json",
            b'["not", "an", "object"]',
            b'{"permissions": {"bash": {"*": "allow"}}}',
            b'{"policies": {"x": 1}}',
            b'{"permissions": [], "policies": "nope", "keep": 1}',
        ],
    )
    def test_invalid_or_non_list_payload_is_left_untouched(self, tmp_path, payload):
        path = _config_path(tmp_path)
        path.parent.mkdir(parents=True)
        path.write_bytes(payload)

        _apply_permissions_uninstall(tmp_path)

        assert path.read_bytes() == payload

    def test_read_error_is_reported(self, tmp_path, monkeypatch):
        path = _write_config(tmp_path, {"permissions": []})
        service = uninstall.Service(home_dir=str(tmp_path))
        operations, _ = service._component_operations(OpenCodeAdapter(), ComponentID.PERMISSIONS)
        monkeypatch.setattr(
            uninstall,
            "_read_managed_file",
            lambda p: (_ for _ in ()).throw(OSError("denied")),
        )

        assert operations[0].apply(str(path)) == (False, False, "denied")


def test_claude_permissions_uninstall_still_removes_settings_key(tmp_path):
    from dxrk.agents.claude.adapter import ClaudeAdapter

    adapter = ClaudeAdapter()
    permissions.inject(str(tmp_path), adapter)
    settings = tmp_path / ".claude" / "settings.json"
    assert "permissions" in json.loads(settings.read_text(encoding="utf-8"))

    service = uninstall.Service(home_dir=str(tmp_path))
    operations, targets = service._component_operations(adapter, ComponentID.PERMISSIONS)
    service._execute_plan((targets, operations), [])

    assert not settings.exists()


def test_non_opencode_agent_without_settings_path_is_noop(tmp_path):
    from dxrk.agents.claude.adapter import ClaudeAdapter

    class NoSettingsClaudeAdapter(ClaudeAdapter):
        def settings_path(self, home_dir: str = "") -> str:
            return ""

    service = uninstall.Service(home_dir=str(tmp_path))
    operations, targets = service._component_operations(NoSettingsClaudeAdapter(), ComponentID.PERMISSIONS)

    assert operations == []
    assert targets == []
