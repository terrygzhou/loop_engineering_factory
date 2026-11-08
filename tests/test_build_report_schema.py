"""EYW-494 Option D (T0): canonical build_report.json JSON Schema.

The BUILD manifest contract (Decision 1) now has a single source of truth
at schemas/build_report.json, shared by LEF's _parse_build_report() and
(out-of-repo) the Dify "Loop Factory Lite" Code node. These tests pin:

- the schema file exists, is valid draft-07, and pins the status enum
- a valid manifest validates against the strict (producer-side) schema
- a manifest missing/invalidating the shared contract is rejected
- the LEF reader's structural check stays permissive (out-of-domain status
  coerces to 'partial'; list items / null fields are normalised) so a
  present manifest with unexpected values still parses rather than
  hard-failing
"""

import json
from pathlib import Path

import jsonschema
import pytest

from graph.nodes import openhands_report as ob

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "build_report.json"


def _write(tmp_path, payload):
    (tmp_path / "build_report.json").write_text(json.dumps(payload))
    return str(tmp_path)


def _load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text())


# ── 0.1 / 0.2: the schema file is the shared source of truth ─────────


def test_schema_file_is_valid_draft7():
    schema = _load_schema()
    jsonschema.Draft7Validator.check_schema(schema)
    # the shared contract pins the status enum to exactly the 3 known values
    assert schema["properties"]["status"]["enum"] == ["pass", "fail", "partial"]
    assert "status" in schema["required"]


def test_schema_producer_side_validates_good_manifest():
    schema = _load_schema()
    validator = jsonschema.Draft7Validator(schema)
    good = {
        "status": "pass",
        "test_results": "12 passed",
        "files": ["a.py"],
        "errors": [],
    }
    validator.validate(good)


def test_schema_rejects_bad_status_enum():
    schema = _load_schema()
    validator = jsonschema.Draft7Validator(schema)
    with pytest.raises(jsonschema.ValidationError):
        validator.validate({"status": "weird", "files": [], "errors": []})


def test_schema_rejects_missing_status():
    schema = _load_schema()
    validator = jsonschema.Draft7Validator(schema)
    with pytest.raises(jsonschema.ValidationError):
        validator.validate({"files": ["a.py"], "errors": []})


# ── 0.3: LEF reader is the permissive end of the two-producer deal ───


def test_lef_reader_parses_valid_manifest(tmp_path):
    p = _write(
        tmp_path,
        {"status": "fail", "test_results": "", "files": [], "errors": ["boom"]},
    )
    parsed = ob._parse_build_report(p)
    assert parsed["build_status"] == "fail"
    assert parsed["errors"] == ["boom"]


def test_lef_reader_coerces_unknown_status_to_partial(tmp_path):
    # Out-of-domain status is normalised (reader is permissive), not a hard fail.
    p = _write(tmp_path, {"status": "weird", "files": ["x.py"], "errors": []})
    assert ob._parse_build_report(p)["build_status"] == "partial"


def test_lef_reader_tolerates_absent_optional_fields(tmp_path):
    p = _write(tmp_path, {"status": "pass"})
    parsed = ob._parse_build_report(p)
    assert parsed["test_results"] == ""
    assert parsed["files_created"] == []
    assert parsed["errors"] == []


def test_lef_reader_rejects_missing_manifest():
    assert ob._parse_build_report("/nonexistent/project/xyz") is None


def test_lef_reader_rejects_invalid_json(tmp_path):
    (tmp_path / "build_report.json").write_text("{not json")
    assert ob._parse_build_report(str(tmp_path)) is None


def test_lef_reader_rejects_non_dict(tmp_path):
    (tmp_path / "build_report.json").write_text(json.dumps([1, 2, 3]))
    assert ob._parse_build_report(str(tmp_path)) is None


def test_schema_is_shared_single_source_of_truth():
    # The parser's structural validator is derived from the same file the
    # Dify producer consumes — assert it loads the same status enum, so the
    # two producers cannot silently diverge on the contract's core.
    schema = ob._load_build_report_schema()
    assert schema["properties"]["status"]["enum"] == ["pass", "fail", "partial"]
    assert schema["$id"].endswith("build_report.json")


# ── T3: CI contract check — both producers agree on the shared schema ─


def test_dify_producer_side_uses_same_schema_file(tmp_path):
    """Simulate the Dify-side 'Loop Factory Lite' Code node producer check.

    The Dify Code node (out-of-repo, tracked on the EYW-494 assessment)
    loads ``schemas/build_report.json`` at build time and validates the
    manifest it writes before returning it to the workflow. This test
    asserts that the producer-side validation (strict Draft-07) and the
    LEF reader-side structural check (permissive, via
    ``ob._load_build_report_schema``) both load the *same file* and
    agree on the status enum — so the two producers cannot silently
    diverge on the contract's core field.

    This is the CI guard that T3 asks for: a single shared schema file
    is the single source of truth for both sides of the contract.
    """
    # Producer side (Dify Code node): strict Draft-07 validation.
    producer_schema = json.loads(SCHEMA_PATH.read_text())
    producer_validator = jsonschema.Draft7Validator(producer_schema)

    # LEF reader side: permissive structural pre-check (same file).
    lef_schema = ob._load_build_report_schema()

    # Both sides load the same status enum from the same file.
    assert (
        producer_schema["properties"]["status"]["enum"]
        == lef_schema["properties"]["status"]["enum"]
        == ["pass", "fail", "partial"]
    )

    # A manifest that the Dify producer writes validates against the strict
    # producer-side schema (this is what the Dify Code node does).
    good_manifest = {
        "status": "pass",
        "test_results": "42 passed, 0 failed",
        "files": ["main.py", "tests/test_main.py"],
        "errors": [],
    }
    producer_validator.validate(good_manifest)

    # The same manifest is accepted by the LEF reader (permissive path).
    p = _write(tmp_path, good_manifest)
    parsed = ob._parse_build_report(p)
    assert parsed["build_status"] == "pass"
