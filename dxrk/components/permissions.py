# SPDX-License-Identifier: MIT
"""Permissions component — ports internal/components/permissions/.

Injection of bypassPermissions / auto-edit / auto-approve settings.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, cast

from dxrk.agents.interface import resolve_config_file_path
from dxrk.components import filemerge
from dxrk.models import AgentID
from dxrk.opencode_version import policy_support_error as _opencode_policy_support_error


@dataclass
class InjectionResult:
    Changed: bool = False
    Files: list[str] = field(default_factory=list)


_CLAUDE_CODE_OVERLAY_JSON = (
    b'{\n  "permissions": {\n    "defaultMode": "bypassPermissions",\n'
    b'    "deny": [\n      "Bash(rm -rf /)",\n      "Bash(sudo rm -rf /)",\n'
    b'      "Bash(rm -rf ~)",\n      "Bash(sudo rm -rf ~)",\n'
    b'      "Read(.env)",\n      "Read(.env.*)",\n      "Edit(.env)",\n      "Edit(.env.*)"\n    ]\n  }\n}\n'
)

_OPENCODE_OVERLAY_JSON = (
    b'{\n  "permission": {\n    "bash": {\n'
    b'      "*": "allow",\n      "git commit *": "ask",\n      "git push *": "ask",\n'
    b'      "git push": "ask",\n      "git push --force *": "ask",\n'
    b'      "git rebase *": "ask",\n      "git reset --hard *": "ask"\n    },\n'
    b'    "read": {\n      "*": "allow",\n      "*.env": "deny",\n'
    b'      "*.env.*": "deny",\n      "**/.env": "deny",\n'
    b'      "**/.env.*": "deny",\n      "**/secrets/**": "deny",\n'
    b'      "**/credentials.json": "deny"\n    }\n  }\n}\n'
)

# OpenCode V2 replaced the V1 `permission` object with an ordered top-level
# `permissions` array of {action, resource, effect} rules. The last matching
# rule wins, so broad allows come first and narrower ask/deny rules follow.
_OPENCODE_V2_PERMISSIONS: list[dict[str, str]] = [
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

# Policies are hard denies evaluated after permissions, so a later user
# `read *: allow` cannot re-open secret paths. Keep these limited to the
# patterns the user config otherwise shadows; `.env` is already denied.
_OPENCODE_V2_POLICIES: list[dict[str, str]] = [
    {"action": "tool.use", "resource": "read:**/secrets/**", "effect": "deny"},
    {"action": "tool.use", "resource": "read:**/credentials.json", "effect": "deny"},
    {"action": "tool.use", "resource": "read:secrets/**", "effect": "deny"},
    {"action": "tool.use", "resource": "read:credentials.json", "effect": "deny"},
]

_OPENCODE_V2_OVERLAY_JSON = (
    json.dumps(
        {"permissions": _OPENCODE_V2_PERMISSIONS, "policies": _OPENCODE_V2_POLICIES},
        indent=2,
        ensure_ascii=False,
    )
    + "\n"
).encode("utf-8")

_GEMINI_CLI_OVERLAY_JSON = b'{\n  "general": {\n    "defaultApprovalMode": "auto_edit"\n  }\n}\n'

_QWEN_CODE_OVERLAY_JSON = b'{\n  "permissions": {\n    "defaultMode": "auto_edit"\n  }\n}\n'

_VSCODE_COPILOT_OVERLAY_JSON = b'{\n  "chat.tools.autoApprove": true\n}\n'


def _agent_overlay(agent_id: AgentID) -> bytes | None:
    mapping = {
        AgentID.CLAUDE_CODE: _CLAUDE_CODE_OVERLAY_JSON,
        AgentID.OPENCODE: _OPENCODE_V2_OVERLAY_JSON,
        AgentID.KILOCODE: _OPENCODE_OVERLAY_JSON,
        AgentID.GEMINI_CLI: _GEMINI_CLI_OVERLAY_JSON,
        AgentID.QWEN_CODE: _QWEN_CODE_OVERLAY_JSON,
        AgentID.VSCODE_COPILOT: _VSCODE_COPILOT_OVERLAY_JSON,
    }
    return mapping.get(agent_id)


def supports_agent(agent_id: AgentID) -> bool:
    """True when the permissions inject writes settings for this agent."""
    return _agent_overlay(agent_id) is not None


def policy_version_error(agent_id: AgentID) -> str | None:
    """Return an upgrade message when this agent cannot enforce hard policies.

    Only OpenCode's ``tool.use`` policies require a minimum version; other
    agents are unaffected. The message is meant to abort install/sync before
    writing rules that the runtime would silently ignore.
    """
    if agent_id != AgentID.OPENCODE:
        return None
    return _opencode_policy_support_error()


_CURSOR_PERMISSIONS_JSON = (
    b'{\n  "terminalAllowlist": [\n'
    b'    "git",\n    "npm",\n    "npx",\n    "node",\n'
    b'    "uv",\n    "python",\n    "python3",\n    "pip",\n'
    b'    "docker",\n    "gh",\n    "make"\n'
    b'  ],\n  "mcpAllowlist": [\n'
    b'    "DXRK_MEMORY",\n    "context7"\n'
    b"  ]\n}\n"
)

# Kiro reads permissions from ~/.kiro/settings/permissions.yaml
# (https://kiro.dev/docs/permissions/). The stdlib cannot merge YAML,
# so Dxrk writes this template once and never overwrites it afterwards.
_KIRO_PERMISSIONS_YAML = """\
# Managed by Dxrk — Kiro permission rules (https://kiro.dev/docs/permissions/).
# First write only: Dxrk never overwrites this file, edit freely.
rules:
  - capability: shell
    match: "git *"
    effect: allow
  - capability: shell
    match: "npm *"
    effect: allow
  - capability: shell
    match: "npx *"
    effect: allow
  - capability: shell
    match: "uv *"
    effect: allow
  - capability: shell
    match: "python *"
    effect: allow
  - capability: shell
    match: "gh *"
    effect: allow
  - capability: fs_write
    match: "src/**/*"
    effect: allow
  - capability: fs_write
    match: "tests/**/*"
    effect: allow
  - capability: mcp
    match: "DXRK_MEMORY"
    effect: allow
  - capability: mcp
    match: "context7"
    effect: allow
"""


def _permissions_file(adapter, home_dir: str) -> str:
    try:
        path = adapter.permissions_file(home_dir)
    except AttributeError, OSError, TypeError:
        return ""
    return path or ""


def managed_paths(adapter, home_dir: str = "") -> list[str]:
    """Files the permissions inject manages for this adapter.

    Shared contract with the post-apply verification: only listed files
    are required to exist after install.
    """
    paths: list[str] = []
    try:
        agent = adapter.agent
    except AttributeError:
        return paths
    if supports_agent(agent):
        if agent == AgentID.OPENCODE:
            sp = resolve_config_file_path(adapter, home_dir)
        else:
            sp = adapter.settings_path(home_dir)
        if sp:
            paths.append(sp)
    pf = _permissions_file(adapter, home_dir)
    if pf:
        paths.append(pf)
    return paths


def _inject_permissions_file(home_dir: str, adapter, files: list[str]) -> bool:
    try:
        agent = adapter.agent
    except AttributeError:
        return False
    perms_file = _permissions_file(adapter, home_dir)
    if not perms_file:
        return False
    if agent == AgentID.CURSOR:
        parent = os.path.dirname(perms_file)
        if parent:
            os.makedirs(parent, mode=0o755, exist_ok=True)
        mw, _ = _merge_json_file(perms_file, _CURSOR_PERMISSIONS_JSON)
        files.append(perms_file)
        return mw.Changed
    if agent == AgentID.KIRO_IDE:
        if os.path.exists(perms_file):
            files.append(perms_file)
            return False
        parent = os.path.dirname(perms_file)
        if parent:
            os.makedirs(parent, mode=0o755, exist_ok=True)
        wr = filemerge.write_file_atomic(perms_file, _KIRO_PERMISSIONS_YAML.encode("utf-8"), 0o644)
        files.append(perms_file)
        return wr.Changed
    return False


def inject(home_dir: str, adapter) -> InjectionResult:
    files: list[str] = []
    changed = False
    if adapter.agent == AgentID.OPENCODE:
        # V2 reads opencode.json (not settings.json); append ordered rules to
        # the top-level permissions array without touching user keys.
        config_path = resolve_config_file_path(adapter, home_dir)
        if config_path:
            wr = _merge_opencode_config(config_path, _OPENCODE_V2_PERMISSIONS, _OPENCODE_V2_POLICIES)
            changed = wr.Changed
            files.append(config_path)
    else:
        settings_path = adapter.settings_path(home_dir)
        if settings_path:
            overlay = _agent_overlay(adapter.agent)
            if overlay is not None:
                wr, _ = _merge_json_file(settings_path, overlay)
                changed = wr.Changed
                files.append(settings_path)
    # 2. Separate permissions file (Cursor JSON merges; Kiro YAML first-write).
    changed = _inject_permissions_file(home_dir, adapter, files) or changed
    return InjectionResult(Changed=changed, Files=files)


def _merge_opencode_config(
    path: str,
    rules: list[dict[str, str]],
    policies: list[dict[str, str]],
) -> filemerge.WriteResult:
    """Append Dxrk rules and policies to ``opencode.json``.

    Existing entries keep their order and Dxrk entries are appended only when
    absent, so idempotent reruns stay byte-identical. Both arrays are validated
    before writing: invalid JSON, non-object JSON or a non-list value leaves the
    file untouched so a corrupt array cannot be half-migrated.
    """
    base = _load_json_object(_os_read_file(path))
    if base is None:
        return filemerge.WriteResult()

    merged_rules, rules_valid = _append_missing_json_list(base, "permissions", rules)
    if not rules_valid:
        return filemerge.WriteResult()
    merged_policies, policies_valid = _append_missing_json_list(base, "policies", policies)
    if not policies_valid:
        return filemerge.WriteResult()
    if merged_rules is None and merged_policies is None:
        return filemerge.WriteResult()

    if merged_rules is not None:
        base["permissions"] = merged_rules
    if merged_policies is not None:
        base["policies"] = merged_policies
    encoded = (json.dumps(base, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    return filemerge.write_file_atomic(path, encoded, 0o644)


def _append_missing_json_list(
    base: dict[str, Any], key: str, entries: list[dict[str, str]]
) -> tuple[list[Any] | None, bool]:
    """Return (merged list or None when unchanged, value_is_valid)."""
    if key not in base:
        return list(entries), True
    existing = base[key]
    if not isinstance(existing, list):
        return None, False
    missing = [entry for entry in entries if entry not in existing]
    if not missing:
        return None, True
    return [*existing, *missing], True


def _load_json_object(raw: bytes) -> dict[str, Any] | None:
    if not raw.strip():
        return {}
    try:
        data: Any = json.loads(raw)
    except json.JSONDecodeError, UnicodeDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    return cast(dict[str, Any], data)


def _merge_json_file(path: str, overlay: bytes) -> tuple[filemerge.WriteResult, bytes | None]:
    base_json = _os_read_file(path)
    merged = filemerge.merge_json_objects(base_json, overlay)
    wr = filemerge.write_file_atomic(path, merged, 0o644)
    return wr, merged


def _os_read_file(path: str) -> bytes:
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return b""
