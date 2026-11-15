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
    )["manifest"]
    jsonschema.Draft7Validator(_load_schema()).validate(manifest)


def test_code_node_normalises_absent_optional_fields():
    from dify.nodes.build_report_code import build_report

    manifest = build_report({"status": "fail"})["manifest"]
    assert manifest["status"] == "fail"
    assert manifest["test_results"] == ""
    assert manifest["files"] == []
    assert manifest["errors"] == []


def test_code_node_coerces_unknown_status_to_partial():
    # Strict producer, but permissive on status: an out-of-domain value is
    # normalised to 'partial' rather than hard-failing (mirrors LEF reader).
    from dify.nodes.build_report_code import build_report

    manifest = build_report({"status": "weird", "files": ["x.py"], "errors": []})[
        "manifest"
    ]
    assert manifest["status"] == "partial"


def test_code_node_degrades_missing_status_to_partial():
    # EYW-559 fix: the producer degrades a missing/out-of-vocabulary status to
    # "partial" instead of raising, so a degenerate MCP response (empty text,
    # LEF WorkflowState payload) can never crash the Dify workflow. The
    # degraded manifest still validates against the shared schema.
    from dify.nodes.build_report_code import build_report

    manifest = build_report({"test_results": "12 passed"})["manifest"]
    assert manifest["status"] == "partial"
    jsonschema.Draft7Validator(_load_schema()).validate(manifest)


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
    exec(
        compile(_load_standalone_code(), "build_report_code_standalone.py", "exec"),
        namespace,
    )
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
    # (EYW-559: the standalone no longer inlines REQUIRED_KEYS — the
    # producer degrades a missing status to "partial" instead of raising,
    # so the shared schema's 'required' set is reader-side only.)
    from dify import constants

    ns = {}
    exec(_load_standalone_code(), ns)
    assert ns["STATUS_ENUM"] == constants.STATUS_ENUM
    assert ns["PARTIAL"] == constants.PARTIAL
    assert "REQUIRED_KEYS" not in ns


def test_standalone_main_normalises_like_repo_producer():
    # Behavioural parity with the repo producer: same coercions, same
    # schema-valid output (minus the repo's `build_report` function name,
    # which the Dify sandbox exposes as `main`).
    import json as _json
    from dify.nodes.build_report_code import build_report

    main = _exec_standalone_main()
    cases = [
        {
            "status": "pass",
            "test_results": "42 passed",
            "files": ["a.py"],
            "errors": [],
        },
        {"status": "fail"},
        {"status": "weird", "files": ["x.py"], "errors": []},
    ]
    for raw in cases:
        repo_out = build_report(dict(raw))["manifest"]
        standalone_out = main(_json.dumps(raw))["manifest"]
        assert standalone_out == repo_out, f"divergence on input {raw!r}"


def test_standalone_main_degrades_empty_and_missing_status():
    # EYW-559 fix: empty MCP text output and out-of-vocabulary/missing status
    # degrade to status="partial" — the Code-node never raises, so a
    # degenerate tool response cannot take the workflow down.
    main = _exec_standalone_main()

    assert main("")["manifest"]["status"] == "partial"
    assert main(None)["manifest"]["status"] == "partial"
    assert main({"test_results": "12 passed"})["manifest"]["status"] == "partial"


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


# ── fire-and-forget terminal-capture wiring (EYW-559) ────────────────────


def test_end_node_lef_result_pulls_from_post_loop_poll():
    # Regression: the poll loop's output stream closes when the loop exits,
    # so the end node's lef_result must pull from lef_poll_final-1 (a
    # lef_poll call AFTER the loop), not from the loop-internal lef_poll-1.
    import json

    payload = json.loads(DIFY_JSON_PATH.read_text())
    graph = payload["workflow"]["graph"]
    if isinstance(graph, str):
        graph = json.loads(graph)
    end = next(n for n in graph["nodes"] if n["data"]["type"] == "end")
    outputs = {o["variable"]: o.get("value_selector") for o in end["data"]["outputs"]}
    # Dify 1.17 MCP tool nodes surface structured output on the node's
    # `json` output and leave `text` empty, so lef_result is routed
    # through lef_status_code-1 (which parses `lef_poll_final-1.json`
    # into a readable payload) rather than directly from the poll node.
    assert outputs.get("lef_result") == ["lef_status_code-1", "lef_result_text"], (
        f"end node lef_result must pull from lef_status_code-1.lef_result_text "
        f"(post-loop poll payload), got: {outputs.get('lef_result')!r}"
    )


def test_post_loop_poll_and_status_classifier_nodes_exist():
    # The post-loop lef_poll (MCP tool, lef-mcp provider, lef_poll tool,
    # checkpoint_id wired to start-1.run_id) and the lef_status_code
    # classifier (boolean lef_terminal) must both exist and be wired
    # loop-1 -> lef_poll_final-1 -> lef_status_code-1 -> build_report-1.
    import json

    payload = json.loads(DIFY_JSON_PATH.read_text())
    graph = payload["workflow"]["graph"]
    if isinstance(graph, str):
        graph = json.loads(graph)
    by_id = {n["id"]: n for n in graph["nodes"]}
    assert "lef_poll_final-1" in by_id, "post-loop lef_poll node missing"
    assert "lef_status_code-1" in by_id, "lef_status classifier node missing"

    poll_final = by_id["lef_poll_final-1"]["data"]
    assert poll_final["type"] == "tool"
    assert poll_final["tool_name"] == "lef_poll"
    assert poll_final["provider_id"] == "lef-mcp"
    assert poll_final["tool_parameters"]["checkpoint_id"]["value"] == [
        "start-1",
        "run_id",
    ]
    assert not poll_final.get("isInLoop"), "post-loop poll must be OUTSIDE the loop"

    status_code = by_id["lef_status_code-1"]["data"]
    assert status_code["type"] == "code"
    assert "lef_terminal" in status_code["outputs"]
    assert "lef_result_text" in status_code["outputs"]
    sel = {v["variable"]: v["value_selector"] for v in status_code["variables"]}
    assert sel.get("text") == ["lef_poll_final-1", "text"]
    # Dify 1.17 MCP tools put the structured payload on `json`, not `text`
    assert sel.get("poll_json") == ["lef_poll_final-1", "json"]

    edges = [(e["source"], e["target"]) for e in graph["edges"]]
    assert ("loop-1", "lef_poll_final-1") in edges, "loop must feed the post-loop poll"
    assert ("lef_poll_final-1", "lef_status_code-1") in edges
    assert ("lef_status_code-1", "build_report-1") in edges
    assert not any(s == "loop-1" and t == "build_report-1" for s, t in edges), (
        "loop must no longer feed build_report directly"
    )


def test_break_condition_is_contains_completed():
    # EYW-559 terminal-capture fix: the loop breaks when lef_poll text
    # contains 'completed' (not 'not contains running'). 'paused',
    # 'failed' and 'unknown' do NOT break the loop — they poll to the
    # 120-iteration cap; the post-loop lef_poll_final-1 catches the
    # terminal payload either way.
    import json

    payload = json.loads(DIFY_JSON_PATH.read_text())
    graph = payload["workflow"]["graph"]
    if isinstance(graph, str):
        graph = json.loads(graph)
    loop = next(n for n in graph["nodes"] if n.get("id") == "loop-1")
    bc = loop["data"]["break_conditions"][0]
    assert bc["variable_selector"] == ["lef_poll-1", "text"]
    assert bc["comparison_operator"] == "contains"
    assert bc["value"] == "completed"


def test_lef_status_code_classifies_post_loop_poll_payload():
    # The classifier's embedded Code-node body must parse the post-loop
    # poll's `json` output (array of JSON-string chunks, Dify 1.17 MCP
    # tool behaviour) and surface a readable terminal payload + flag.
    import json as _json

    payload = _json.loads(DIFY_JSON_PATH.read_text())
    graph = payload["workflow"]["graph"]
    if isinstance(graph, str):
        graph = _json.loads(graph)
    by_id = {n["id"]: n for n in graph["nodes"]}
    ns: dict = {}
    exec(compile(by_id["lef_status_code-1"]["data"]["code"], "clf", "exec"), ns)
    main = ns["main"]

    # Terminal payload on the `json` output (the Dify 1.17 MCP shape).
    chunks = [_json.dumps({"status": "completed", "next_phase": None, "artifacts": {}})]
    out = main("", chunks)
    assert out["lef_terminal"] is True
    parsed = _json.loads(out["lef_result_text"])
    assert parsed["status"] == "completed"

    # Still running: no terminal payload -> flag false, empty text.
    out = main("", [_json.dumps({"status": "running", "checkpoint_id": "x"})])
    assert out["lef_terminal"] is False
    assert out["lef_result_text"] == ""

    # Degenerate inputs never raise.
    assert main(None, None)["lef_terminal"] is False
    assert main("", "not-json")["lef_terminal"] is False
    assert main('{"status": "paused"}', None)["lef_terminal"] is True


def test_end_node_exposes_lef_terminal_flag():
    import json

    payload = json.loads(DIFY_JSON_PATH.read_text())
    graph = payload["workflow"]["graph"]
    if isinstance(graph, str):
        graph = json.loads(graph)
    end = next(n for n in graph["nodes"] if n["data"]["type"] == "end")
    outputs = {o["variable"]: o.get("value_selector") for o in end["data"]["outputs"]}
    assert outputs.get("lef_terminal") == ["lef_status_code-1", "lef_terminal"]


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
