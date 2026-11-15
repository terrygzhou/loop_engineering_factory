"""BUILD-report Code-node for the Dify "Loop Factory Lite" workflow.

This is the *producer* side of the build_report.json two-producer deal
(EYW-494 Option D, Decision 1). It lives in this repo so the code that Dify
hosts is diffable/reviewable in git — Dify's Code-node runtime receives the
self-contained variant (`build_report_code_standalone.py`, the exact body
pasted in at build time), not this import-based copy. This module is the
git-tracked reference implementation, pinned against
`schemas/build_report.json` by `tests/test_dify_scaffold.py`.

Contract (shared with the standalone variant):
  * input  — `raw`: a BUILD-report manifest dict, or the lef_run/lef_resume
    MCP tool's text output (a JSON string of the WorkflowState payload or a
    manifest).
  * output — `{"manifest": ...}`: a dict that validates against the
    producer-side schema (`schemas/build_report.json`), with the permissive
    reader-side coercions applied so LEF's `_parse_build_report` accepts it:
      - `status` absent / out-of-domain -> coerced to `"partial"`
      - `test_results` absent / non-str  -> `""`
      - `files` / `errors` absent / non-list -> `[]`
      - `raw` empty / unparseable -> `status="partial"` (degrades, never
        raises — a degenerate MCP response must not crash the workflow).

Standalone by design: no LEF graph, checkpointer, or LLM deps — Dify's
Code-node runtime hosts a plain dict-in/dict-out function.

Note: Dify Code-nodes cannot read arbitrary repo files at runtime, so the
producer does not validate against the schema file here; strict schema
validation is enforced by `tests/test_build_report_schema.py` /
`tests/test_dify_scaffold.py` against the same constants this module uses.
"""

from __future__ import annotations

from typing import Any, Dict, Union

import json

from dify.constants import PARTIAL, STATUS_ENUM

# Safe defaults applied to optional fields when absent or wrongly-typed.
_DEFAULTS = {
    "test_results": "",
    "files": [],
    "errors": [],
}


def build_report(raw: Union[str, Dict[str, Any], None]) -> Dict[str, Any]:
    """Normalise a raw BUILD/LEF outcome into a schema-valid manifest.

    `raw` may be the MCP tool's text output (a JSON string of the LEF
    WorkflowState), a BUILD-report manifest dict, or a JSON-encoded
    manifest. Best-effort parsing: empty/unparseable input degrades to a
    partial manifest — the producer never raises, so a degenerate MCP
    response cannot take the Dify workflow down.

    Returns:
        `{"manifest": {...}}` — the manifest validates against the
        producer-side `schemas/build_report.json` shape.
    """
    manifest: Dict[str, Any]
    if isinstance(raw, dict):
        # Direct dict input (the repo/producer contract).
        manifest = dict(raw)
        status_val = raw.get("status")
    else:
        # Text input: the MCP tool's output arrives as a JSON string.
        if raw is None:
            raw = ""
        if not isinstance(raw, str):
            raw = str(raw)
        manifest = {}
        status_val = None
        if raw.strip():
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                manifest = dict(parsed)
            elif isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                manifest = dict(parsed[0])
            if isinstance(parsed, dict):
                status_val = parsed.get("status")
            elif isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                status_val = parsed[0].get("status")

    # Status: keep in-domain values verbatim; coerce anything else (or a
    # missing status) to partial.
    status = manifest.get("status") if "status" in manifest else status_val
    if not isinstance(status, str) or status not in STATUS_ENUM:
        manifest["status"] = PARTIAL

    # Status: keep in-domain values verbatim; coerce anything else to
    # partial (LEF run statuses like "completed" are out-of-vocabulary).
    status = manifest.get("status")
    if not isinstance(status, str) or status not in STATUS_ENUM:
        manifest["status"] = PARTIAL

    # Optional fields: safe defaults win when the key is absent or wrongly-typed
    # (exact same coercions as the standalone variant — the two producers must
    # produce byte-identical manifests for identical input).
    for key, default in _DEFAULTS.items():
        val = manifest.get(key)
        if key == "test_results":
            manifest[key] = val if isinstance(val, str) else default
        else:  # files / errors
            manifest[key] = (
                [str(item) for item in val] if isinstance(val, list) else default
            )

    # Preserve LEF provenance (run id + checkpoint) when present.
    for prov in ("run_id", "checkpoint_id"):
        if prov in manifest:
            manifest[prov] = manifest[prov]

    return {"manifest": manifest}
