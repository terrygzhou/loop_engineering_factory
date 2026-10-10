"""Shared constants for the Dify Code-node and the canonical schema.

The status enum and the producer-side required-key set are exposed here so
the three parties — ``schemas/build_report.json``, the Dify Code-node, and
this constants module — agree on the contract's core and cannot silently
diverge. ``tests/test_dify_scaffold.py`` pins constants against the schema
file, and ``tests/test_build_report_schema.py`` pins the LEF reader side.

Only *shape* is shared, never content: the enum values and the required
key. Any future change to the status vocabulary must update this file, the
schema, and the LEF reader together (the shared-schema CI guard enforces it).
"""

from __future__ import annotations


# ── status vocabulary (Decision 1, build_report contract) ───────────
# 'partial' is also the coercion default for an unrecognised status value.
STATUS_ENUM = ["pass", "fail", "partial"]

# ── producer-side hard requirements ─────────────────────────────────
# The canonical schema declares exactly one hard-required key; everything
# else (test_results / files / errors) is optional and normalised to a
# safe default when absent.
REQUIRED_KEYS = frozenset({"status"})

# The coercion default applied to any out-of-domain status value.
PARTIAL = "partial"
