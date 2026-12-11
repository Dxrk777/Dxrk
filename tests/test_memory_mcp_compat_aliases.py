# SPDX-License-Identifier: MIT
"""Claude-era ``mem_*`` compatibility aliases for OpenCode SDD templates.

The SDD agent templates call ``mem_search``, ``mem_get_observation``,
``mem_save`` and ``mem_update``. These aliases map those calls onto the
canonical ``dxrk_memory_*`` handlers so the templates work unchanged.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest

from dxrk.memory.mcp_handlers import TOOL_HANDLERS
from dxrk.memory.mcp_server import _MCP_WRITE_TOOLS, TOOLS, _dispatch, _handle_tool

ALIASES = {"mem_search", "mem_get_observation", "mem_save", "mem_update"}


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DXRK_TENANT", raising=False)
    monkeypatch.delenv("DXRK_USER", raising=False)


@pytest.fixture
def malla(tmp_path: Path) -> str:
    return str(tmp_path / "malla")


def _call(name: str, args: dict[str, Any], malla: str) -> dict[str, Any]:
    return _handle_tool(name, {**args, "malla": malla})


def _save(malla: str, **overrides: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "title": "sdd/change/tasks",
        "topic_key": "sdd/change/tasks",
        "type": "architecture",
        "project": "proj",
        "scope": "project",
        "capture_prompt": False,
        "content": "# Tasks\n- [ ] one",
    }
    args.update(overrides)
    return _call("mem_save", args, malla)


def test_aliases_are_exposed_and_registered() -> None:
    assert ALIASES <= set(TOOLS)
    assert ALIASES <= set(TOOL_HANDLERS)


def test_save_and_update_are_write_tools() -> None:
    assert {"mem_save", "mem_update"} <= _MCP_WRITE_TOOLS


def test_save_search_get_roundtrip(malla: str) -> None:
    saved = _save(malla)

    assert saved["ok"] is True
    assert saved["id"] == saved["recall_id"]
    assert saved["partition"] == "sdd"
    assert saved["subgroup"] == "sdd/change/tasks"
    assert saved["type"] == "architecture"
    assert saved["superseded"] is None

    found = _call(
        "mem_search",
        {"query": "sdd/change/tasks", "project": "proj", "scope": "project", "limit": 3},
        malla,
    )
    assert found["count"] == 1
    assert found["results"][0]["id"] == saved["recall_id"]
    assert "Tasks" in found["results"][0]["content"]

    obs = _call("mem_get_observation", {"id": saved["recall_id"]}, malla)
    assert obs["observation"]["id"] == saved["recall_id"]
    assert obs["observation"]["content"] == "# Tasks\n- [ ] one"
    assert obs["recall"]["id"] == saved["recall_id"]


def test_dispatch_alias_tool_through_jsonrpc(malla: str) -> None:
    saved = _save(malla)

    resp = _dispatch(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "mem_get_observation",
                "arguments": {"id": saved["recall_id"], "malla": malla},
            },
        }
    )

    assert resp is not None
    assert resp["result"]["isError"] is False


def test_search_free_text_falls_back_to_hybrid(malla: str) -> None:
    _call("mem_save", {"title": "notes/alpha", "content": "needle alpha beta gamma"}, malla)

    found = _call("mem_search", {"query": "needle alpha", "limit": 2}, malla)

    assert found["count"] >= 1
    assert any("needle alpha" in row["content"] for row in found["results"])


def test_search_prefix_returns_all_artifacts(malla: str) -> None:
    _save(malla, title="sdd/change/proposal", topic_key="sdd/change/proposal", content="content proposal")
    _save(malla, title="sdd/change/spec", topic_key="sdd/change/spec", content="content spec")

    found = _call("mem_search", {"query": "sdd/change/"}, malla)

    assert {row["topic_key"] for row in found["results"]} == {
        "sdd/change/proposal",
        "sdd/change/spec",
    }


def test_search_sdd_prefix_miss_returns_empty(malla: str) -> None:
    _call("mem_save", {"title": "notes/alpha", "content": "alpha beta"}, malla)

    found = _call("mem_search", {"query": "sdd/missing/"}, malla)

    assert found["count"] == 0


def test_search_exact_topic_sorts_newest_first_and_limits(malla: str) -> None:
    _call(
        "dxrk_memory_add_recall",
        {"partition": "sdd", "subgroup": "sdd/change/spec", "content": "old revision", "source_file": "old"},
        malla,
    )
    time.sleep(0.002)
    _call(
        "dxrk_memory_add_recall",
        {"partition": "sdd", "subgroup": "sdd/change/spec", "content": "new revision", "source_file": "new"},
        malla,
    )

    found = _call("mem_search", {"query": "sdd/change/spec", "limit": 1}, malla)

    assert found["count"] == 1
    assert found["results"][0]["content"] == "new revision"


def test_search_with_explicit_subgroup_uses_filtered_hybrid(malla: str) -> None:
    _save(malla, title="sdd/change/spec", topic_key="sdd/change/spec", content="dark mode spec")

    found = _call("mem_search", {"query": "dark mode", "subgroup": "sdd/change/spec"}, malla)

    assert found["count"] == 1
    assert found["results"][0]["topic_key"] == "sdd/change/spec"


def test_search_sdd_query_with_explicit_subgroup_uses_hybrid(malla: str) -> None:
    _save(
        malla,
        title="sdd/change/spec",
        topic_key="sdd/change/spec",
        content="sdd/change/spec dark mode",
    )

    found = _call(
        "mem_search",
        {"query": "sdd/change/spec", "subgroup": "sdd/change/spec"},
        malla,
    )

    assert found["count"] == 1
    assert found["results"][0]["topic_key"] == "sdd/change/spec"


def test_search_invalid_limit_defaults(malla: str) -> None:
    _save(malla)

    found = _call("mem_search", {"query": "sdd/change/tasks", "limit": "not-a-number"}, malla)

    assert found["count"] == 1


@pytest.mark.parametrize("args", [{}, {"query": "  "}, {"query": 123}])
def test_search_requires_query(args: dict[str, Any], malla: str) -> None:
    res = _call("mem_search", args, malla)

    assert res == {"error": "query is required"}


@pytest.mark.parametrize("args", [{}, {"id": "  "}, {"id": 123}])
def test_get_observation_requires_id(args: dict[str, Any], malla: str) -> None:
    res = _call("mem_get_observation", args, malla)

    assert res == {"error": "id is required"}


def test_get_observation_unknown_id_is_error(malla: str) -> None:
    res = _call("mem_get_observation", {"id": "recall_missing"}, malla)

    assert res == {"error": "observation not found: recall_missing"}


@pytest.mark.parametrize("id_key", ["observation_id", "recall_id"])
def test_get_observation_accepts_legacy_id_keys(id_key: str, malla: str) -> None:
    saved = _save(malla)

    res = _call("mem_get_observation", {id_key: saved["recall_id"]}, malla)

    assert res["observation"]["id"] == saved["recall_id"]


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({}, "title is required"),
        ({"title": "  "}, "title is required"),
        ({"title": 123}, "title is required"),
        ({"title": "note"}, "content is required"),
        ({"title": "note", "content": "  "}, "content is required"),
        ({"title": "note", "content": "body", "memory": "other"}, "ok"),
    ],
)
def test_save_validates_required_fields(args: dict[str, Any], message: str, malla: str) -> None:
    res = _call("mem_save", args, malla)

    if message == "ok":
        assert res["ok"] is True
    else:
        assert res == {"error": message}


def test_save_accepts_memory_alias(malla: str) -> None:
    saved = _call("mem_save", {"title": "note", "memory": "payload"}, malla)

    assert saved["ok"] is True
    obs = _call("mem_get_observation", {"id": saved["recall_id"]}, malla)
    assert obs["observation"]["content"] == "payload"


def test_save_defaults_for_non_sdd_title(malla: str) -> None:
    saved = _call("mem_save", {"title": "plain note", "content": "data"}, malla)

    assert saved["partition"] == "default"
    assert saved["subgroup"] == "plain note"
    assert saved["type"] == "note"


def test_save_accepts_explicit_routing_and_importance(malla: str) -> None:
    saved = _call(
        "mem_save",
        {
            "title": "note",
            "content": "data",
            "topic_key": "sdd/custom/state",
            "partition": "custom",
            "subgroup": "sg",
            "source_file": "f.md",
            "chunk_index": "2",
            "importance": 0.9,
        },
        malla,
    )

    assert saved["partition"] == "custom"
    assert saved["subgroup"] == "sg"
    assert saved["recall_id"].startswith("recall_custom_sg_")


def test_save_invalid_chunk_index_defaults_to_zero(malla: str) -> None:
    saved = _call("mem_save", {"title": "note", "content": "data", "chunk_index": "bad"}, malla)

    assert saved["ok"] is True


def test_save_same_topic_updates_without_duplicate(malla: str) -> None:
    first = _save(malla)
    second = _save(malla, content="revision 2")

    assert second["recall_id"] == first["recall_id"]
    assert second["superseded"] is None

    found = _call("mem_search", {"query": "sdd/change/tasks"}, malla)
    assert found["count"] == 1
    obs = _call("mem_get_observation", {"id": second["recall_id"]}, malla)
    assert obs["observation"]["content"] == "revision 2"


def test_save_changed_title_supersedes_previous(malla: str) -> None:
    first = _save(malla, title="old-title", content="revision 1")
    second = _save(malla, title="new-title", content="revision 2")

    assert second["superseded"] == first["recall_id"]
    assert second["recall_id"] != first["recall_id"]

    found = _call("mem_search", {"query": "sdd/change/tasks"}, malla)
    assert found["count"] == 1
    assert found["results"][0]["id"] == second["recall_id"]


def test_save_propagates_add_error(malla: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import dxrk.memory.mcp_handlers as handlers

    monkeypatch.setattr(handlers, "handle_add_recall", lambda args, path: {"error": "boom"})

    res = _call("mem_save", {"title": "note", "content": "data"}, malla)

    assert res == {"error": "boom"}


@pytest.mark.parametrize("id_key", ["id", "recall_id", "observation_id"])
def test_update_by_id_keys(id_key: str, malla: str) -> None:
    saved = _save(malla)

    res = _call("mem_update", {id_key: saved["recall_id"], "content": "updated"}, malla)

    assert res["ok"] is True
    assert res["id"] == saved["recall_id"]
    obs = _call("mem_get_observation", {"id": saved["recall_id"]}, malla)
    assert obs["observation"]["content"] == "updated"


def test_update_by_topic_key(malla: str) -> None:
    saved = _save(malla)

    res = _call("mem_update", {"topic_key": "sdd/change/tasks", "content": "updated"}, malla)

    assert res["id"] == saved["recall_id"]


def test_update_by_title_fallback(malla: str) -> None:
    saved = _call("mem_save", {"title": "plain note", "content": "data"}, malla)

    res = _call("mem_update", {"title": "plain note", "memory": "updated"}, malla)

    assert res["id"] == saved["recall_id"]


def test_update_by_topic_key_explicit_partition(malla: str) -> None:
    saved = _call(
        "mem_save",
        {"title": "note", "content": "data", "partition": "custom", "subgroup": "sg"},
        malla,
    )

    res = _call("mem_update", {"topic_key": "sg", "partition": "custom", "content": "updated"}, malla)

    assert res["id"] == saved["recall_id"]


def test_update_unknown_topic_is_error(malla: str) -> None:
    res = _call("mem_update", {"topic_key": "sdd/missing/tasks", "content": "updated"}, malla)

    assert res == {"error": "observation not found for topic_key: sdd/missing/tasks"}


def test_update_unknown_id_propagates_error(malla: str) -> None:
    res = _call("mem_update", {"id": "recall_missing", "content": "updated"}, malla)

    assert res == {"error": "not found recall_missing"}


@pytest.mark.parametrize("args", [{}, {"id": "recall_x"}, {"content": "  "}])
def test_update_validates_required_fields(args: dict[str, Any], malla: str) -> None:
    res = _call("mem_update", args, malla)

    assert res == {"error": "content is required"}


def test_update_requires_id_or_topic_key(malla: str) -> None:
    res = _call("mem_update", {"content": "updated"}, malla)

    assert res == {"error": "id or topic_key is required"}
