"""BUILD-report Code-node for the Dify "Loop Factory Lite" workflow.

This is the *producer* side of the build_report.json two-producer deal
(EYW-494 Option D, Decision 1). It lives in this repo so the code that Dify
hosts is diffable/reviewable in git — Dify's Code-node runtime receives this
exact body (pasted in at build time), not a divergent copy.

Contract:
  * input  — a dict with ``status`` (required) plus optional
    ``test_results`` / ``files`` / ``errors``.
  * output — a dict that validates against the strict producer-side schema
    (``schemas/build_report.json``), with the permissive reader-side
    coercions applied so LEF's ``_parse_build_report`` accepts it:
      - ``status`` present and out-of-domain -> coerced to ``"partial"``
      - ``test_results`` absent / non-str  -> ``""``
      - ``files`` / ``errors`` absent / non-list -> ``[]``
      - ``status`` missing entirely -> ``ValueError`` (the one hard
        requirement; cannot be coerced, so it must not be emitted).

Standalone by design: no LEF graph, checkpointer, or LLM deps — Dify's
Code-node runtime hosts a plain dict-in/dict-out function.

Note: Dify Code-nodes cannot read arbitrary repo files at runtime, so the
producer does not validate against the schema file here; strict schema
validation is enforced by ``tests/test_build_report_schema.py`` /
``tests/test_dify_scaffold.py`` against the same constants this module uses.
"""

from __future__ import annotations

from typing import Any, Dict

from dify.constants import PARTIAL, REQUIRED_KEYS, STATUS_ENUM

# Safe defaults applied to optional fields when absent or wrongly-typed.
_DEFAULTS = {
    "test_results": "",
    "files": [],
    "errors": [],
}


def build_report(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Normalise a raw BUILD outcome into a schema-valid manifest.

    Raises ``ValueError`` if the hard-required ``status`` key is absent —
    the producer must never emit a manifest that would fail the shared
    schema on the LEF reader side.
    """
    if not isinstance(raw, dict):
        raise ValueError(f"build_report input must be a dict, got {type(raw).__name__}")

    missing = REQUIRED_KEYS - raw.keys()
    if missing:
        raise ValueError(
            f"build_report missing required key(s): {sorted(missing)}"
        )

    manifest: Dict[str, Any] = dict(raw)

    # Status: keep in-domain values verbatim; coerce anything else to partial.
    status = manifest.get("status")
    if not isinstance(status, str) or status not in STATUS_ENUM:
        manifest["status"] = PARTIAL

    # Optional fields: normalise to safe defaults when absent or wrongly-typed.
    for key, default in _DEFAULTS.items():
        if key not in manifest:
            manifest[key] = default
        elif key == "test_results":
            manifest[key] = manifest[key] if isinstance(manifest[key], str) else ""
        else:  # files / errors
            if not isinstance(manifest[key], list):
                manifest[key] = default
            else:
                manifest[key] = [str(item) for item in manifest[key]]

    return manifest
