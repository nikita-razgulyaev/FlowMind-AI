"""Testing Engine (Stage 3): test cases, HTTP mocks, assertions.

Запускает граф WorkflowEngine в изоляции с подменой HTTP-ответов.
Не пишет в executions table (dry-run), если не запрошено иное.
"""
from __future__ import annotations

import copy
import logging
from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Workflow, WorkflowTestCase, WorkflowVersion, utcnow, new_uuid

log = logging.getLogger("flowmind.testing_engine")


def _get_path(obj: Any, path: str) -> Any:
    cur = obj
    for part in (path or "").split("."):
        if not part:
            continue
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return cur


def evaluate_assertions(context: dict, logs: list, assertions: list) -> list[dict]:
    """Возвращает список {assertion, passed, actual, expected}."""
    results = []
    for i, a in enumerate(assertions or []):
        if not isinstance(a, dict):
            results.append({"index": i, "passed": False, "error": "invalid assertion"})
            continue
        kind = a.get("type") or ("node" if a.get("node_id") else "status")
        expected = a.get("equals", a.get("expected"))
        actual = None
        passed = False
        try:
            if kind == "status":
                # status of dry-run: no global status; check no error outputs
                from ..worker import is_error_output
                errors = [e for e in logs if is_error_output(e.get("output"))]
                actual = "failed" if errors else "success"
                passed = actual == expected
            elif kind == "node" or a.get("node_id"):
                nid = a.get("node_id")
                path = a.get("path") or ""
                base = context.get(nid)
                actual = _get_path(base, path) if path else base
                if "contains" in a:
                    passed = str(a["contains"]) in str(actual)
                    expected = a["contains"]
                elif "exists" in a:
                    passed = (actual is not None) is bool(a["exists"])
                    expected = a["exists"]
                else:
                    passed = actual == expected
            elif kind == "context":
                path = a.get("path") or ""
                actual = _get_path(context, path)
                passed = actual == expected
            else:
                results.append({"index": i, "passed": False, "error": f"unknown type {kind}"})
                continue
        except Exception as exc:
            results.append({"index": i, "passed": False, "error": str(exc), "assertion": a})
            continue
        results.append({
            "index": i,
            "passed": bool(passed),
            "actual": actual,
            "expected": expected,
            "assertion": a,
        })
    return results


def _match_mock(url: str, method: str, mocks: list) -> Optional[dict]:
    for m in mocks or []:
        if not isinstance(m, dict):
            continue
        match = m.get("match") or {}
        if match.get("method") and str(match["method"]).upper() != method.upper():
            continue
        if match.get("url_contains") and match["url_contains"] not in url:
            continue
        if match.get("url_equals") and match["url_equals"] != url:
            continue
        return m
    return None


async def run_test_case(
    db: AsyncSession,
    workflow: Workflow,
    case: WorkflowTestCase,
    *,
    user_id: int = 0,
) -> dict:
    """Dry-run workflow with HTTP mocks and assertions."""
    from ..worker import WorkflowEngine

    nodes, edges = workflow.nodes or [], workflow.edges or []
    version_id = workflow.published_version_id or workflow.draft_version_id
    if version_id:
        ver = await db.get(WorkflowVersion, version_id)
        if ver:
            nodes = ver.nodes or nodes
            edges = ver.edges or edges

    trigger = copy.deepcopy(case.trigger_data or {}) or {"input": ""}
    mocks = case.mocks or []

    engine = WorkflowEngine({"nodes": copy.deepcopy(nodes), "edges": copy.deepcopy(edges)}, user_id)
    # Patch HTTP handler with mocks
    original_http = engine._handle_http

    async def mocked_http(config, td, extra_vars=None):
        url = engine._render_template(config.get("url", ""), extra_vars)
        method = str(config.get("method", "GET")).upper()
        m = _match_mock(url, method, mocks)
        if m is not None:
            resp = m.get("response") or {}
            status = int(resp.get("status", resp.get("status_code", 200)))
            body = resp.get("body", resp.get("json", {}))
            text = body if isinstance(body, str) else str(body)
            result = {"status_code": status, "body": text[:1000], "mocked": True}
            if not isinstance(body, str):
                result["json"] = body
            return result
        if m is None and any(isinstance(x, dict) and x.get("strict") for x in mocks):
            return f"HTTP Error: no mock matched for {method} {url}"
        return await original_http(config, td, extra_vars)

    engine._handle_http = mocked_http  # type: ignore

    try:
        context = await engine.execute(trigger)
    except Exception as exc:
        result = {
            "passed": False,
            "error": str(exc),
            "context": {},
            "logs": getattr(engine, "logs", []),
            "assertions": [],
        }
        case.last_result = result
        case.last_run_at = utcnow()
        await db.flush()
        return result

    assertion_results = evaluate_assertions(context, engine.logs, case.assertions or [])
    all_passed = all(r.get("passed") for r in assertion_results) if assertion_results else True
    # if no assertions, success if no node errors
    if not assertion_results:
        from ..worker import is_error_output
        all_passed = not any(is_error_output(e.get("output")) for e in engine.logs)

    result = {
        "passed": all_passed,
        "assertions": assertion_results,
        "logs": engine.logs,
        "context_keys": list(context.keys()) if isinstance(context, dict) else [],
        "node_outputs": {
            k: v for k, v in (context or {}).items()
            if not str(k).startswith("_") and k not in ("input", "vars")
        },
    }
    case.last_result = result
    case.last_run_at = utcnow()
    await db.flush()
    return result


async def create_test_case(
    db: AsyncSession,
    workflow_id: int,
    *,
    name: str,
    trigger_data: Optional[dict] = None,
    mocks: Optional[list] = None,
    assertions: Optional[list] = None,
    description: str = "",
    created_by: Optional[int] = None,
) -> WorkflowTestCase:
    case = WorkflowTestCase(
        id=new_uuid(),
        workflow_id=workflow_id,
        name=name or "Test case",
        description=description or "",
        trigger_data=trigger_data or {"input": ""},
        mocks=mocks or [],
        assertions=assertions or [],
        created_by=created_by,
    )
    db.add(case)
    await db.flush()
    return case
