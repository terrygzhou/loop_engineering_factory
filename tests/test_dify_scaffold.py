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


# ── standalone (paste-into-Dify) Code-node body ─────────────────────

STANDALONE_PATH = DIFY_DIR / "nodes" / "build_report_code_standalone.py"
DIFY_JSON_PATH = DIFY_DIR / "loop_orchestrator.dify.json"


def _load_standalone_code() -> str:
    return STANDALONE_PATH.read_text()


def _exec_standalone_main():
    """Execute the standalone body in an isolated namespace and return main().

    Dify's Code-node sandbox runs the body with no repo access, so this
    mirrors that: exec the body text as-is and call its ``main``.
    """
    namespace: dict = {}
    exec(compile(_load_standalone_code(), "build_report_code_standalone.py", "exec"), namespace)
    return namespace["main"]


def test_standalone_body_is_self_contained():
    # The pasted body must not import anything from the repo — Dify's
    # sandbox cannot resolve `dify.*` or any repo module.
    src = _load_standalone_code()
    assert "import dify" not in src
    assert "from dify" not in src
    # It defines the Dify Code-node entrypoint `main`.
    assert "def main(" in src


def test_standalone_main_matches_repo_constants():
    # The inlined constants in the pasted body must equal the repo's
    # dify/constants.py values — otherwise the two producers diverge.
    from dify import constants

    ns = {}
    exec(_load_standalone_code(), ns)
    assert ns["STATUS_ENUM"] == constants.STATUS_ENUM
    assert set(ns["REQUIRED_KEYS"]) == constants.REQUIRED_KEYS
    assert ns["PARTIAL"] == constants.PARTIAL


def test_standalone_main_normalises_like_repo_producer():
    # Behavioural parity with the repo producer: same coercions, same
    # schema-valid output (minus the repo's `build_report` function name,
    # which the Dify sandbox exposes as `main`).
    from dify.nodes.build_report_code import build_report

    main = _exec_standalone_main()
    cases = [
        {"status": "pass", "test_results": "42 passed", "files": ["a.py"], "errors": []},
        {"status": "fail"},
        {"status": "weird", "files": ["x.py"], "errors": []},
    ]
    for raw in cases:
        repo_out = build_report(dict(raw))
        standalone_out = main(dict(raw))["manifest"]
        assert standalone_out == repo_out, f"divergence on input {raw!r}"


def test_standalone_main_rejects_missing_status():
    main = _exec_standalone_main()
    with pytest.raises(ValueError):
        main({"test_results": "12 passed"})


def test_dify_json_embeds_standalone_body():
    # The .dify.json workflow must carry the SAME standalone body Dify
    # hosts, so the git-tracked file is the source of truth for what
    # Dify runs.
    import json

    payload = json.loads(DIFY_JSON_PATH.read_text())
    graph = payload["workflow"]["graph"]
    if isinstance(graph, str):  # legacy exports encode graph as a JSON string
        graph = json.loads(graph)
    code_nodes = [n for n in graph["nodes"] if n["data"]["type"] == "code"]
    assert code_nodes, "expected at least one code node in the workflow graph"
    embedded = code_nodes[0]["data"]["code"]
    assert embedded == _load_standalone_code(), (
        "the .dify.json embedded Code-node body has drifted from "
        "dify/nodes/build_report_code_standalone.py — regenerate the export"
    )


# ── Start-node input types must be valid Dify 1.17 VariableEntity ──
# Dify 1.17's VariableEntity enum only accepts these; anything else
# (e.g. the older "switch" type) makes the DSL import fail with a
# pydantic validation error. Lock the valid set so a bad type is
# caught at test time, not at import time.
VALID_DIFY_VARIABLE_TYPES = {
    "text-input",
    "select",
    "paragraph",
    "number",
    "external_data_tool",
    "file",
    "file-list",
    "checkbox",
    "json_object",
}


def test_start_node_variable_types_are_valid_dify_enum():
    # Every start-node variable `type` must be a member of the
    # VariableEntity enum Dify 1.17 accepts — otherwise the DSL won't
    # import (reproduces the "switch" validation error).
    import json

    payload = json.loads(DIFY_JSON_PATH.read_text())
    graph = payload["workflow"]["graph"]
    if isinstance(graph, str):
        graph = json.loads(graph)
    start_nodes = [n for n in graph["nodes"] if n["data"]["type"] == "start"]
    assert start_nodes, "expected a start node in the workflow graph"
    offenders = []
    for node in start_nodes:
        for var in node["data"].get("variables", []):
            t = var.get("type")
            if t not in VALID_DIFY_VARIABLE_TYPES:
                offenders.append((node.get("id"), var.get("variable"), t))
    assert not offenders, (
        f"start-node variable type(s) not in the Dify 1.17 VariableEntity "
        f"enum: {offenders}"
    )
