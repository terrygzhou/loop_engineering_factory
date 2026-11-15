"""BUILD-report Code-node body for the Dify "Loop Factory Lite" workflow.

Pasted-into-Dify variant: self-contained (no repo imports — Dify's Code-node
sandbox cannot import repo modules). The constants below mirror
`dify/constants.py`; `tests/test_dify_scaffold.py` pins the repo version
against `schemas/build_report.json`, so drift here is caught by the CI
shared-schema guard.

Dify Code-node contract:
- input : `raw` — the lef_run/lef_resume MCP tool's text output (a JSON
  string of the WorkflowState payload: status / run_id / checkpoint_id / ...),
  or a BUILD-report manifest dict / JSON string. The LEF WorkflowState has
  no top-level status in the BUILD-report manifest vocabulary
  (pass/fail/partial), so LEF result payloads degrade to status="partial" —
  the documented, intentional semantics of this producer node.
- output: `{"manifest": ...}` — a dict that validates against the
  producer-side `schemas/build_report.json` shape, with permissive
  reader-side coercions so LEF's `_parse_build_report` accepts it.

Never raises: empty/unparseable tool output degrades to a partial manifest
so a degenerate MCP response cannot take the whole workflow down (EYW-559).
"""

import json

# STATUS vocabulary (Decision 1, build_report contract).
# Must match schemas/build_report.json + dify/constants.py (CI-guarded).
STATUS_ENUM = ["pass", "fail", "partial"]

# Coercion default for a status value outside the manifest vocabulary —
# LEF run statuses like "completed" / "paused" (and a missing status)
# always degrade here; the producer never raises (EYW-559).
PARTIAL = "partial"

# Safe defaults applied to optional fields when absent or wrongly-typed.
_DEFAULTS = {
    "test_results": "",
    "files": [],
    "errors": [],
}


def main(raw):
    """Normalise a raw BUILD/LEF outcome into a schema-valid manifest.

    `raw` arrives as the MCP tool's text output (a JSON string). Parse it
    best-effort; an empty/unparseable payload degrades to a partial
    manifest. Never raises — the Code-node must not take the whole
    workflow down on a degenerate tool response.
    """
    if isinstance(raw, dict):
        # Direct dict input.
        manifest = dict(raw)
    else:
        # Text input: the MCP tool's output arrives as a JSON string.
        if raw is None:
            raw = ""
        if not isinstance(raw, str):
            raw = str(raw)
        manifest = {}
        if raw.strip():
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                manifest = dict(parsed)
            elif isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
                manifest = dict(parsed[0])

    # Status: keep in-domain values verbatim; coerce anything else to
    # partial (LEF run statuses like "completed" are out-of-vocabulary).
    status = manifest.get("status")
    if not isinstance(status, str) or status not in STATUS_ENUM:
        manifest["status"] = PARTIAL

    # Optional fields: safe defaults win when the key is absent or wrongly-typed
    # (exact same coercions as the repo `build_report_code.py` producer — the
    # two producers must yield byte-identical manifests for identical input).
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
