# SPDX-License-Identifier: MIT
"""Per-tool handlers for the DxrkMemory MCP server.

Each handler receives the raw ``arguments`` object from ``tools/call`` plus
the already-resolved malla path, and returns the exact payload the MCP
layer serializes. ``mcp_server._handle_tool`` owns validation, dispatch and
error capture; this module owns only tool behaviour.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from .graph import KnowledgeGraph
from .malla import DxrkMemory
from .search import sanitize_query
from .types import DxrkRecall

ToolHandler = Callable[[dict[str, Any], str], dict[str, Any]]


# MCP reads project recall metadata: the score ledger ships truncated to
# the last entries (with score_ledger_dropped adjusted so the visible
# slice stays hash-chain verifiable) and the raw access_history list is
# replaced by its length — timestamps are bookkeeping, not read payload.
_MCP_LEDGER_LAST = 5


def _project_meta_for_mcp(meta: dict[str, Any]) -> dict[str, Any]:
    """Copy ``meta`` safe for MCP read responses (never mutates the input)."""
    m = dict(meta)
    m.pop("_embedding", None)
    hist = m.get("access_history")
    if isinstance(hist, list):
        m = {k: v for k, v in m.items() if k != "access_history"}
        m["access_history_len"] = len(hist)
    ledger = m.get("score_ledger")
    if isinstance(ledger, list) and len(ledger) > _MCP_LEDGER_LAST:
        kept = ledger[-_MCP_LEDGER_LAST:]
        dropped_raw = m.get("score_ledger_dropped")
        dropped = dropped_raw if isinstance(dropped_raw, int) and not isinstance(dropped_raw, bool) else 0
        m["score_ledger"] = kept
        m["score_ledger_dropped"] = max(0, dropped) + (len(ledger) - len(kept))
    return m


def _get_memory(malla_path: str) -> DxrkMemory:
    dm = DxrkMemory(malla_path)
    dm.init()
    return dm


def _get_kg(db_path: str | None = None) -> KnowledgeGraph:
    if db_path:
        return KnowledgeGraph(db_path)
    return KnowledgeGraph()


def handle_status(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    h = dm.health()
    cnt = dm.count()
    partitions = dm.list_partitions()
    spine = dm.status()
    return {
        "ok": h.get("ok"),
        "detail": h.get("detail"),
        "count": cnt,
        "partitions": partitions,
        "budgets": dm.budgets(),
        "malla_path": malla_path,
        "quarantined": spine.get("quarantined", 0),
        "quarantine_warning": spine.get("quarantine_warning", False),
        "checksum_mismatches": spine.get("checksum_mismatches", 0),
        "needs_rehash": spine.get("needs_rehash", 0),
        "merkle_root": spine.get("merkle_root", ""),
    }


def handle_search(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    q = str(args.get("query", "")).strip()
    # sanitize mirrors searcher guard
    q = sanitize_query(q)
    dm = _get_memory(malla_path)
    res = dm.search(
        q,
        partition=args.get("partition"),
        subgroup=args.get("subgroup"),
        n_results=int(args.get("n_results", 5)),
        since=args.get("since"),
        before=args.get("before"),
    )
    # normalize to list of docs for MCP clients expecting text
    return {"malla_path": malla_path, "query": q, "result": res}


def handle_add_recall(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    add_kwargs: dict[str, Any] = {}
    if args.get("supersedes") is not None:
        add_kwargs["supersedes"] = str(args.get("supersedes"))
    if args.get("importance") is not None:
        try:
            add_kwargs["importance"] = float(args.get("importance"))  # type: ignore[arg-type]
        except TypeError, ValueError:
            pass
    did = dm.add_recall(
        partition=str(args.get("partition", "default")),
        subgroup=str(args.get("subgroup", "general")),
        content=str(args.get("content", "")),
        source_file=str(args.get("source_file", "")),
        chunk_index=int(args.get("chunk_index", 0)),
        **add_kwargs,  # type: ignore[arg-type]
    )
    return {"recall_id": did, "malla_path": malla_path}


def handle_get_recall(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    got = dm.get_recall(str(args["recall_id"]))
    got_meta = got.get("metadata") if isinstance(got, dict) else None
    if isinstance(got, dict) and isinstance(got_meta, dict):
        projected_got = dict(got)
        projected_got["metadata"] = _project_meta_for_mcp(got_meta)
        got = projected_got
    return {"recall": got, "malla_path": malla_path}


def handle_list_recalls(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    # brute via search empty query filtered
    where_partition = args.get("partition")
    where_subgroup = args.get("subgroup")
    lim = int(args.get("limit", 20))
    recalls = dm.list_recalls(
        partition=where_partition if isinstance(where_partition, str) and where_partition else None,
        subgroup=where_subgroup if isinstance(where_subgroup, str) and where_subgroup else None,
        limit=lim,
        include_quarantined=bool(args.get("include_quarantined", False)),
    )
    out = []
    for recall in recalls:
        raw_meta = recall.get("metadata")
        projected = _project_meta_for_mcp(raw_meta) if isinstance(raw_meta, dict) else raw_meta
        if recall.get("quarantined"):
            out.append({"id": recall.get("id"), "metadata": projected, "quarantined": True})
        else:
            doc = recall.get("document")
            out.append(
                {
                    "id": recall.get("id"),
                    "document": str(doc)[:500] if isinstance(doc, str) else "",
                    "metadata": projected,
                }
            )
    return {"recalls": out, "count": len(out), "malla_path": malla_path}


def handle_update_recall(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    did = str(args["recall_id"])
    # fetch existing to preserve metadata if partial update
    existing = dm.get_recall(did)
    if existing is None:
        return {"error": f"not found {did}"}
    meta: dict[str, Any] = dict(existing.get("metadata") or {})  # type: ignore
    if args.get("partition"):
        meta["partition"] = str(args["partition"])  # type: ignore[index]
    if args.get("subgroup"):
        meta["subgroup"] = str(args["subgroup"])  # type: ignore[index]
    content = str(args.get("content", existing.get("document") or ""))  # type: ignore[arg-type]
    # Stable-id upsert: recall_id is the PK, so partition/subgroup/content changes
    # land on the same row. (A prior add_recall() pre-call created an
    # orphan recall under the new partition/subgroup via make_id hash.)
    partition = str(meta.get("partition") or "default")  # type: ignore[arg-type]
    subgroup = str(meta.get("subgroup") or "general")  # type: ignore[arg-type]
    meta["partition"] = partition
    meta["subgroup"] = subgroup
    meta.setdefault("source_file", did)
    meta.setdefault("chunk_index", 0)
    if content != (existing.get("document") or ""):
        meta["filed_at"] = datetime.now(UTC).isoformat()
        # Spine integrity: a content change invalidates the checksum —
        # rehash here so the read-path gate does not auto-quarantine
        # our own write.
        from .migrate import content_sha256_of, ensure_spine_defaults

        ensure_spine_defaults(meta)
        meta["content_sha256"] = content_sha256_of(content)
    col = dm._collection(create=False)  # type: ignore[attr-defined]
    col.upsert(documents=[content], ids=[did], metadatas=[meta])  # type: ignore[arg-type]
    # Phase 3: every write path enforces the per-partition budget — a
    # partition/subgroup move grows the destination partition, so cap it here.
    try:
        dm.enforce_partition_cap(partition)
    except Exception:
        pass
    return {"recall_id": did, "updated": True}


def handle_delete_recall(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    did = str(args["recall_id"])
    col = dm._collection(create=False)  # type: ignore[attr-defined]
    col.delete(ids=[did])
    return {"deleted": did}


def handle_check_duplicate(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    content = str(args.get("content", ""))
    try:
        threshold = float(args.get("threshold", 0.15))
    except TypeError, ValueError:
        threshold = 0.15
    dm = _get_memory(malla_path)
    # use search to approximate duplicate: exact containment either way
    # or high token overlap (>= threshold) against the top hit.
    sanitized = sanitize_query(content[:800])
    if not sanitized:
        return {"duplicate": False, "reason": "empty query"}
    res = dm.search(sanitized, n_results=3)
    hits = res.get("results", []) if isinstance(res, dict) else []
    if not isinstance(hits, list):
        hits = []
    duplicate = False
    top_preview: list[str] = []
    norm_content = content.strip().lower()
    content_tokens = {t for t in re.findall(r"\w{2,}", norm_content)}
    for h in hits:
        txt = h.get("text", "") if isinstance(h, dict) else ""
        if not isinstance(txt, str) or not txt:
            continue
        top_preview.append(txt[:200])
        norm_txt = txt.strip().lower()
        if norm_content and (norm_content in norm_txt or norm_txt in norm_content):
            duplicate = True
            break
        if content_tokens:
            hit_tokens = {t for t in re.findall(r"\w{2,}", norm_txt)}
            overlap = len(content_tokens & hit_tokens) / len(content_tokens)
            if overlap >= threshold:
                duplicate = True
                break
    return {"duplicate": duplicate, "top_docs": top_preview[:1]}


def handle_list_partitions(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    return {"partitions": dm.list_partitions(), "malla_path": malla_path}


def handle_list_subgroups(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    partition = args.get("partition")  # type: ignore[assignment]
    return {"subgroups": dm.list_subgroups(partition if isinstance(partition, str) else None), "malla_path": malla_path}  # type: ignore[arg-type]


def handle_taxonomy(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    partitions = dm.list_partitions()
    taxonomy: dict[str, Any] = {}
    for w in partitions:
        taxonomy[w] = dm.list_subgroups(w)
    return {"taxonomy": taxonomy, "partitions": partitions, "malla_path": malla_path}


def handle_mine(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    res = dm.mine(
        project_dir=str(args["project_dir"]),
        partition=str(args.get("partition", "default")),
        subgroup=str(args.get("subgroup", "general")),
        dry_run=bool(args.get("dry_run", False)),
    )
    return {"malla_path": malla_path, **res}


def handle_kg_query(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    kg = _get_kg(args.get("kg_path"))  # type: ignore[arg-type]
    kg_res = kg.query_entity(
        str(args["entity"]),
        as_of=args.get("as_of"),
        direction=str(args.get("direction", "both")),  # type: ignore[arg-type]
    )
    kg.close()
    return {"entity": args["entity"], "results": kg_res}


def handle_kg_add(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    kg = _get_kg(args.get("kg_path"))
    tid = kg.add_triple(
        str(args["subject"]),
        str(args["predicate"]),
        str(args["object"]),
        valid_from=args.get("valid_from"),
        valid_to=args.get("valid_to"),
    )
    kg.close()
    return {"triple_id": tid}


def handle_kg_invalidate(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    kg = _get_kg(args.get("kg_path"))
    kg.invalidate(str(args["subject"]), str(args["predicate"]), str(args["object"]), ended=args.get("ended"))
    kg.close()
    return {"invalidated": True}


def handle_kg_timeline(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    kg = _get_kg(args.get("kg_path"))
    tl = kg.timeline(args.get("entity") if isinstance(args.get("entity"), str) else None)
    kg.close()
    return {"timeline": tl}


def handle_kg_stats(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    kg = _get_kg(args.get("kg_path"))
    st = kg.stats()
    kg.close()
    return st


def handle_graph_stats(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    partitions = dm.list_partitions()
    # simple graph stats: counts per partition
    counts: dict[str, int] = {}
    for w in partitions:
        counts[w] = len(dm.list_subgroups(w))
    return {
        "partitions": len(partitions),
        "subgroups_by_partition": counts,
        "total_recalls": dm.count(),
        "malla_path": malla_path,
    }


def handle_traverse(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    kg = _get_kg(args.get("kg_path"))  # type: ignore[arg-type]
    traversed = kg.traverse(str(args["start"]), depth=int(args.get("depth", 2)), as_of=args.get("as_of"))  # type: ignore[arg-type]
    kg.close()
    return {"start": args["start"], "traversed": traversed}


def handle_consolidate(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    raw_ids = args.get("recall_ids") or []
    ids = [str(d) for d in raw_ids] if isinstance(raw_ids, list) else []
    res = dm.consolidate_recalls(
        ids,
        partition=str(args["partition"]) if args.get("partition") else None,
        subgroup=str(args["subgroup"]) if args.get("subgroup") else None,
    )
    return {"malla_path": malla_path, **res}


def handle_forget(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    raw_ids = args.get("recall_ids")
    forget_ids = [str(d) for d in raw_ids] if isinstance(raw_ids, list) else None
    res = dm.forget(
        recall_ids=forget_ids,
        partition=str(args["partition"]) if args.get("partition") else None,
        subgroup=str(args["subgroup"]) if args.get("subgroup") else None,
        before=str(args["before"]) if args.get("before") else None,
        hard=bool(args.get("hard", False)),
        include_kg=bool(args.get("include_kg", False)),
    )
    return {"malla_path": malla_path, **res}


def handle_pin(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    scope = str(args.get("scope", "recall"))
    want_pinned = bool(args.get("pinned", True))
    if scope == "identity":
        if want_pinned:
            return {"malla_path": malla_path, **dm.pin_identity()}
        return {"malla_path": malla_path, "unpinned": dm.unpin_identity()}
    recall_id = str(args.get("recall_id") or "")
    if not recall_id:
        return {"error": "recall_id required for scope=recall"}
    ok = dm.pin_recall(recall_id) if want_pinned else dm.unpin_recall(recall_id)
    if not ok:
        return {"error": f"not found {recall_id}"}
    return {"recall_id": recall_id, "pinned": want_pinned, "malla_path": malla_path}


def handle_timeline(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    try:
        lim = int(args.get("limit", 50))
    except TypeError, ValueError:
        lim = 50
    entries = dm.timeline(
        since=str(args["since"]) if args.get("since") else None,
        before=str(args["before"]) if args.get("before") else None,
        partition=str(args["partition"]) if args.get("partition") else None,
        limit=lim,
    )
    return {"entries": entries, "count": len(entries), "malla_path": malla_path}


def handle_quarantine(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    dm = _get_memory(malla_path)
    recall_id = str(args.get("recall_id") or "")
    if not recall_id:
        return {"error": "recall_id required"}
    if bool(args.get("unquarantine", False)):
        ok = dm.unquarantine_recall(recall_id)
        if not ok:
            return {"error": f"not found {recall_id}"}
        return {"recall_id": recall_id, "quarantined": False, "malla_path": malla_path}
    ok = dm.quarantine_recall(recall_id, reason=str(args.get("reason") or ""))
    if not ok:
        return {"error": f"not found {recall_id}"}
    return {"recall_id": recall_id, "quarantined": True, "malla_path": malla_path}


# Fase 2: Eval Harness
def handle_eval_run(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    from .eval_harness import EvalHarness, generate_synthetic_queries

    dm = _get_memory(malla_path)
    harness = EvalHarness(dm, Path(malla_path) / "eval")
    # Generate synthetic queries for evaluation
    n_q = int(args.get("n_queries", 10))
    queries = generate_synthetic_queries(dm, partition=str(args["partition"]), n=n_q)
    report = harness.run(partition=str(args["partition"]), queries=queries)
    return {
        "malla_path": malla_path,
        "report": {
            "partition": report.partition,
            "num_queries": report.num_queries,
            "recall_at_k": report.recall_at_k,
            "mrr": report.mrr,
            "ndcg": report.ndcg,
            "ece": report.ece,
            "latency_p50": report.latency_p50,
            "latency_p95": report.latency_p95,
            "latency_p99": report.latency_p99,
            "evaluated_at": report.evaluated_at,
        },
    }


def handle_eval_synthetic(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    from .eval_harness import generate_synthetic_queries

    dm = _get_memory(malla_path)
    queries = generate_synthetic_queries(dm, partition=str(args["partition"]), n=int(args.get("n", 20)))
    return {
        "malla_path": malla_path,
        "queries": [
            {
                "query": q.query,
                "expected_recall_ids": q.expected_recall_ids,
                "partition": q.partition,
                "difficulty": q.difficulty,
                "tags": q.tags,
            }
            for q in queries
        ],
    }


# Fase 2: Metacognición Avanzada
def handle_metacog_predict(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    from .metacog_v2 import MetacognitionV2

    dm = _get_memory(malla_path)
    meta_v2: MetacognitionV2 = MetacognitionV2(dm)
    pred = meta_v2.predict(str(args["query"]), partition=str(args["partition"]))
    return {
        "malla_path": malla_path,
        "confidence": pred.confidence,
        "difficulty": pred.difficulty,
        "ece": pred.ece,
    }


def handle_calibrate_fit(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    from .metacog_v2 import MetacognitionV2

    dm = _get_memory(malla_path)
    meta_v2_cal: MetacognitionV2 = MetacognitionV2(dm)
    result = meta_v2_cal.fit_calibration(
        partition=str(args["partition"]), method=str(args.get("method", "temperature"))
    )
    return {"malla_path": malla_path, "method": args.get("method", "temperature"), "params": result}


# Fase 2: Multi-Tenant Calibrate
def handle_calibrate_tenant(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    from .calibrate_v2 import CalibrationParams, save_calibration

    malla = Path(malla_path)
    params = CalibrationParams(
        tenant=str(args["tenant"]),
        partition=str(args["partition"]),
        a=float(args.get("a", 1.0)),
        b=float(args.get("b", 0.0)),
        c=float(args.get("c", 1.0)),
        pe_lambda=float(args.get("pe_lambda", 0.0)),
        score=float(args.get("score", 0.5)),
    )
    save_calibration(malla, params)
    return {
        "malla_path": malla_path,
        "saved": True,
        "params": {
            "a": params.a,
            "b": params.b,
            "c": params.c,
            "pe_lambda": params.pe_lambda,
            "score": params.score,
        },
    }


def handle_calibrate_chain(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    from .calibrate_v2 import get_calibration_chain

    malla = Path(malla_path)
    chain = get_calibration_chain(malla, str(args["tenant"]), str(args["partition"]))
    return {
        "malla_path": malla_path,
        "chain": [
            {
                "tenant": c.tenant,
                "partition": c.partition,
                "a": c.a,
                "b": c.b,
                "c": c.c,
                "pe_lambda": c.pe_lambda,
                "score": c.score,
            }
            for c in chain
        ],
    }


# Fase 2: Production Hardening
def handle_circuit_breaker_status(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    from .production import get_circuit_breakers

    breakers = get_circuit_breakers()
    return {
        "malla_path": malla_path,
        "breakers": {
            k: {"state": v.state, "failure_count": v._failure_count, "success_count": v._success_count}
            for k, v in breakers.items()
        },
    }


def handle_slo_check(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    from .production import SLOStatus, check_slo, load_slo_config

    dm = _get_memory(malla_path)
    config = load_slo_config(Path(malla_path))
    slo_result: SLOStatus = check_slo(dm, partition=str(args["partition"]), config=config)
    return {"malla_path": malla_path, "compliant": slo_result.compliant, "details": slo_result.details}


def handle_rollback_check(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    from .production import AutoRollbackManager

    # Malla init: legacy call kept for its side effects (creates the malla dir).
    _get_memory(malla_path)
    rollback_mgr = AutoRollbackManager(Path(malla_path))
    result = rollback_mgr.check_regression(partition=str(args["partition"]))
    return {
        "malla_path": malla_path,
        "should_rollback": result["should_rollback"],
        "severity": result["severity"],
        "details": result["details"],
    }


# Fase 2: Judge Externo Continuo
def handle_judge_status(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    from .judge_continuous import load_judge_state

    state = load_judge_state(Path(malla_path))
    return {
        "malla_path": malla_path,
        "last_run": state.last_run,
        "consecutive_passes": state.consecutive_passes,
        "consecutive_failures": state.consecutive_failures,
        "rollback_history": state.rollback_history[-10:],
    }


def handle_judge_run(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    from .eval_harness import EvalHarness
    from .judge_continuous import ContinuousJudge

    dm = _get_memory(malla_path)
    harness = EvalHarness(dm, Path(malla_path) / "eval")
    judge = ContinuousJudge(Path(malla_path), harness, interval_hours=24)
    verdict = judge.run_once()
    return {
        "malla_path": malla_path,
        "verdict": {
            "passed": verdict.passed,
            "regression_detected": verdict.regression_detected,
            "severity": verdict.severity,
            "details": verdict.details,
            "auto_rollback": verdict.auto_rollback,
        },
    }


# ---------------------------------------------------------------------------
# Claude-era ``mem_*`` compatibility aliases used by OpenCode SDD templates.
# They keep the canonical handlers as the single source of truth and only
# adapt argument/result shapes. Claude-only kwargs (project, scope,
# capture_prompt, session_id) are accepted and ignored.
# ---------------------------------------------------------------------------


def _string_arg(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    return value.strip() if isinstance(value, str) else ""


def _positive_int(value: Any, default: int) -> int:
    try:
        return max(1, int(value))
    except TypeError, ValueError:
        return default


def _int_or(value: Any, default: int) -> int:
    try:
        return int(value)
    except TypeError, ValueError:
        return default


def _recall_observation(row: dict[str, Any], *, preview: bool) -> dict[str, Any]:
    meta = cast(dict[str, Any], row["metadata"])
    text = str(row.get("document") or "")
    rid = str(row.get("id") or "")
    return {
        "id": rid,
        "title": str(meta.get("source_file") or rid),
        "type": str(meta.get("type") or "note"),
        "topic_key": str(meta.get("subgroup") or ""),
        "partition": str(meta.get("partition") or ""),
        "subgroup": str(meta.get("subgroup") or ""),
        "content": text[:500] if preview else text,
        "created_at": str(meta.get("filed_at") or ""),
    }


def _hit_observation(hit: dict[str, Any]) -> dict[str, Any]:
    rid = str(hit.get("id") or "")
    return {
        "id": rid,
        "title": str(hit.get("source_file") or rid),
        "type": "note",
        "topic_key": str(hit.get("subgroup") or ""),
        "partition": str(hit.get("partition") or ""),
        "subgroup": str(hit.get("subgroup") or ""),
        "content": str(hit.get("text") or "")[:500],
        "created_at": str(hit.get("created_at") or ""),
        "similarity": hit.get("similarity"),
    }


def _live_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    live = [row for row in rows if not cast(dict[str, Any], row["metadata"]).get("valid_to")]
    live.sort(key=lambda row: str(cast(dict[str, Any], row["metadata"]).get("filed_at", "")), reverse=True)
    return live


def _latest_live_row(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    live = _live_rows(rows)
    return live[0] if live else None


def _lookup_topic_rows(
    dm: DxrkMemory,
    query: str,
    partition: str | None,
    limit: int,
) -> list[dict[str, Any]]:
    exact = _live_rows(dm.list_recalls(partition=partition, subgroup=query, limit=2000))
    if exact:
        return exact[:limit]
    if not query.endswith("/"):
        return []
    rows = dm.list_recalls(partition=partition, limit=2000)
    matched = [
        row
        for row in _live_rows(rows)
        if str(cast(dict[str, Any], row["metadata"]).get("subgroup", "")).startswith(query)
    ]
    return matched[:limit]


def handle_mem_search(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    """Claude ``mem_search`` alias: topic lookup first, then hybrid search."""
    query = _string_arg(args, "query")
    if not query:
        return {"error": "query is required"}
    limit = _positive_int(args.get("n_results", args.get("limit", 5)), 5)
    partition = _string_arg(args, "partition")
    subgroup = _string_arg(args, "subgroup")
    dm = _get_memory(malla_path)
    topic_rows: list[dict[str, Any]] = []
    if not subgroup:
        topic_rows = _lookup_topic_rows(dm, query, partition or None, limit)
    if topic_rows:
        previews = [_recall_observation(row, preview=True) for row in topic_rows]
        return {"query": query, "results": previews, "count": len(previews), "malla_path": malla_path}
    # Deterministic SDD keys (``sdd/...``) are exact/prefix lookups only:
    # a miss must return nothing instead of the nearest unrelated vector hit.
    if not subgroup and query.startswith("sdd/"):
        return {"query": query, "results": [], "count": 0, "malla_path": malla_path}
    search_res = handle_search(
        {
            "query": query,
            "n_results": limit,
            "partition": partition or None,
            "subgroup": subgroup or None,
            "since": args.get("since"),
            "before": args.get("before"),
        },
        malla_path,
    )
    result = cast(dict[str, Any], search_res.get("result") or {})
    hits = cast(list[dict[str, Any]], result.get("results") or [])
    previews = [_hit_observation(hit) for hit in hits]
    return {"query": query, "results": previews, "count": len(previews), "malla_path": malla_path}


def handle_mem_get_observation(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    """Claude ``mem_get_observation`` alias for ``dxrk_memory_get_recall``."""
    obs_id = _string_arg(args, "id") or _string_arg(args, "observation_id") or _string_arg(args, "recall_id")
    if not obs_id:
        return {"error": "id is required"}
    res = handle_get_recall({"recall_id": obs_id}, malla_path)
    recall = res.get("recall")
    if not isinstance(recall, dict):
        return {"error": f"observation not found: {obs_id}"}
    return {
        "observation": _recall_observation(recall, preview=False),
        "recall": recall,
        "malla_path": malla_path,
    }


def handle_mem_save(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    """Claude ``mem_save`` alias with best-effort ``topic_key`` upsert."""
    title = _string_arg(args, "title")
    content = _string_arg(args, "content") or _string_arg(args, "memory")
    if not title:
        return {"error": "title is required"}
    if not content:
        return {"error": "content is required"}
    memory_type = _string_arg(args, "type") or "note"
    topic_key = _string_arg(args, "topic_key") or title
    partition = _string_arg(args, "partition") or ("sdd" if topic_key.startswith("sdd/") else "default")
    subgroup = _string_arg(args, "subgroup") or topic_key
    source_file = _string_arg(args, "source_file") or title
    chunk_index = _int_or(args.get("chunk_index", 0), 0)
    dm = _get_memory(malla_path)
    existing = _latest_live_row(dm.list_recalls(partition=partition, subgroup=subgroup, limit=2000))
    new_id = DxrkRecall.make_id(partition, subgroup, source_file, chunk_index)
    existing_id = str(existing["id"]) if existing else ""
    supersedes = existing_id if existing_id and existing_id != new_id else None
    add_args: dict[str, Any] = {
        "partition": partition,
        "subgroup": subgroup,
        "content": content,
        "source_file": source_file,
        "chunk_index": chunk_index,
    }
    if supersedes:
        add_args["supersedes"] = supersedes
    if args.get("importance") is not None:
        add_args["importance"] = args.get("importance")
    added = handle_add_recall(add_args, malla_path)
    if "error" in added:
        return added
    recall_id = str(added["recall_id"])
    return {
        "ok": True,
        "id": recall_id,
        "recall_id": recall_id,
        "title": title,
        "type": memory_type,
        "topic_key": topic_key,
        "partition": partition,
        "subgroup": subgroup,
        "superseded": supersedes,
        "malla_path": malla_path,
    }


def handle_mem_update(args: dict[str, Any], malla_path: str) -> dict[str, Any]:
    """Claude ``mem_update`` alias for ``dxrk_memory_update_recall``."""
    content = _string_arg(args, "content") or _string_arg(args, "memory")
    if not content:
        return {"error": "content is required"}
    recall_id = _string_arg(args, "id") or _string_arg(args, "recall_id") or _string_arg(args, "observation_id")
    if not recall_id:
        topic_key = _string_arg(args, "topic_key") or _string_arg(args, "title")
        if not topic_key:
            return {"error": "id or topic_key is required"}
        partition = _string_arg(args, "partition") or ("sdd" if topic_key.startswith("sdd/") else "default")
        dm = _get_memory(malla_path)
        row = _latest_live_row(dm.list_recalls(partition=partition, subgroup=topic_key, limit=2000))
        if row is None:
            return {"error": f"observation not found for topic_key: {topic_key}"}
        recall_id = str(row["id"])
    updated = handle_update_recall({"recall_id": recall_id, "content": content}, malla_path)
    if "error" in updated:
        return updated
    return {"ok": True, "id": recall_id, "recall_id": recall_id, "updated": True, "malla_path": malla_path}


TOOL_HANDLERS: dict[str, ToolHandler] = {
    "dxrk_memory_status": handle_status,
    "dxrk_memory_search": handle_search,
    "dxrk_memory_add_recall": handle_add_recall,
    "dxrk_memory_get_recall": handle_get_recall,
    "dxrk_memory_list_recalls": handle_list_recalls,
    "dxrk_memory_update_recall": handle_update_recall,
    "dxrk_memory_delete_recall": handle_delete_recall,
    "dxrk_memory_check_duplicate": handle_check_duplicate,
    "dxrk_memory_list_partitions": handle_list_partitions,
    "dxrk_memory_list_subgroups": handle_list_subgroups,
    "dxrk_memory_taxonomy": handle_taxonomy,
    "dxrk_memory_mine": handle_mine,
    "dxrk_memory_kg_query": handle_kg_query,
    "dxrk_memory_kg_add": handle_kg_add,
    "dxrk_memory_kg_invalidate": handle_kg_invalidate,
    "dxrk_memory_kg_timeline": handle_kg_timeline,
    "dxrk_memory_kg_stats": handle_kg_stats,
    "dxrk_memory_graph_stats": handle_graph_stats,
    "dxrk_memory_traverse": handle_traverse,
    "dxrk_memory_consolidate": handle_consolidate,
    "dxrk_memory_forget": handle_forget,
    "dxrk_memory_pin": handle_pin,
    "dxrk_memory_timeline": handle_timeline,
    "dxrk_memory_quarantine": handle_quarantine,
    "dxrk_memory_eval_run": handle_eval_run,
    "dxrk_memory_eval_synthetic": handle_eval_synthetic,
    "dxrk_memory_metacog_predict": handle_metacog_predict,
    "dxrk_memory_calibrate_fit": handle_calibrate_fit,
    "dxrk_memory_calibrate_tenant": handle_calibrate_tenant,
    "dxrk_memory_calibrate_chain": handle_calibrate_chain,
    "dxrk_memory_circuit_breaker_status": handle_circuit_breaker_status,
    "dxrk_memory_slo_check": handle_slo_check,
    "dxrk_memory_rollback_check": handle_rollback_check,
    "dxrk_memory_judge_status": handle_judge_status,
    "dxrk_memory_judge_run": handle_judge_run,
    # Claude-era aliases used by OpenCode SDD templates
    "mem_search": handle_mem_search,
    "mem_get_observation": handle_mem_get_observation,
    "mem_save": handle_mem_save,
    "mem_update": handle_mem_update,
}
