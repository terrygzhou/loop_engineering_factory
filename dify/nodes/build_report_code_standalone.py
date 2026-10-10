"""BUILD-report Code-node body for the Dify "Loop Factory Lite" workflow.

Pasted-into-Dify variant: self-contained (no repo imports — Dify's Code-node
sandbox cannot import repo modules). The constants below mirror
`dify/constants.py`; `tests/test_dify_scaffold.py` pins the repo version
against `schemas/build_report.json`, so drift here is caught by the CI
shared-schema guard.

Dify Code-node contract:
- input : `raw` dict with `status` (required) + optional
  `test_results` / `files` / `errors`.
- output: a dict that validates against the producer-side
  `schemas/build_report.json` shape, with permissive reader-side coercions
  so LEF's `_parse_build_report` accepts it.
"""

# STATUS vocabulary (Decision 1, build_report contract).
# Must match schemas/build_report.json + dify/constants.py (CI-guarded).
STATUS_ENUM = ["pass", "fail", "partial"]

# Hard-required keys on the producer side (schema 'required').
REQUIRED_KEYS = frozenset({"status"})

# Coercion default for an out-of-domain status value.
PARTIAL = "partial"

# Safe defaults for optional fields when absent or wrongly-typed.
_DEFAULTS = {
    "test_results": "",
    "files": [],
    "errors": [],
}


def main(raw: dict) -> dict:
    """Normalise a raw BUILD outcome into a schema-valid manifest.

    Dify Code-nodes call `main(inputs)` where `inputs` is a dict of the
    node's declared input variables. We take a single `raw` input that
    carries the full manifest dict.

    Raises ValueError if the hard-required `status` key is absent — the
    producer must never emit a manifest that would fail the shared schema
    on the LEF reader side.
    """
    if not isinstance(raw, dict):
        raise ValueError(f"build_report input must be a dict, got {type(raw).__name__}")

    missing = REQUIRED_KEYS - raw.keys()
    if missing:
        raise ValueError(f"build_report missing required key(s): {sorted(missing)}")

    manifest: dict = dict(raw)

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

    return {"manifest": manifest}
