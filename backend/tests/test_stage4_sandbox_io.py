"""Stage 4: code sandbox (node process), import/export без секретов, schema_version."""
import json
import subprocess
import tempfile
from pathlib import Path

from app.services.workflow_io import (
    SCHEMA_VERSION,
    export_workflow_document,
    import_workflow_document,
)


def test_export_strips_secrets_and_sets_schema():
    doc = export_workflow_document(
        name="Demo",
        description="d",
        nodes=[
            {
                "id": "h",
                "type": "http",
                "config": {
                    "url": "https://example.com",
                    "api_key": "SUPERSECRET",
                    "headers": {"Authorization": "Bearer SECRET"},
                },
            }
        ],
        edges=[{"from_node": "a", "to_node": "b"}],
        version_number=2,
    )
    assert doc["schema_version"] == SCHEMA_VERSION
    assert doc["format"] == "flowmind.workflow"
    blob = json.dumps(doc)
    assert "SUPERSECRET" not in blob
    assert "Bearer SECRET" not in blob
    assert doc["nodes"][0]["config"]["url"] == "https://example.com"


def test_import_roundtrip_and_major_guard():
    doc = export_workflow_document(
        name="X",
        nodes=[{"id": "t", "type": "manual", "config": {}}],
        edges=[],
    )
    nodes, edges, meta = import_workflow_document(doc)
    assert meta["name"] == "X"
    assert nodes[0]["id"] == "t"
    try:
        import_workflow_document({**doc, "schema_version": "2.0.0"})
        assert False, "must reject major 2"
    except ValueError:
        pass


def test_node_sandbox_wrapper_runs_isolated():
    """Прямой вызов wrapper (без config/settings) — код не в API-процессе."""
    from app.services import code_sandbox as cs

    work = tempfile.mkdtemp(prefix="fm_test_")
    try:
        (Path(work) / "wrapper.js").write_text(cs.WRAPPER_JS, encoding="utf-8")
        (Path(work) / "user.js").write_text("return {sum: input.a + input.b}", encoding="utf-8")
        (Path(work) / "input.json").write_text(
            json.dumps({"input": {"a": 2, "b": 3}, "context": {}}), encoding="utf-8"
        )
        proc = subprocess.run(
            [
                "node",
                str(Path(work) / "wrapper.js"),
                str(Path(work) / "input.json"),
                str(Path(work) / "user.js"),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            cwd=work,
        )
        data = json.loads(proc.stdout)
        assert data["ok"] is True
        assert data["result"]["sum"] == 5
    finally:
        import shutil

        shutil.rmtree(work, ignore_errors=True)
