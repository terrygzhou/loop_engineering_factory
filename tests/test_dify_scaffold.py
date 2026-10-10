"""EYW-494 Option D — Dify-side scaffold (dify/).

The Dify "Loop Factory Lite" workflow orchestrates LEF over MCP and owns a
BUILD-report Code-node. The *code* of that Code-node is tracked in this repo
(dify/nodes/build_report_code.py) so it is diffable/reviewable in git; the
exported .dify.json is a placeholder until a live Dify instance exports it.

These tests pin:

- the build_report Code-node function lives in this repo, is importable
  standalone (no LEF graph / checkpointer deps), and produces a dict that
  validates against the shared schemas/build_report.json producer-side schema
- the Code-node is the *strict* end of the two-producer deal: it validates
  against the canonical schema and rejects an out-of-domain status enum,
  while normalising the permissive reader-side coercions (absent optional
  fields, unknown status -> 'partial') the same way LEF's reader does
- a shared-constants module (dify/constants.py) exposes the exact enum +
  required-key set both the Code-node and the schema consume, so the three
  (schema file, Code-node, constants) cannot silently diverge
- the dify/ README + .dify.json placeholder exist with the expected content
"""

import json
from pathlib import Path

import jsonschema
import pytest

REPO = Path(__file__).resolve().parent.parent
SCHEMA_PATH = REPO / "schemas" / "build_report.json"
DIFY_DIR = REPO / "dify"
CODE_NODE_PATH = DIFY_DIR / "nodes" / "build_report_code.py"


def _load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text())


# ── Code-node: importable + standalone (no LEF deps) ───────────────


def test_code_node_file_exists_in_repo():
    assert CODE_NODE_PATH.is_file()


def test_code_node_function_imports_standalone():
    # The Code-node body must be importable without importing the LEF graph,
    # checkpointer, or any async/LLM machinery — it is a plain dict-in/
    # dict-out producer that Dify's Code-node runtime hosts.
    from dify.nodes import build_report_code

    assert callable(build_report_code.build_report)


def test_code_node_produces_schema_valid_manifest():
    from dify.nodes.build_report_code import build_report

    manifest = build_report(
        {"status": "pass", "test_results": "42 passed", "files": ["a.py"], "errors": []}
    )
    jsonschema.Draft7Validator(_load_schema()).validate(manifest)


def test_code_node_normalises_absent_optional_fields():
    from dify.nodes.build_report_code import build_report

    manifest = build_report({"status": "fail"})
    assert manifest["status"] == "fail"
    assert manifest["test_results"] == ""
    assert manifest["files"] == []
    assert manifest["errors"] == []


def test_code_node_coerces_unknown_status_to_partial():
    # Strict producer, but permissive on status: an out-of-domain value is
    # normalised to 'partial' rather than hard-failing (mirrors LEF reader).
    from dify.nodes.build_report_code import build_report

    manifest = build_report({"status": "weird", "files": ["x.py"], "errors": []})
    assert manifest["status"] == "partial"


def test_code_node_rejects_missing_status():
    # The one hard requirement (schema 'required': ['status']): absent status
    # cannot be coerced, so the producer raises — it never emits a manifest
    # that would fail schema validation on the LEF reader side.
    from dify.nodes.build_report_code import build_report

    with pytest.raises(ValueError):
        build_report({"test_results": "12 passed"})


# ── shared-constants: schema / Code-node / constants agree ──────────


def test_constants_expose_status_enum():
    from dify import constants

    assert constants.STATUS_ENUM == ["pass", "fail", "partial"]


def test_constants_match_schema_status_enum():
    from dify import constants

    assert constants.STATUS_ENUM == _load_schema()["properties"]["status"]["enum"]


def test_constants_required_keys_match_schema():
    from dify import constants

    # 'status' is the only hard-required key on the producer side.
    assert constants.REQUIRED_KEYS == {"status"}
    assert constants.REQUIRED_KEYS == set(_load_schema()["required"])


# ── dify/ scaffold: README + .dify.json placeholder ────────────────


def test_dify_readme_exists_with_import_steps():
    readme = DIFY_DIR / "README.md"
    assert readme.is_file()
    text = readme.read_text()
    # The README must cover: importing the .dify.json, wiring the MCP
    # endpoint, and the shared-schema rule (no Dify/LEF schema drift).
    assert "import" in text.lower()
    assert "mcp" in text.lower()
    assert "build_report" in text.lower()


def test_dify_json_placeholder_exists():
    # A placeholder export file is committed so the orchestrator design is
    # versioned; a real export overwrites it once available.
    assert (DIFY_DIR / "loop_orchestrator.dify.json").is_file()
