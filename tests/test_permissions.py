# SPDX-License-Identifier: MIT
from __future__ import annotations

import json
import os

from dxrk.components import permissions
from dxrk.models import AgentID


def make_fake_adapter(agent_id: AgentID, settings_path: str | None = ".config/app/settings.json"):
    class FakeAdapter:
        agent = agent_id

        def settings_path(self, home_dir: str) -> str:
            if settings_path is None:
                return ""
            return os.path.join(home_dir, settings_path)

    return FakeAdapter()


class TestInject:
    def test_returns_empty_when_no_settings_path(self, tmp_path):
        adapter = make_fake_adapter(AgentID.CLAUDE_CODE, settings_path=None)
        result = permissions.inject(str(tmp_path), adapter)
        assert result.Changed is False
        assert result.Files == []

    def test_returns_empty_for_unsupported_agent(self, tmp_path):
        adapter = make_fake_adapter(AgentID.KIRO_IDE)
        result = permissions.inject(str(tmp_path), adapter)
        assert result.Changed is False

    def test_injects_claude_permissions(self, tmp_path):
        adapter = make_fake_adapter(AgentID.CLAUDE_CODE)
        result = permissions.inject(str(tmp_path), adapter)
        assert result.Changed is True
        assert len(result.Files) == 1
        settings = tmp_path / ".config" / "app" / "settings.json"
        assert settings.exists()
        data = json.loads(settings.read_text())
        assert "permissions" in data
        assert data["permissions"]["defaultMode"] == "bypassPermissions"

    def test_injects_opencode_permissions(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        result = permissions.inject(str(tmp_path), OpenCodeAdapter())
        assert result.Changed is True
        config = tmp_path / ".config" / "opencode" / "opencode.json"
        data = json.loads(config.read_text())
        assert data["permissions"][0] == {"action": "shell", "resource": "*", "effect": "allow"}
        assert "permission" not in data
        assert not (tmp_path / ".config" / "opencode" / "settings.json").exists()

    def test_idempotent(self, tmp_path):
        adapter = make_fake_adapter(AgentID.CLAUDE_CODE)
        permissions.inject(str(tmp_path), adapter)
        result = permissions.inject(str(tmp_path), adapter)
        assert result.Changed is False


class TestAgentOverlay:
    def test_claude_overlay(self):
        from dxrk.components.permissions import _agent_overlay

        overlay = _agent_overlay(AgentID.CLAUDE_CODE)
        assert overlay is not None
        data = json.loads(overlay)
        assert data["permissions"]["defaultMode"] == "bypassPermissions"

    def test_opencode_overlay_is_v2(self):
        from dxrk.components.permissions import _agent_overlay

        overlay = _agent_overlay(AgentID.OPENCODE)
        assert overlay is not None
        data = json.loads(overlay)
        assert "permission" not in data
        assert data["permissions"][0] == {"action": "shell", "resource": "*", "effect": "allow"}
        assert data["policies"] == [
            {"action": "tool.use", "resource": "read:**/secrets/**", "effect": "deny"},
            {"action": "tool.use", "resource": "read:**/credentials.json", "effect": "deny"},
            {"action": "tool.use", "resource": "read:secrets/**", "effect": "deny"},
            {"action": "tool.use", "resource": "read:credentials.json", "effect": "deny"},
        ]

    def test_kilocode_overlay_stays_v1(self):
        from dxrk.components.permissions import _agent_overlay

        overlay = _agent_overlay(AgentID.KILOCODE)
        assert overlay is not None
        data = json.loads(overlay)
        assert data["permission"]["bash"]["*"] == "allow"

    def test_gemini_overlay(self):
        from dxrk.components.permissions import _agent_overlay

        overlay = _agent_overlay(AgentID.GEMINI_CLI)
        assert overlay is not None
        data = json.loads(overlay)
        assert data["general"]["defaultApprovalMode"] == "auto_edit"

    def test_unsupported_returns_none(self):
        from dxrk.components.permissions import _agent_overlay

        assert _agent_overlay(AgentID.KIRO_IDE) is None


class TestOpenCodeV2Permissions:
    EXPECTED_RULES = [
        {"action": "shell", "resource": "*", "effect": "allow"},
        {"action": "shell", "resource": "git commit *", "effect": "ask"},
        {"action": "shell", "resource": "git push *", "effect": "ask"},
        {"action": "shell", "resource": "git push", "effect": "ask"},
        {"action": "shell", "resource": "git push --force *", "effect": "ask"},
        {"action": "shell", "resource": "git rebase *", "effect": "ask"},
        {"action": "shell", "resource": "git reset --hard *", "effect": "ask"},
        {"action": "read", "resource": "*", "effect": "allow"},
        {"action": "read", "resource": "*.env", "effect": "deny"},
        {"action": "read", "resource": "*.env.*", "effect": "deny"},
        {"action": "read", "resource": "**/.env", "effect": "deny"},
        {"action": "read", "resource": "**/.env.*", "effect": "deny"},
        {"action": "read", "resource": "**/secrets/**", "effect": "deny"},
        {"action": "read", "resource": "**/credentials.json", "effect": "deny"},
    ]
    EXPECTED_POLICIES = [
        {"action": "tool.use", "resource": "read:**/secrets/**", "effect": "deny"},
        {"action": "tool.use", "resource": "read:**/credentials.json", "effect": "deny"},
        {"action": "tool.use", "resource": "read:secrets/**", "effect": "deny"},
        {"action": "tool.use", "resource": "read:credentials.json", "effect": "deny"},
    ]

    @staticmethod
    def _config_path(tmp_path):
        return tmp_path / ".config" / "opencode" / "opencode.json"

    def test_writes_exact_v2_rules_in_order(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        result = permissions.inject(str(tmp_path), OpenCodeAdapter())

        config_path = self._config_path(tmp_path)
        assert result.Changed is True
        assert result.Files == [str(config_path)]
        data = json.loads(config_path.read_text(encoding="utf-8"))
        assert data["permissions"] == self.EXPECTED_RULES
        assert data["policies"] == self.EXPECTED_POLICIES
        assert "permission" not in data

    def test_appends_after_existing_permissions_and_skips_duplicates(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        config_path = self._config_path(tmp_path)
        config_path.parent.mkdir(parents=True)
        existing_rule = {"action": "edit", "resource": "src/**", "effect": "allow"}
        existing_policy = {"action": "provider.use", "resource": "acme-*", "effect": "deny"}
        payload = {
            "$schema": "https://opencode.ai/config.json",
            "mcp": {"servers": {"keep": {"type": "remote", "url": "https://example.test/mcp"}}},
            "permissions": [existing_rule, self.EXPECTED_RULES[0]],
            "policies": [existing_policy, self.EXPECTED_POLICIES[0]],
        }
        config_path.write_text(json.dumps(payload), encoding="utf-8")

        result = permissions.inject(str(tmp_path), OpenCodeAdapter())

        data = json.loads(config_path.read_text(encoding="utf-8"))
        assert result.Changed is True
        assert data["$schema"] == payload["$schema"]
        assert data["mcp"] == payload["mcp"]
        assert data["permissions"] == [existing_rule, *self.EXPECTED_RULES]
        assert data["policies"] == [existing_policy, *self.EXPECTED_POLICIES]

    def test_only_missing_policies_triggers_change(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        config_path = self._config_path(tmp_path)
        config_path.parent.mkdir(parents=True)
        user_policy = {"action": "provider.use", "resource": "acme-*", "effect": "deny"}
        payload = {
            "permissions": list(self.EXPECTED_RULES),
            "policies": [self.EXPECTED_POLICIES[0], user_policy],
        }
        config_path.write_text(json.dumps(payload), encoding="utf-8")

        result = permissions.inject(str(tmp_path), OpenCodeAdapter())

        data = json.loads(config_path.read_text(encoding="utf-8"))
        assert result.Changed is True
        assert data["permissions"] == self.EXPECTED_RULES
        assert data["policies"] == [self.EXPECTED_POLICIES[0], user_policy, *self.EXPECTED_POLICIES[1:]]

    def test_only_missing_permissions_triggers_change(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        config_path = self._config_path(tmp_path)
        config_path.parent.mkdir(parents=True)
        user_rule = {"action": "edit", "resource": "src/**", "effect": "allow"}
        payload = {
            "permissions": [self.EXPECTED_RULES[0], user_rule],
            "policies": list(self.EXPECTED_POLICIES),
        }
        config_path.write_text(json.dumps(payload), encoding="utf-8")

        result = permissions.inject(str(tmp_path), OpenCodeAdapter())

        data = json.loads(config_path.read_text(encoding="utf-8"))
        assert result.Changed is True
        assert data["permissions"] == [self.EXPECTED_RULES[0], user_rule, *self.EXPECTED_RULES[1:]]
        assert data["policies"] == self.EXPECTED_POLICIES

    def test_second_run_is_idempotent(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        adapter = OpenCodeAdapter()
        assert permissions.inject(str(tmp_path), adapter).Changed is True
        config_path = self._config_path(tmp_path)
        after_first = config_path.read_bytes()

        second = permissions.inject(str(tmp_path), adapter)

        assert second.Changed is False
        assert config_path.read_bytes() == after_first

    def test_does_not_touch_legacy_settings_json(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        legacy = tmp_path / ".config" / "opencode" / "settings.json"
        legacy.parent.mkdir(parents=True)
        legacy.write_text('{"permission": {"bash": {"*": "allow"}}}', encoding="utf-8")

        permissions.inject(str(tmp_path), OpenCodeAdapter())

        assert legacy.read_text(encoding="utf-8") == '{"permission": {"bash": {"*": "allow"}}}'

    def test_empty_file_is_initialized(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        config_path = self._config_path(tmp_path)
        config_path.parent.mkdir(parents=True)
        config_path.write_bytes(b"")

        assert permissions.inject(str(tmp_path), OpenCodeAdapter()).Changed is True
        data = json.loads(config_path.read_text(encoding="utf-8"))
        assert data["permissions"] == self.EXPECTED_RULES
        assert data["policies"] == self.EXPECTED_POLICIES

    def test_invalid_json_is_left_untouched(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        config_path = self._config_path(tmp_path)
        config_path.parent.mkdir(parents=True)
        config_path.write_bytes(b"{not valid json")

        result = permissions.inject(str(tmp_path), OpenCodeAdapter())

        assert result.Changed is False
        assert config_path.read_bytes() == b"{not valid json"

    def test_non_object_json_is_left_untouched(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        config_path = self._config_path(tmp_path)
        config_path.parent.mkdir(parents=True)
        config_path.write_bytes(b'["not", "an", "object"]')

        result = permissions.inject(str(tmp_path), OpenCodeAdapter())

        assert result.Changed is False
        assert config_path.read_bytes() == b'["not", "an", "object"]'

    def test_non_list_permissions_is_left_untouched(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        config_path = self._config_path(tmp_path)
        config_path.parent.mkdir(parents=True)
        payload = b'{"permissions": {"bash": {"*": "allow"}}, "keep": 1}'
        config_path.write_bytes(payload)

        result = permissions.inject(str(tmp_path), OpenCodeAdapter())

        assert result.Changed is False
        assert config_path.read_bytes() == payload

    def test_non_list_policies_is_left_untouched(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        config_path = self._config_path(tmp_path)
        config_path.parent.mkdir(parents=True)
        payload = b'{"permissions": [], "policies": {"x": 1}, "keep": 1}'
        config_path.write_bytes(payload)

        result = permissions.inject(str(tmp_path), OpenCodeAdapter())

        assert result.Changed is False
        assert config_path.read_bytes() == payload

    def test_managed_paths_use_v2_config(self, tmp_path):
        from dxrk.agents.opencode.adapter import OpenCodeAdapter

        assert permissions.managed_paths(OpenCodeAdapter(), str(tmp_path)) == [str(self._config_path(tmp_path))]

    def test_skips_write_when_adapter_has_no_config_path(self, tmp_path):
        class AdapterWithoutPath:
            agent = AgentID.OPENCODE

        result = permissions.inject(str(tmp_path), AdapterWithoutPath())

        assert result.Changed is False
        assert result.Files == []

    def test_kilocode_keeps_legacy_settings_overlay(self, tmp_path):
        from dxrk.agents.kilocode.adapter import KiloCodeAdapter

        result = permissions.inject(str(tmp_path), KiloCodeAdapter())

        settings = tmp_path / ".config" / "kilo" / "opencode.json"
        data = json.loads(settings.read_text(encoding="utf-8"))
        assert result.Changed is True
        assert result.Files == [str(settings)]
        assert data["permission"]["bash"]["*"] == "allow"
        assert "permissions" not in data
        assert "policies" not in data
        assert not (tmp_path / ".config" / "opencode").exists()


class TestPermissionsFile:
    def test_cursor_writes_permissions_json(self, tmp_path):
        from dxrk.agents.cursor.adapter import CursorAdapter

        home = str(tmp_path)
        result = permissions.inject(home, CursorAdapter())
        dest = os.path.join(home, ".cursor", "permissions.json")
        assert dest in result.Files
        with open(dest, encoding="utf-8") as f:
            data = json.load(f)
        assert "git" in data["terminalAllowlist"]
        assert data["mcpAllowlist"] == ["DXRK_MEMORY", "context7"]

    def test_cursor_inject_is_idempotent(self, tmp_path):
        from dxrk.agents.cursor.adapter import CursorAdapter

        home = str(tmp_path)
        permissions.inject(home, CursorAdapter())
        second = permissions.inject(home, CursorAdapter())
        assert second.Changed is False

    def test_kiro_writes_yaml_once(self, tmp_path):
        from dxrk.agents.kiro.adapter import KiroAdapter

        home = str(tmp_path)
        result = permissions.inject(home, KiroAdapter())
        dest = os.path.join(home, ".kiro", "settings", "permissions.yaml")
        assert dest in result.Files
        with open(dest, encoding="utf-8") as f:
            content = f.read()
        assert "DXRK_MEMORY" in content

    def test_kiro_keeps_existing_yaml(self, tmp_path):
        from dxrk.agents.kiro.adapter import KiroAdapter

        home = str(tmp_path)
        dest = os.path.join(home, ".kiro", "settings", "permissions.yaml")
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "w", encoding="utf-8") as f:
            f.write("# user rules\n")
        result = permissions.inject(home, KiroAdapter())
        assert result.Changed is False
        with open(dest, encoding="utf-8") as f:
            assert f.read() == "# user rules\n"

    def test_managed_paths(self, tmp_path):
        from dxrk.agents.claude.adapter import ClaudeAdapter
        from dxrk.agents.cursor.adapter import CursorAdapter
        from dxrk.agents.kiro.adapter import KiroAdapter

        home = str(tmp_path)
        assert permissions.managed_paths(CursorAdapter(), home) == [os.path.join(home, ".cursor", "permissions.json")]
        assert permissions.managed_paths(KiroAdapter(), home) == [
            os.path.join(home, ".kiro", "settings", "permissions.yaml")
        ]
        assert permissions.managed_paths(ClaudeAdapter(), home) == [os.path.join(home, ".claude", "settings.json")]
