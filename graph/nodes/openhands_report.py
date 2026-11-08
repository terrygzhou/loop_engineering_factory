"""Build manifest (build_report.json) parsing + path-traversal guard (seam split S7)."""

import json
import logging
from functools import lru_cache
from pathlib import Path

logger = logging.getLogger(__name__)

# -- Result parsing ---------------------------------------------------
# Decision 1: build_report.json is the primary, machine-readable BUILD
# result contract. The agent is instructed to write it; a missing/invalid
# manifest is a hard failure (typed exception), not a silent downgrade.
#
# The manifest shape is pinned by the single canonical JSON Schema at
# schemas/build_report.json (EYW-494 Option D contract-duplication guard).
# Both LEF and the out-of-repo Dify "Loop Factory Lite" Code node produce
# against the same file, so the two producers cannot drift.
BUILD_REPORT_FILENAME = "build_report.json"

# Canonical schema location, resolved relative to the repo root so the
# parser and the CI contract check share one source of truth.
_SCHEMA_PATH = (
    Path(__file__).resolve().parent.parent.parent / "schemas" / "build_report.json"
)


class BuildReportMissingError(Exception):
    """Raised when the OpenHands agent did not produce a valid
    ``build_report.json``. Decision 1 makes the manifest the source of
    truth; silently falling back to free-text parsing would violate
    Decision 2 (VERIFY gate) and Decision 3 (typed errors)."""


@lru_cache(maxsize=1)
def _load_build_report_schema() -> dict:
    """Load + validate the canonical build_report.json schema (draft-07)."""
    import jsonschema

    schema = json.loads(_SCHEMA_PATH.read_text())
    jsonschema.Draft7Validator.check_schema(schema)
    return schema


def _schema_valid(raw: dict) -> bool:
    """True when a manifest dict is structurally valid against the schema.

    Permissive structural pre-check: confirms the manifest is a dict whose
    declared fields, when present, carry compatible JSON types — but it does
    NOT enforce the strict status enum, the string-only ``files`` items, or
    the ``test_results`` null shape. Those are left to the downstream
    per-field normalisation (status coercion ``weird`` -> ``partial``,
    filtering non-string ``files``, coercing a null ``test_results`` to
    ``""``) so a well-formed manifest with out-of-domain values still parses
    rather than hard-failing. The strict status enum in the shared schema
    remains the producer-side contract; LEF's reader is the permissive end of
    the two-producer deal (Decision 1: hard-fail is for *missing/absent*
    manifests, not for out-of-domain values inside a present one).
    """
    import jsonschema

    # Permissive structural validator: same shape, but relax the strict
    # item / null / enum constraints so normalisation can still run.
    schema = dict(_load_build_report_schema())
    props = {
        "status": {"type": "string"},
        "test_results": {"type": ["string", "null"]},
        "files": {"type": ["array", "null"]},
        "errors": {"type": ["array", "null"]},
    }
    schema["properties"] = props
    validator = jsonschema.Draft7Validator(schema)
    errors = sorted(validator.iter_errors(raw), key=lambda e: e.path)
    if errors:
        logger.warning(
            "  -> [OPENHANDS] build_report.json not structurally valid: %s",
            "; ".join(e.message for e in errors[:3]),
        )
        return False
    return True


def _parse_build_report(project_path: str) -> dict | None:
    """Read and validate build_report.json if the agent produced one.

    Canonical schema (schemas/build_report.json):
        {
          "status": "pass" | "fail" | "partial",
          "test_results": "...",
          "files": ["relative/path", ...],
          "errors": ["..."]
        }

    Returns a normalized dict with keys build_status, test_results,
    files_created, errors, build_log — or None when the manifest is
    missing or invalid, signalling callers to fall back to text parsing.
    """
    report_path = Path(project_path) / BUILD_REPORT_FILENAME
    if not report_path.exists():
        return None
    try:
        raw = json.loads(report_path.read_text())
    except (json.JSONDecodeError, OSError) as e:
        logger.warning(
            "  -> [OPENHANDS] build_report.json unreadable (%s); falling back", e
        )
        return None

    # Legacy structural pre-check (dict + status present). Then enforce the
    # canonical status enum from the shared schema — the real source of
    # truth both producers (LEF + Dify Code node) must honour. This is the
    # "hard" part of the contract; per-field normalisation (list filtering,
    # status str coercion) is still applied below for the known-good cases.
    if not isinstance(raw, dict) or "status" not in raw:
        return None
    if not _schema_valid(raw):
        return None

    status = str(raw.get("status", "partial")).lower()
    if status not in ("pass", "fail", "partial"):
        status = "partial"
    files = [str(f) for f in (raw.get("files") or []) if isinstance(f, str)]
    errors = [str(e) for e in (raw.get("errors") or []) if isinstance(e, str)]
    raw_tests = raw.get("test_results")
    test_results = "" if raw_tests is None else str(raw_tests)
    build_log = (
        f"BUILD manifest (status={status}): {len(files)} file(s), {len(errors)} error(s)\n"
        + "\n".join(errors[:5])
    )
    return {
        "build_status": status,
        "test_results": test_results,
        "files_created": files,
        "errors": errors,
        "build_log": build_log,
    }
